DỰNG LẠI QUẢNG CÁO (ứng dụng web tối giản; dùng OpenAI API hoặc Gemini API)

Cách dùng: thả ảnh quảng cáo vào khung, bấm Generate, chờ đồng hồ cát, nhận ảnh quảng cáo mới.
Backend làm 3 việc: (1) phân tích ảnh thành bộ khung, (2) viết prompt mới giữ bộ khung nhưng đổi thương hiệu, chữ, hình,
(3) gọi API vẽ ảnh, rồi chèn tiêu đề và nút tiếng Việt lên ảnh.

CÀI ĐẶT (một lần)
1. Mở PowerShell trong thư mục có app.py (dùng lệnh dir để kiểm tra), chạy:
       pip install -r requirements.txt
2. Đổi tên .env.example thành .env:
       ren .env.example .env
       notepad .env
   Thay phần sau OPENAI_API_KEY= bằng khóa của bạn. Không chia sẻ file .env.

CHẠY
       python app.py
   Mở http://127.0.0.1:5000. Dừng bằng Ctrl+C.

MÔ HÌNH
   Mặc định app tự chọn mô hình có trong tài khoản OpenAI của bạn: mô hình văn bản (ưu tiên bản "mini" mới nhất, rẻ)
   và mô hình ảnh (gpt-image...). Mục "Chi tiết" dưới ảnh cho biết mô hình đã dùng.
   Muốn tự chọn, đặt OPENAI_TEXT_MODEL và OPENAI_IMAGE_MODEL trong .env.
   OPENAI_IMAGE_QUALITY=low giúp rẻ hơn khi thử nhiều lần (mặc định medium). Nếu mô hình không nhận tham số này, app tự bỏ qua.

CHI PHÍ
   Mỗi lần Generate gọi API 3 lần (2 lần văn bản, 1 lần vẽ ảnh); lần vẽ ảnh đắt nhất. Xem số dư và mức dùng trong
   trang Billing và Usage của OpenAI. Nên đặt giới hạn chi tiêu hàng tháng thấp.

LỖI THƯỜNG GẶP
   - "yêu cầu xác minh tổ chức": vào Settings > Organization > General > Verify Organization.
   - "hết tiền / giới hạn": nạp thêm trong Billing.
   - "không tìm thấy mô hình": đặt tên mô hình trong .env theo danh sách ở Playground.
Chữ chèn lên ảnh dùng font Arial trên Windows; không có font thì ảnh vẫn ra nhưng không có chữ chèn.
Dùng Gemini thay OpenAI: đặt GEMINI_API_KEY (và PROVIDER=gemini nếu có cả hai khóa).
