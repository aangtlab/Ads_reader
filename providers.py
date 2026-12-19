"""Hai nhà cung cấp AI: Gemini (Google) và OpenAI. Mỗi nhà cung cấp có hai việc:
    text_json(prompt, jpeg=None, temp=0.7) -> chuỗi trả lời (JSON), có thể kèm một ảnh để đọc
    image(prompt) -> bytes ảnh
"""
import base64, os, re


class ProviderError(Exception):
    pass


# ------------------------------------------------------------------ Gemini
class Gemini:
    name = "gemini"

    def __init__(self, key):
        from google import genai
        self.client = genai.Client(api_key=key)
        self.text_model = os.environ.get("GEMINI_TEXT_MODEL", "gemini-3.1-flash-lite")
        self.image_model = os.environ.get("GEMINI_IMAGE_MODEL", "gemini-3.1-flash-image")

    def text_json(self, prompt, jpeg=None, temp=0.7):
        from google.genai import types
        contents = ([types.Part.from_bytes(data=jpeg, mime_type="image/jpeg")] if jpeg else []) + [prompt]
        r = self.client.models.generate_content(
            model=self.text_model, contents=contents,
            config=types.GenerateContentConfig(response_mime_type="application/json", temperature=temp))
        return r.text

    def image(self, prompt):
        r = self.client.models.generate_content(model=self.image_model, contents=[prompt])
        for cand in (getattr(r, "candidates", None) or []):
            for part in (getattr(cand.content, "parts", None) or []):
                inline = getattr(part, "inline_data", None)
                if inline is not None and inline.data:
                    return inline.data
        raise ProviderError("Mô hình không trả về ảnh (có thể prompt bị bộ lọc an toàn chặn). Thử lại.")


# ------------------------------------------------------------------ OpenAI
EXCLUDE = ("image", "audio", "realtime", "transcribe", "tts", "search", "codex", "instruct", "moderation", "embedding",
           "whisper", "dall", "sora", "davinci", "babbage", "computer", "deep-research", "chat-latest")


def _version(model_id):
    m = re.search(r"(\d+(?:\.\d+)?)", model_id)
    return float(m.group(1)) if m else 0.0


def pick_text_model(ids):
    """Chọn mô hình văn bản + ảnh đầu vào: ưu tiên bản 'mini' có số phiên bản cao nhất (rẻ, nhanh)."""
    cands = [i for i in ids if re.match(r"^gpt-\d", i) and not any(x in i for x in EXCLUDE)
             and not re.search(r"-\d{4}-\d{2}-\d{2}$", i)]                 # bỏ bản ghim ngày
    minis = [i for i in cands if "mini" in i]
    pool = minis or cands
    return max(pool, key=lambda i: (_version(i), -len(i))) if pool else None


def pick_image_model(ids):
    want = "gpt-image-2.5-sunburst"
    if want in ids:
        return want
    imgs = sorted(i for i in ids if i.startswith("gpt-image"))
    return imgs[-1] if imgs else None


class OpenAI:
    name = "openai"

    def __init__(self, key, base_url=None):
        from openai import OpenAI as Client
        self.client = Client(api_key=key, base_url=base_url or os.environ.get("OPENAI_BASE_URL") or None)
        self.text_model = os.environ.get("OPENAI_TEXT_MODEL", "")
        self.image_model = os.environ.get("OPENAI_IMAGE_MODEL", "")
        self.quality = os.environ.get("OPENAI_IMAGE_QUALITY", "medium")

    def _resolve(self):
        if self.text_model and self.image_model:
            return
        ids = [m.id for m in self.client.models.list()]
        if not self.text_model:
            self.text_model = pick_text_model(ids) or ""
        if not self.image_model:
            self.image_model = pick_image_model(ids) or ""
        if not self.text_model:
            raise ProviderError("Không tìm thấy mô hình văn bản trong tài khoản. Đặt OPENAI_TEXT_MODEL trong file .env.")
        if not self.image_model:
            raise ProviderError("Không thấy mô hình tạo ảnh trong tài khoản (có thể cần xác minh tổ chức). Đặt OPENAI_IMAGE_MODEL trong file .env.")

    def text_json(self, prompt, jpeg=None, temp=0.7):
        self._resolve()
        content = [{"type": "text", "text": prompt}]
        if jpeg:
            content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()}})
        r = self.client.chat.completions.create(            # không gửi temperature: một số mô hình mới chỉ nhận mặc định
            model=self.text_model, messages=[{"role": "user", "content": content}], response_format={"type": "json_object"})
        return r.choices[0].message.content

    def image(self, prompt):
        self._resolve()
        attempts = [dict(size="1024x1024", quality=self.quality), dict(size="1024x1024"), dict()]
        last = None
        for extra in attempts:
            try:
                r = self.client.images.generate(model=self.image_model, prompt=prompt, **extra)
                break
            except Exception as e:
                last = e
                msg = str(e).lower()
                if getattr(e, "status_code", None) == 400 and any(w in msg for w in ("quality", "size", "parameter", "unknown", "unsupported")):
                    continue                                 # tham số không được mô hình chấp nhận: bỏ bớt rồi thử lại
                raise
        else:
            raise last
        d = r.data[0]
        if getattr(d, "b64_json", None):
            return base64.b64decode(d.b64_json)
        if getattr(d, "url", None):
            import urllib.request
            with urllib.request.urlopen(d.url, timeout=60) as resp:
                return resp.read()
        raise ProviderError("Mô hình không trả về ảnh.")


def make_provider():
    """Chọn nhà cung cấp theo PROVIDER trong .env; nếu không đặt thì dùng khóa nào đang có."""
    want = os.environ.get("PROVIDER", "").lower()
    ok, gk = os.environ.get("OPENAI_API_KEY"), os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if want == "openai" or (not want and ok):
        if not ok:
            raise ProviderError("Chưa có OPENAI_API_KEY trong file .env.")
        return OpenAI(ok)
    if want == "gemini" or (not want and gk):
        if not gk:
            raise ProviderError("Chưa có GEMINI_API_KEY trong file .env.")
        return Gemini(gk)
    raise ProviderError("Chưa có khóa API. Tạo file .env cạnh app.py với dòng OPENAI_API_KEY=... (hoặc GEMINI_API_KEY=...).")
