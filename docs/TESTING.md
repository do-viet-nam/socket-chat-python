# Kiểm thử và cách tự chạy

## Kết quả kiểm tra bản bàn giao

Chạy trên Linux, Python 3.12; không suy ra kết quả Windows/VMware từ số liệu này.

| Kiểm tra | Kết quả đã thực hiện |
|---|---|
| Toàn bộ Python unit/integration tests | 40/40 PASS, 28,917 giây |
| Chạy lại nhóm nâng cấp sau chỉnh validation cursor | 10/10 PASS, 9,301 giây |
| Stress TCP: 3 client × 5 tin | 15 tin lưu, 45/45 lượt nhận, PASS |
| Benchmark scheduler với 1, 2, 4 worker | Mỗi cấu hình chạy cả FCFS/RR/Priority; mỗi lượt đủ 100 yêu cầu, không failed |
| JavaScript module/DOM contract smoke | PASS import/export, binding phần tử, composer offline, tải 50+50+25 tin, ghép tin mới, logout |
| DB cũ | Migration trên bản sao tạm giữ nguyên số hàng các bảng, integrity_check OK |
| DB trong ZIP | Hash khớp DB đầu vào, không bị test ghi thêm dữ liệu |

**Chưa xác nhận bằng trình duyệt thực tế:** công cụ trình duyệt không truy cập được web local trong môi trường kiểm thử; tải Chromium cũng bị chặn. Bài JavaScript dùng DOM giả, không thay thế kiểm tra CSS/responsive hay hành vi trình duyệt thực. Cần chạy các bước UI bên dưới trên Windows. WebSocket đã được kiểm tra bằng kết nối socket thật: handshake, xác thực, Origin, push, ping/pong, đóng khi logout.

Các CSV mẫu trong `docs/measurements/` là benchmark mô phỏng scheduler (service 2 ms), không phải đo tải tối đa, CPU/RAM hoặc độ trễ chat web. Có ba client nên `peak_active` tối đa ba dù cấp bốn worker; không thể kết luận bốn worker luôn nhanh hơn hai từ thử nghiệm này.

## Thứ tự chạy lệnh trên máy bạn

Dừng web bằng Ctrl+C trước khi chạy bộ test để dễ đọc kết quả. Các test tự mở server/cổng/DB tạm; không cần bật server thủ công.

```powershell
py -m unittest discover -s tests -p "test_*.py" -v
py stress_test.py --clients 3 --messages 5
py benchmark_scheduler.py --workers 1 --output benchmark_1.csv
py benchmark_scheduler.py --workers 2 --output benchmark_2.csv
py benchmark_scheduler.py --workers 4 --output benchmark_4.csv
```

Lệnh sau chỉ là kiểm tra bổ sung JavaScript, cần Node.js; không cần Node để chạy web:

```powershell
node --experimental-vm-modules tools/check_frontend.mjs
```

Sau khi test xong, chạy ứng dụng:

```powershell
py web_app.py --scheduler rr --workers 4 --request-timeout 10
```

## Test nào kiểm tra việc gì?

| File trong `tests/` | Nội dung |
|---|---|
| `test_ping.py` | UTF-8/JSON, bốn trường, newline, PING/PONG |
| `test_client.py` | Client CLI và ánh xạ lệnh |
| `test_storage.py` | Đăng ký/xác thực, SQL, ràng buộc và lịch sử |
| `test_social.py` | Tag/hồ sơ, kết bạn, quyền nhóm |
| `test_integration.py` | Server TCP, giới hạn kết nối, frame, auth và cleanup |
| `test_web.py` | HTTP bridge, cookie, catalog và social API |
| `test_scheduler.py` | Thứ tự chính sách, aging, giới hạn hàng đợi và đồng bộ |
| `test_scheduler_tcp.py` | Scheduler tích hợp với TCP |
| `test_upgrades.py` | Offline, đa thiết bị, ACK khác nhau, cursor/quyền, WebSocket, timeout/rollback/watchdog |

Tên test cụ thể hiện khi chạy `-v`. Các log REJECT, SIZE ERROR, SLOW hoặc cảnh báo watchdog trong test có thể là tình huống cố ý. Kết luận ở cuối phải là **OK**, không chỉ dựa vào việc server in Listening.

## Chạy thử năm nâng cấp trên UI

1. **Chuẩn bị:** mở Chrome thường và Edge/Chrome ẩn danh; đăng ký hai tài khoản thử, tìm bằng tag và đồng ý kết bạn. Hai tab cùng profile thường chia sẻ cookie, không tính là hai phiên độc lập.
2. **Offline:** đăng xuất người nhận. Người gửi mở cuộc trò chuyện và gửi tin. Người nhận đăng nhập lại; tin phải có trong lịch sử. Người chưa kết bạn vẫn không được nhắn riêng.
3. **Lịch sử:** dùng cuộc trò chuyện có trên 50 tin. Ban đầu thấy 50 tin; bấm “Tải tin nhắn cũ hơn”. Số tin tăng, nội dung mới/cũ không trùng; gửi thêm tin trong lúc đã tải lịch sử, phần cũ vẫn còn.
4. **WebSocket:** mở DevTools → Network → WS; `/ws` phải trả 101. Gửi từ cửa sổ kia, cuộc trò chuyện cập nhật. Khi yên lặng không có `/api/state` lặp mỗi 1,4 giây. Ngắt/kết nối mạng lại phải nhận bù tin. Vẫn có ping/pong và HTTP sau sự kiện.
5. **Nhiều thiết bị:** đăng nhập cùng một tài khoản ở hai profile/trình duyệt. Cả hai thấy tin mới; logout một phiên, phiên kia tiếp tục gửi/nhận được.
6. **Timeout:** không chèn vòng lặp vô hạn vào server đang dùng. Chạy `test_upgrades.py` để kiểm tra worker bị chặn khóa rồi phục hồi và handler không hợp tác được watchdog ghi nhận. Bài test dùng DB tạm, không làm hỏng DB của bạn.
7. **Quyền nhóm và giao diện:** tạo nhóm, thêm bạn, mở thông tin/số thành viên, rời nhóm. Thử từ người ngoài và phiên khác: nhóm riêng không xuất hiện; API lịch sử bị từ chối sau khi rời. Kiểm tra thêm khung chat ở màn hình nhỏ.

Khi lỗi, gửi toàn bộ traceback/FAIL/ERROR ở cuối Terminal và Console/Network của trình duyệt; không gửi mật khẩu hay DB có dữ liệu riêng.
