"""Quy trình: ảnh quảng cáo -> phân tích -> prompt -> ảnh mới (Gemini API).

Mọi lệnh gọi API đi qua đối tượng `provider` (xem providers.py: Gemini hoặc OpenAI) để dễ thử nghiệm bằng đối tượng giả.
"""
import base64, difflib, io, json, os, re, time
from pathlib import Path

from providers import ProviderError
HERE = Path(__file__).resolve().parent
LISTS = json.load(open(HERE / "labels_v2.json", encoding="utf-8"))

DRAW_TEXT_IN_MODEL = os.environ.get("DRAW_TEXT_IN_MODEL", "0") == "1"          # 1: để mô hình tự vẽ chữ lên ảnh

AD_TYPES = ["print poster or print ad", "digital banner", "social media post", "multi-frame or storyboard",
            "screenshot of a web page", "logo or brand guideline page", "other"]

ANALYZE_PROMPT = """You analyse ONE advertisement image. Answer with JSON only, with exactly these keys:
{{"ad_type": "", "brand": "", "product": "", "summary": "", "text_in_ad": "", "topic": "", "sentiment": [], "strategy": [],
"symbolism": "no", "symbol": [], "action_group": "", "action_text": "", "reason_text": "", "reason_theme": []}}
- ad_type: one of: {ad_types}
- brand, product: what you can see. summary: 2 sentences in VIETNAMESE (who advertises what, main message, key visual).
- text_in_ad: copy the main visible text exactly, in its original language.
- topic: exactly 1 value from TOPIC. sentiment: 1-3 values from SENTIMENT (emotions the ad evokes).
- strategy: 1-3 values from STRATEGY. symbolism: "yes" or "no"; if yes, symbol: up to 3 short English phrases.
- action_group: 1 value from ACTION. action_text: one English sentence starting with a verb.
- reason_text: one English sentence starting with "because". reason_theme: 1-2 values from REASON.
Use electronics for device ads and phone_tv_internet_providers for service or plan ads.
TOPIC: {topic}
SENTIMENT: {sentiment}
STRATEGY: {strategy}
ACTION: {action}
REASON: {reason}"""

REBUILD_PROMPT = """You are an ad creative director. Build a NEW Facebook ad that keeps ONLY the skeleton below,
with a completely new brand, product, words and picture.

SKELETON TO KEEP:
- ad format: {ad_type}
- topic: {topic}
- emotions to evoke: {sentiment}
- persuasion strategies: {strategy}
- call to action: {action_group} ({action_text})
- reason offered to the viewer: {reason}

NEW AD:
- product: {product}
- brand: {brand}

FORBIDDEN (belongs to the old ad): brand "{old_brand}", product "{old_product}", the words "{old_text}", and the scene "{old_summary}".
The new picture must show a different scene and different subjects.

Answer with JSON only, with exactly these keys:
{{"brand": "new brand name", "product": "new product", "headline": "short headline in Vietnamese",
"body": "1-2 sentences in Vietnamese", "cta": "button text in Vietnamese, 2-4 words",
"image_prompt_en": "one detailed English prompt to generate the picture (subject, setting, camera/style, colours, mood, a square 1:1 composition with empty space for text)",
"layout": "one sentence in Vietnamese: where the picture, headline and button go"}}
Make the persuasion strategies visible in the picture and the wording."""


class PipelineError(Exception):
    pass


# ------------------------------------------------------------------ tiện ích
def prepare_image(data, max_side=1568):
    """Kiểm tra và thu nhỏ ảnh tải lên; trả về (bytes JPEG, kích thước)."""
    from PIL import Image
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception:
        raise PipelineError("File tải lên không phải ảnh hợp lệ (dùng jpg, png hoặc webp).")
    im = im.convert("RGB")
    im.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=90)
    return buf.getvalue(), im.size


def parse_json(text):
    text = re.sub(r"```(?:json)?", "", text or "")
    s = text.find("{")
    if s < 0:
        raise PipelineError("Mô hình không trả về JSON.")
    depth, ins, esc = 0, False, False
    for i in range(s, len(text)):
        ch = text[i]
        if ins:
            esc = (ch == "\\" and not esc)
            if ch == '"' and not esc:
                ins = False
        elif ch == '"':
            ins = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(text[s:i + 1])
                except Exception:
                    raise PipelineError("JSON của mô hình sai định dạng.")
    raise PipelineError("JSON của mô hình bị cắt giữa chừng.")


def pick(key, vals, n):
    low = {v.lower(): v for v in LISTS[key]}
    vals = vals if isinstance(vals, list) else [vals]
    out = []
    for x in vals:
        v = low.get(str(x).strip().lower())
        if v and v not in out:
            out.append(v)
    return out[:n]


def retry(fn, tries=3):
    """Thử lại khi API quá tải hoặc chạm giới hạn tốc độ (429, 500, 503)."""
    last = None
    for k in range(tries):
        try:
            return fn()
        except (PipelineError, ProviderError):
            raise
        except Exception as e:
            last = e
            msg = str(e)
            if any(code in msg for code in ("429", "500", "503", "UNAVAILABLE", "RESOURCE_EXHAUSTED")) and k < tries - 1:
                time.sleep(2 * (k + 1))
                continue
            break
    raise PipelineError(explain(last))


def explain(e):
    msg = str(e)
    low = msg.lower()
    if "insufficient_quota" in low or "billing" in low and "limit" in low or "402" in msg:
        return "Tài khoản hết tiền hoặc chạm giới hạn chi tiêu. Nạp thêm hoặc tăng giới hạn trong trang Billing."
    if "verif" in low and ("organization" in low or "verified" in low):
        return "Mô hình tạo ảnh yêu cầu xác minh tổ chức. Vào Settings > Organization > General > Verify Organization."
    if "api key" in low or "api_key" in low or "401" in msg or "invalid_api_key" in low or "incorrect api key" in low:
        return "Khóa API không hợp lệ. Kiểm tra lại khóa trong file .env."
    if "403" in msg or "permission" in low:
        return "Khóa API chưa có quyền dùng mô hình này (có thể cần xác minh tổ chức hoặc bật thanh toán)."
    if "429" in msg or "resource_exhausted" in low or "rate limit" in low or "quota" in low:
        return "Đã chạm giới hạn tốc độ hoặc hạn mức dùng API. Đợi một chút rồi thử lại, hoặc kiểm tra tài khoản."
    if "404" in msg or "not_found" in low or "does not exist" in low or "model_not_found" in low:
        return "Không tìm thấy mô hình. Đặt lại tên mô hình trong file .env (OPENAI_TEXT_MODEL, OPENAI_IMAGE_MODEL hoặc biến GEMINI tương ứng). Chi tiết: " + msg[:200]
    return "Lỗi khi gọi API: " + msg[:300]


# ------------------------------------------------------------------ ba bước
def analyze(provider, jpeg_bytes):
    prompt = ANALYZE_PROMPT.format(
        ad_types=", ".join(AD_TYPES), topic=", ".join(LISTS["topic"]), sentiment=", ".join(LISTS["sentiment"]),
        strategy=", ".join(LISTS["strategy"]), action=", ".join(LISTS["action"]), reason=", ".join(LISTS["reason"]))
    a = parse_json(retry(lambda: provider.text_json(prompt, jpeg=jpeg_bytes, temp=0.2)))
    return dict(
        ad_type=str(a.get("ad_type", "")).strip(), brand=str(a.get("brand", "")).strip(), product=str(a.get("product", "")).strip(),
        summary=str(a.get("summary", "")).strip(), text_in_ad=str(a.get("text_in_ad", "")).strip(),
        topic=(pick("topic", a.get("topic", ""), 1) or [""])[0], sentiment=pick("sentiment", a.get("sentiment", []), 3),
        strategy=pick("strategy", a.get("strategy", []), 3),
        symbolism="yes" if str(a.get("symbolism", "")).lower() == "yes" else "no",
        symbol=[str(s) for s in (a.get("symbol") or [])][:3] if isinstance(a.get("symbol"), list) else [],
        action_group=(pick("action", a.get("action_group", ""), 1) or [""])[0], action_text=str(a.get("action_text", "")).strip(),
        reason_text=str(a.get("reason_text", "")).strip(), reason_theme=pick("reason", a.get("reason_theme", []), 2))


def words(s):
    return {w for w in re.findall(r"\w+", (s or "").lower()) if len(w) > 2}


def too_close(new, old):
    problems = []
    ow = words(old.get("text_in_ad", ""))
    for k in ("headline", "body", "cta"):
        nw = words(new.get(k, ""))
        if nw and ow and len(nw & ow) / len(nw) > 0.5:
            problems.append(f"{k} trùng nhiều với chữ cũ")
    ob = (old.get("brand") or "").strip().lower()
    if len(ob) > 2 and any(ob in str(new.get(k, "")).lower() for k in ("brand", "headline", "body", "cta", "image_prompt_en")):
        problems.append("nhắc lại thương hiệu cũ")
    return problems


def rebuild(provider, old, product="", brand=""):
    prompt = REBUILD_PROMPT.format(
        ad_type=old["ad_type"] or "social media post", topic=old["topic"] or "unknown",
        sentiment=", ".join(old["sentiment"]) or "any", strategy=", ".join(old["strategy"]) or "any",
        action_group=old["action_group"] or "buy_get", action_text=old["action_text"],
        reason=old["reason_text"] or ", ".join(old["reason_theme"]) or "n/a",
        product=product or "invent a realistic fictional product of the same topic (not the old product)",
        brand=brand or "invent a fictional brand name",
        old_brand=old["brand"], old_product=old["product"], old_text=old["text_in_ad"][:200], old_summary=old["summary"][:200])
    best, notes = None, []
    for k in range(3):
        n = parse_json(retry(lambda: provider.text_json(prompt, temp=0.9 if k else 0.7)))
        new = {key: str(n.get(key, "")).strip() for key in ("brand", "product", "headline", "body", "cta", "image_prompt_en", "layout")}
        miss = [key for key, v in new.items() if not v]
        bad = too_close(new, old)
        if not miss and not bad:
            return new, notes
        notes.append(f"lần {k + 1}: " + "; ".join((["thiếu " + ", ".join(miss)] if miss else []) + bad))
        if best is None or len(miss) + len(bad) < best[0]:
            best = (len(miss) + len(bad), new)
    if not best[1].get("image_prompt_en"):
        raise PipelineError("Không dựng được prompt: " + " | ".join(notes))
    return best[1], notes + ["cần xem lại: câu chữ có thể còn giống ảnh gốc"]


def generate_image(provider, new):
    """Gọi mô hình vẽ ảnh. Trả về bytes ảnh (PNG/JPEG)."""
    prompt = new["image_prompt_en"]
    if DRAW_TEXT_IN_MODEL:
        prompt += f'. Render this Vietnamese headline exactly, with correct diacritics: "{new["headline"]}" and a button labelled "{new["cta"]}".'
    else:
        prompt += ". Professional advertising photo, square 1:1, no text, no letters, no logo, no watermark."
    return retry(lambda: provider.image(prompt))


FONTS = ["C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/tahomabd.ttf",
         "/System/Library/Fonts/Supplemental/Arial Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
         "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"]


def overlay_text(img_bytes, headline, cta):
    """Chèn tiêu đề và nút lên ảnh (chữ do chương trình vẽ nên luôn đúng dấu). Không có font thì trả ảnh gốc."""
    from PIL import Image, ImageDraw, ImageFont
    import textwrap
    font_path = next((f for f in FONTS if os.path.exists(f)), None)
    img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
    if not font_path:
        return img_bytes, False
    w, h = img.size
    d = ImageDraw.Draw(img)
    big, small = ImageFont.truetype(font_path, int(w * 0.07)), ImageFont.truetype(font_path, int(w * 0.045))
    y = int(h * 0.05)
    for ln in textwrap.wrap(headline, width=20):
        d.text((int(w * 0.06), y), ln, font=big, fill="white", stroke_width=max(2, w // 250), stroke_fill="black")
        y += int(w * 0.085)
    tb = d.textbbox((0, 0), cta, font=small)
    bw, bh = (tb[2] - tb[0]) + int(w * 0.08), int(h * 0.085)
    x0, y0 = int(w * 0.06), h - bh - int(h * 0.06)
    d.rounded_rectangle([x0, y0, x0 + bw, y0 + bh], radius=int(bh * 0.25), fill="#1877F2")
    d.text((x0 + (bw - (tb[2] - tb[0])) / 2, y0 + (bh - (tb[3] - tb[1])) / 2 - tb[1]), cta, font=small, fill="white")
    out = io.BytesIO()
    img.save(out, format="PNG")
    return out.getvalue(), True


def run(provider, upload_bytes, product="", brand=""):
    t0 = time.time()
    jpeg, _ = prepare_image(upload_bytes)
    analysis = analyze(provider, jpeg)
    new, notes = rebuild(provider, analysis, product.strip(), brand.strip())
    raw = generate_image(provider, new)
    if DRAW_TEXT_IN_MODEL:
        final, overlaid = raw, False
    else:
        final, overlaid = overlay_text(raw, new["headline"], new["cta"])
    models = f"{provider.name}: {getattr(provider, 'text_model', '')} + {getattr(provider, 'image_model', '')}"
    return dict(models=models, analysis=analysis, new_ad=new, notes=notes, text_overlaid=overlaid,
                image_b64=base64.b64encode(final).decode(), seconds=round(time.time() - t0, 1))
