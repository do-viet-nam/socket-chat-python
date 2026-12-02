# Sơ đồ và trách nhiệm từng module

Một process Python chứa các thread phục vụ HTTP, accept TCP, reader/writer, worker pool và watchdog. Đăng ký tài khoản chỉ thêm dữ liệu; không tạo process mới. Một phiên web đăng nhập mở một bridge TCP. Một tài khoản có thể có nhiều phiên.

```mermaid
flowchart TD
    UI["HTML · CSS · JavaScript"] -->|HTTP command| H["HTTP handler + bridge"]
    H -->|TCP JSON dòng| R["Reader mỗi kết nối"]
    R --> Q["Scheduler: hàng đợi từng client"]
    Q --> W["Worker pool"]
    W --> D["Dispatcher và services"]
    D --> DB["Persistence / SQLite"]
    D --> O["Outbox từng phiên"]
    O --> WR["Writer mỗi kết nối"]
    WR --> H
    D --> E["EventHub revision"]
    E -->|WebSocket refresh| UI
    UI -->|HTTP lấy dữ liệu có kiểm tra quyền| H
```

## Ví dụ gửi tin cho bạn đang offline

1. `web/js/conversations.js` nhận submit form; `api.js` POST `/api/send`.
2. `http/handler.py` kiểm tra phiên và dữ liệu. `Bridge.command()` gửi `CHAT_SEND` qua TCP. Bridge khóa tuần tự command vì giao thức chưa có request_id.
3. `transport/reader.py` ghép byte đến dấu xuống dòng, kiểm tra kích thước/UTF-8/JSON; `protocol.py` kiểm tra cấu trúc bốn chuỗi.
4. Scheduler xếp yêu cầu vào hàng của kết nối; chỉ cho một yêu cầu đang chạy trên mỗi kết nối. Các thiết bị khác nhau là các kết nối khác nhau.
5. `worker.py` lấy yêu cầu theo `policies.py`, gắn deadline rồi gọi dispatcher ngoài khóa scheduler.
6. `services/chat.py` xác định người nhận, kiểm tra bạn bè qua persistence, lưu một hàng tin nhắn. Người nhận không cần online.
7. Tin được đưa vào outbox của các phiên online liên quan. Gửi `CHAT_ACK` riêng cho phiên gửi của web sau khi lưu; có ID bản ghi và trạng thái stored.
8. Writer gửi socket. WebSocket báo revision thay đổi; web gọi `/api/state` để lấy catalog và phần lịch sử mới được phép đọc.
9. Người nhận offline đăng nhập sau sẽ thấy cuộc trò chuyện và lịch sử từ SQLite.

Không có bảo đảm exactly-once khi người dùng tự gửi lại sau lỗi mạng. Mỗi yêu cầu được xử lý có một lần insert; chưa có khóa idempotency qua các lần retry.

## Nhiều thiết bị

`server.names[username.lower()]` chứa tập `Session`, không còn một Session duy nhất. `user_id` vẫn là khóa dữ liệu; tag năm chữ số/tên hiển thị không tạo tài khoản mới. Presence hiển thị một người online nếu còn ít nhất một phiên. Cleanup chỉ bỏ phiên đã ngắt.

Web dùng CHAT_ACK riêng để tin từ thiết bị khác của chính mình không bị hiểu nhầm là phản hồi của lần gửi hiện tại. Lịch sử UI ghép theo ID SQLite, không theo nội dung tin.

## HTML/CSS/JavaScript

`web/app.js` chỉ nối các module và khôi phục phiên. `state.js` chứa trạng thái dùng chung; `dom.js` chứa helper tạo phần tử; `api.js` xử lý HTTP và lỗi. Những module giao diện còn lại chia theo màn hình/trách nhiệm.

Đây là ES modules chạy qua server HTTP, không cần bundler. HTTP chỉ cho tải các asset đã khai báo trong `http/assets.py`; không phục vụ thư mục Python hay DB.

## Quyền nhóm riêng

Danh sách nhóm, lịch sử, thêm thành viên và gửi tin đều kiểm tra quyền trên server/DB. Ẩn nút trên UI không thay thế kiểm tra quyền. Người đã rời nhóm không đọc lịch sử bằng cursor cũ. WebSocket chỉ truyền loại sự kiện và revision, không truyền tên nhóm hay nội dung riêng cho người ngoài.

## Tách module để bảo trì

- Sửa thuật toán: `policies.py`, rồi test scheduler.
- Thêm loại yêu cầu: parser/validation → dispatcher/service → persistence nếu cần → bridge/API/UI → test quyền và phản hồi.
- Không viết SQL trong reader/writer; không đọc socket trong scheduler.
- Không sao chép mã triển khai vào các file tương thích ở gốc. Chúng chỉ import lại public API.
- Các thread vẫn chia sẻ cùng đối tượng server/store/scheduler; tách file không tạo process hoặc worker mới.
