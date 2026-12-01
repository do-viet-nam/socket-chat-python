# Chatbox — bản tách module và nâng cấp

Đọc file này trước. Mã chạy chính nằm trong `chatbox/`; giao diện trong `web/`.
Các file `server.py`, `storage.py`, `scheduler.py`, `protocol.py` ở thư mục gốc là điểm vào/lớp tương thích cho client và test cũ, không phải bản sao mã nghiệp vụ.

## Chạy trên Windows / Visual Studio Code

1. Dừng chương trình cũ bằng **Ctrl+C**, đợi trở về dấu nhắc PowerShell.
2. Giải nén vào thư mục mới `Chatbox_Modular`; mở chính thư mục này bằng VS Code.
3. Mở Terminal tại nơi có `web_app.py`, chạy:

```powershell
py web_app.py --scheduler rr --workers 4 --request-timeout 10
```

4. Mở **http://127.0.0.1:8765**. Không mở `index.html` bằng cách nhấp đúp hoặc Live Server: web cần API, cookie và WebSocket của Python.

Không cần pip install để chạy bản này. Mã dùng thư viện chuẩn Python. Đã kiểm thử bằng Python 3.12 trên Linux; chưa thực thi trực tiếp trên Windows/Python 3.15 của bạn.

`web_app.py` tự mở TCP backend, vì vậy **không chạy thêm `server.py` cùng cổng**. Đổi cấu hình bằng cách Ctrl+C rồi chạy lại. Nếu cổng bị chiếm, dừng đúng chương trình cũ hoặc đổi cả cổng cần thiết:

```powershell
py web_app.py --port 8766 --tcp-port 5001 --scheduler rr --workers 4
```

Khi đó mở http://127.0.0.1:8766. `--max-clients 30` là mặc định của web: tính số kết nối TCP, không phải số tài khoản. Nhiều thiết bị của cùng người vẫn chiếm nhiều kết nối.

## Dữ liệu cũ

Đường dẫn mặc định là `data/chat.db` cạnh các file chạy, không phụ thuộc Terminal đang ở đâu. Bản ZIP giữ bản sao DB đầu vào; test dùng DB tạm riêng.

Để dùng DB đang làm việc trên máy bạn, dừng server cũ, sao lưu DB khi đã dừng rồi chạy:

```powershell
py web_app.py --scheduler rr --workers 4 --db "C:\Users\thanh\Desktop\HDH\data\chat.db"
```

Dùng đúng đường dẫn DB mới nhất của bạn. Không chạy hai bản vào cùng DB để thử so sánh. Bản này giữ bảng/tài khoản/tin nhắn hiện có và tự thêm index lịch sử nhóm `idx_group_history`; không reset dữ liệu. DB rất cũ chưa có nhóm riêng vẫn đi qua migration cộng thêm đã có trong dự án.

## Năm thay đổi

| Giới hạn cũ | Hành vi mới | Phạm vi |
|---|---|---|
| Người nhận phải online | Tin riêng được lưu kể cả khi người nhận offline; đăng nhập lại sẽ đọc được | Vẫn phải là bạn bè; ACK “stored” nghĩa là đã lưu, không phải đã đọc |
| Chỉ 50 tin gần nhất | Nút **Tải tin nhắn cũ hơn**, mỗi lần tối đa 50; cursor theo ID | Kiểm tra quyền ở từng lần lấy; tìm kiếm giao diện trong các tin đã tải |
| Polling 1,4 giây | WebSocket thông báo có thay đổi; trình duyệt gọi API lấy dữ liệu được phép xem | Không còn vòng polling định kỳ; đây là push thông báo + HTTP tải dữ liệu, không truyền toàn bộ chat qua WebSocket |
| Một kết nối/tài khoản | Nhiều thiết bị, cập nhật mọi phiên; logout chỉ phiên hiện tại | Dùng Edge + Chrome hoặc cửa sổ ẩn danh để thử hai phiên độc lập |
| Handler treo chiếm worker | Deadline hợp tác, timeout chờ khóa/SQLite, watchdog và metrics | Không cưỡng ép giết thread tùy ý; xem `docs/WORKERS_AND_TIMEOUTS.md` |

## Tìm code ở đâu?

| Bạn muốn sửa | File/thư mục |
|---|---|
| Bố cục, nút, form | `web/index.html` |
| Màu sắc, kích thước, responsive | `web/styles.css` |
| Đăng nhập/đăng xuất | `web/js/auth.js` |
| Danh sách chat, gửi tin, lịch sử | `web/js/conversations.js` |
| Kết bạn, hồ sơ, nhóm | `web/js/social.js` |
| WebSocket và kết nối lại | `web/js/realtime.js` |
| Reader TCP | `chatbox/transport/reader.py` |
| Writer TCP | `chatbox/transport/writer.py` |
| Phiên kết nối, outbox | `chatbox/transport/session.py` |
| Accept/đóng server/quản lý kết nối | `chatbox/transport/server.py` |
| Hàng đợi, worker pool, số liệu | `chatbox/scheduling/scheduler.py` |
| Vòng làm việc của một worker | `chatbox/scheduling/worker.py` |
| FCFS / RR / Priority + Aging | `chatbox/scheduling/policies.py` |
| Phát hiện quá hạn | `chatbox/scheduling/watchdog.py` |
| Deadline, khóa có timeout, SQLite có deadline | `chatbox/runtime/` |
| Gọi đúng nghiệp vụ theo loại tin | `chatbox/services/dispatcher.py` |
| Xác thực / chat / history | `chatbox/services/auth.py`, `chat.py`, `history.py` |
| SQL và kiểm tra quyền dữ liệu | `chatbox/persistence/` |
| HTTP API, bridge TCP, WebSocket server | `chatbox/http/` |
| Giao thức 4 trường JSON | `chatbox/protocol.py` |
| Cấu hình chung | `chatbox/config.py` |

Đọc tiếp: [Sơ đồ và luồng hoạt động](docs/ARCHITECTURE.md), [Giao thức và API](docs/PROTOCOL.md), [Worker và timeout](docs/WORKERS_AND_TIMEOUTS.md), [Kiểm thử](docs/TESTING.md).

## Các lệnh khác

Chỉ chạy TCP để ghép với client B, không chạy web cùng cổng:

```powershell
py server.py --max-clients 30 --scheduler rr --workers 4
```

Đổi thuật toán (mỗi lệnh là một lần chạy riêng):

```powershell
py web_app.py --scheduler fcfs --workers 4
py web_app.py --scheduler priority --workers 4 --aging-seconds 1
```

Chạy từ máy ảo / máy khác cùng mạng:

```powershell
py web_app.py --host 0.0.0.0 --port 8765
```

Truy cập `http://IPv4-cua-may-chay-server:8765`; chỉ mở cổng firewall cần dùng trong mạng thử nghiệm. Backend TCP của web vẫn ở loopback. Đây chưa phải cấu hình triển khai Internet: cần TLS, reverse proxy và quản lý vận hành trước khi public.
