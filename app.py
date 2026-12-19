"""Ứng dụng web tối giản: thả ảnh quảng cáo -> bấm Generate -> ra ảnh quảng cáo mới (Gemini API).
Chạy:  python app.py   rồi mở http://127.0.0.1:5000
"""
import os, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load_env():
    """Đọc file .env (GEMINI_API_KEY=...) nếu có; biến môi trường thật được ưu tiên."""
    p = HERE / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


load_env()
from flask import Flask, jsonify, request, send_from_directory
import pipeline, providers

app = Flask(__name__, static_folder=str(HERE / "static"))
app.config["MAX_CONTENT_LENGTH"] = 12 * 1024 * 1024
_client = None


def get_provider():
    global _client
    if _client is None:
        _client = providers.make_provider()
    return _client


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.post("/api/generate")
def generate():
    f = request.files.get("image")
    if f is None or not f.filename:
        return jsonify(error="Chưa chọn ảnh."), 400
    try:
        result = pipeline.run(get_provider(), f.read(), request.form.get("product", ""), request.form.get("brand", ""))
        return jsonify(result)
    except (pipeline.PipelineError, providers.ProviderError) as e:
        return jsonify(error=str(e)), 502
    except Exception as e:                              # lỗi không lường trước: không lộ khóa API
        app.logger.exception("generate failed")
        return jsonify(error="Lỗi nội bộ: " + type(e).__name__), 500


@app.errorhandler(413)
def too_big(_):
    return jsonify(error="Ảnh quá lớn (tối đa 12 MB)."), 413


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    print(f"Mở trình duyệt tại http://127.0.0.1:{port}")
    app.run(host="127.0.0.1", port=port, debug=False)
