# 🌸 Hu Tao Gallery & HutaoDot Desktop App

Trang web lưu trữ bộ sưu tập ảnh **Hu Tao** (triển khai trên **GitHub Pages**) đi kèm ứng dụng desktop **HutaoDot** (dấu chấm trắng nổi trên màn hình) giúp tải ảnh từ bất kỳ đâu về `D:\PrivateApp\Hutao\HutaoImages` và **tự động đồng bộ lên Web** mà không cần thao tác thủ công hay chạy `git push`.

## 🌐 Trang Web
- **Live URL:** `https://quanganh296.github.io/Hutao/`
- Tự động đọc danh sách ảnh từ nhánh dữ liệu `gallery-data` (kèm thumbnail WebP tải siêu nhanh & ảnh độ phân giải gốc trong Lightbox).
- Tự kiểm tra ảnh mới mỗi 20 giây — vừa tải ảnh bằng app là ảnh tự xuất hiện trên Web.

## ⚪ App Desktop "Dấu Chấm Trắng" (HutaoDot)

### Cách mở nhanh
Nhấp đúp vào **`HutaoDot.vbs`** (mở trực tiếp dấu chấm trắng, không hiện cửa sổ đen) hoặc **`HutaoDot.bat`** trong thư mục `D:\PrivateApp\Hutao`.

### Cách sử dụng
1. **Di chuyển dấu chấm trắng:** Giữ **chuột trái** vào dấu chấm trắng và kéo đặt lên bất kỳ bức ảnh nào (trên Chrome, Edge, Firefox, Pixiv, Pinterest, X/Twitter, Discord, Windows Explorer...).
2. **Bấm chuột phải vào dấu chấm trắng:**
   - Chọn **`📥 Tải ảnh này về HutaoImages`** (hoặc bật **`⚡ Tải ngay khi bấm chuột phải`** để từ lần sau cứ chuột phải là tải luôn không cần mở menu; ngoài ra **chuột giữa** luôn tải nhanh 1-click!).
   - Ảnh gốc sẽ tự động lưu vào `D:\PrivateApp\Hutao\HutaoImages` (chống lưu trùng bằng SHA-256).
   - Nếu ảnh nằm trong game, video hoặc trang khóa chuột phải, app sẽ tự động mở khung chụp vùng ảnh để bạn kéo chọn và lưu ngay.
3. **Tự động lên Web (không cần `git push` thủ công):**
   - App liên tục theo dõi thư mục `D:\PrivateApp\Hutao\HutaoImages` (kể cả khi bạn tự copy ảnh vào thư mục này).
   - Tự tạo thumbnail WebP, cập nhật `manifest.json` và đẩy ngầm lên nhánh `gallery-data` (không đụng nhánh `main`, không làm build lại GitHub Pages mỗi lần thêm ảnh!).
   - Tuỳ chọn: Nếu muốn đồng bộ thuần qua **GitHub REST API** (không dùng git CLI), bạn có thể nhập GitHub Token trong mục **⚙️ Cài đặt** của dấu chấm trắng.
