# Worker, scheduler và yêu cầu bị treo

## Worker làm gì?

Worker lấy yêu cầu sẵn sàng từ scheduler, chạy nghiệp vụ, rồi trả quyền active. Reader chỉ nhận/parse TCP; writer chỉ gửi outbox. Bốn worker nghĩa là tối đa bốn handler đang chạy đồng thời, không phải toàn server chỉ có bốn thread.

FCFS chọn đầu hàng đủ điều kiện có sequence nhỏ nhất; RR một yêu cầu/client/lượt; Priority chọn ưu tiên hiệu dụng nhỏ nhất rồi FIFO khi hòa. Một client không có hai handler cùng chạy; đầu hàng của client phải xong mới đến yêu cầu sau.

`effective_priority = base_priority - floor(queue_wait / aging_seconds)`.

Aging giải quyết yêu cầu chờ lâu được tăng ưu tiên, không làm handler đang chạy kết thúc. RR ở đây không có preemption/time quantum CPU.

## Timeout mới

```powershell
py web_app.py --workers 4 --request-timeout 10
```

Thời gian 10 giây tính từ lúc worker bắt đầu chạy, không tính thời gian trong hàng đợi. Không phải cam kết HTTP trả lời đúng trong 10 giây; còn thời gian chờ hàng, bridge, network và dọn dẹp.

| Thành phần | Cách làm |
|---|---|
| `RequestBudget` | Deadline bằng monotonic clock, ContextVar riêng ngữ cảnh worker |
| `DeadlineLock` | Kiểm tra deadline trong khi đợi Lock/RLock; quá hạn ném RequestTimeout |
| SQLite | Giới hạn busy wait; progress handler kiểm tra deadline khi chạy nhiều bước VM |
| Transaction | Kiểm tra deadline trước commit; nếu chưa commit và đã quá hạn thì rollback |
| Watchdog | Đánh dấu quá hạn, cảnh báo và tăng metrics |
| Worker | Chỉ bỏ active trong finally khi handler thực sự thoát |

Lỗi trả về `REQUEST_TIMEOUT`. Khi đã lưu thành công nhưng bước phản hồi sau đó quá hạn/mất mạng, tin vẫn có thể tồn tại. Giao diện nhắc kiểm tra trạng thái trước khi gửi lại; không tự retry lệnh thay đổi dữ liệu.

```mermaid
flowchart TD
    A["Worker bắt đầu + deadline"] --> B["Chạy nghiệp vụ"]
    B --> C{"Gặp điểm kiểm tra?"}
    C -->|Có, còn hạn| B
    C -->|Có, quá hạn| D["Ném RequestTimeout"]
    D --> E["Rollback phần chưa commit / nhả khóa"]
    E --> F["Handler thoát; worker nhận việc tiếp"]
    C -->|Không, bị kẹt| G["Watchdog ghi overdue"]
    G --> H["Giữ active đến khi handler thực sự thoát"]
```

## Giới hạn phải nói đúng khi bảo vệ

**Không có cơ chế an toàn để cưỡng ép hủy mọi Python thread bị treo.** Vòng lặp vô hạn không checkpoint, thư viện bên ngoài chặn vô hạn, hay khóa không dùng wrapper vẫn có thể chiếm worker. Watchdog phát hiện chứ không giả vờ giải phóng worker.

Bản này xử lý các đường chờ khóa/SQLite đã được tích hợp deadline; test cả worker phục hồi và trường hợp không hợp tác vẫn giữ active. Nếu cần hard timeout cho mã không kiểm soát được, phải thiết kế process isolation, giao tiếp giữa process, rollback/recovery và idempotency. **Chưa dùng Process Pool** và chưa tuyên bố giải quyết mọi deadlock. Shutdown cũng có thể chờ handler không hợp tác.

Thứ tự khóa tiếp tục là `store.write_lock → server.lock`. Condition chỉ bảo vệ scheduler và nhả trước gọi nghiệp vụ. Timeout là lớp bảo vệ thêm, không thay cho thiết kế thứ tự khóa.

## Metrics khi Ctrl+C

- `accepted = completed + cancelled + pending + active` tại snapshot.
- `completed` gồm yêu cầu đã kết thúc kể cả lỗi; `failed` là ngoại lệ, `timed_out` là phần lỗi do RequestTimeout.
- `overdue` là số request được watchdog phát hiện quá hạn; `overdue_active` là số đang giữ active sau deadline. Hai số này không nhất thiết bằng timed_out vì thời điểm quét khác nhau.
- `pending`, `peak_pending`, `active`, `peak_active`, `admission_waits` mô tả hàng đợi.
- `mean_queue_wait_ms`, `p95_queue_wait_ms`, `mean_service_ms` mô tả thời gian. p95 tối đa 10.000 mẫu gần nhất; mean dùng toàn bộ yêu cầu hoàn tất.

Tài liệu nền: https://docs.python.org/3/library/threading.html và https://docs.python.org/3/library/sqlite3.html.
