# Giao thức và phần mở rộng

## TCP

TCP + UTF-8 + một JSON object trên mỗi dòng, kết thúc `\n`. Envelope vẫn gồm đúng bốn trường chuỗi: `type`, `sender`, `receiver`, `content`.

```json
{"type":"PING","sender":"Thanh","receiver":"server","content":"hello"}
```

PING hợp lệ trả PONG sender=server, receiver=sender của PING, content=ok. LOGIN/REGISTER, CHAT, HISTORY, LIST, ROOMS, JOIN, LEAVE, SOCIAL giữ nghiệp vụ trước đó. Xác thực nằm ở phiên TCP; không tin sender do client tự nhận.

## ACK riêng cho web

Client TCP cũ vẫn dùng CHAT và nhận CHAT echo. Web bridge dùng CHAT_SEND để phân biệt xác nhận lưu với CHAT gửi đến từ thiết bị khác.

```json
{"type":"CHAT_SEND","sender":"Thanh","receiver":"#12345","content":"Xin chào"}
{"type":"CHAT_ACK","sender":"server","receiver":"Thanh","content":"{\"id\":42,\"status\":\"stored\"}"}
```

`stored` chỉ xác nhận đã lưu DB. Chưa có trạng thái đã đọc, chống gửi trùng qua retry hay bảo đảm exactly-once.

## Lịch sử

`HISTORY.content` cũ là chuỗi số như `"50"` vẫn hoạt động. Mới hỗ trợ JSON nằm bên trong content:

```json
{"type":"HISTORY","sender":"Thanh","receiver":"#12345","content":"{\"limit\":50,\"before_id\":101}"}
```

- `before_id`: lấy tối đa 50 tin cũ hơn ID này.
- `after_id`: lấy tối đa 50 tin mới hơn ID này.
- Không truyền cả hai cùng lúc; cursor nguyên dương, limit 1..50.
- Kết quả theo thứ tự ID tăng dần, từng HISTORY_ITEM rồi HISTORY_END.
- Không truyền cursor: lấy 50 tin mới nhất. Mỗi lần đều kiểm tra bạn bè/thành viên nhóm.
- `has_more` của HTTP dựa trên trang đủ 50; có thể cần một lần tải rỗng để biết hết khi tổng tin chia hết cho 50.

## HTTP / WebSocket

| Endpoint | Vai trò |
|---|---|
| POST `/api/login`, `/api/register`, `/api/logout` | Phiên/tài khoản |
| GET `/api/state?target=...&after_id=...` | Catalog và tin mới của cuộc trò chuyện |
| GET `/api/history?target=...&before_id=...` | Trang lịch sử cũ |
| POST `/api/select`, `/api/send` | Chọn cuộc trò chuyện / gửi |
| POST `/api/social` | Hồ sơ, kết bạn, nhóm |
| GET `/api/info` | Thông tin người/nhóm được phép xem |
| GET `/ws` nâng cấp WebSocket | Push thông báo revision |

WebSocket yêu cầu cookie đăng nhập, Origin cùng Host, handshake version 13. Push `{"type":"refresh","revision":N}`. Trình duyệt đọc HTTP API sau sự kiện; không có polling 1,4 giây. Reconnect tăng dần 0,5→10 giây và đọc bù theo after_id, không gửi lại command tự động.

Endpoint chỉ phục vụ server-push và control frame ping/pong/close, không thương lượng compression, không nhận application data frame từ client. Đây không phải WebSocket framework đa dụng. Khung TCP protocol B và WebSocket frame là hai lớp khác nhau.

Tham khảo định dạng frame/handshake: https://www.rfc-editor.org/rfc/rfc6455.html.
