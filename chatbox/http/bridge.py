"""One web login session owns one authenticated TCP bridge."""

import json
import queue
import socket
import threading
import time
from chatbox.protocol import encode, packet
from .errors import ApiError
from chatbox.runtime.deadlines import DeadlineLock


class Bridge:
    """One browser session = one TCP connection. Serialize requests (no request_id)."""

    def __init__(self, port):
        self.conn = socket.create_connection(("127.0.0.1", port), timeout=5)
        self.conn.settimeout(None)
        self.username = ""
        self.user_id = None
        self.room = ""
        self.responses = queue.Queue(maxsize=256)
        self.lock = DeadlineLock()
        self.alive = threading.Event()
        self.alive.set()
        self.last_used = time.monotonic()
        self.created = self.last_used
        self.reader = threading.Thread(target=self.read_loop, daemon=True)
        self.reader.start()

    def read_loop(self):
        try:
            with self.conn.makefile("rb") as reader:
                while self.alive.is_set():
                    line = reader.readline(4097)
                    if not line or len(line) > 4096 or not line.endswith(b"\n"):
                        break
                    msg = json.loads(line.decode("utf-8"))
                    if msg["type"] == "USERS":
                        continue
                    if msg["type"] == "CHAT":
                        continue
                    self.responses.put_nowait(msg)
        except (OSError, ValueError, KeyError, queue.Full):
            pass
        finally:
            self.alive.clear()
            try:
                self.responses.put_nowait(None)
            except queue.Full:
                pass

    def command(self, kind, target="server", content="", name=None):
        with self.lock:
            if not self.alive.is_set():
                raise ApiError(
                    "SESSION_EXPIRED", "Kết nối đã đóng. Vui lòng đăng nhập lại.", 401
                )
            while True:
                try:
                    self.responses.get_nowait()
                except queue.Empty:
                    break
            message = packet(
                "CHAT_SEND" if kind == "CHAT" else kind,
                name or self.username,
                target,
                content,
            )
            data = encode(message)
            if len(data) > 4096:
                raise ApiError("MESSAGE_TOO_LARGE", "Nội dung quá dài.")
            self.conn.sendall(data)
            expected = {
                "REGISTER": "REGISTER_OK",
                "LOGIN": "LOGIN_OK",
                "JOIN": "JOINED",
                "CHAT": "CHAT_ACK",
                "HISTORY": "HISTORY_END",
                "SOCIAL": "SOCIAL_OK",
            }[kind]
            rows = []
            deadline = time.monotonic() + 12
            while True:
                try:
                    reply = self.responses.get(
                        timeout=max(0.01, deadline - time.monotonic())
                    )
                except queue.Empty:
                    self.close()
                    raise ApiError(
                        "TIMEOUT", "Server phản hồi quá chậm. Hãy đăng nhập lại.", 401
                    )
                if reply is None:
                    raise ApiError(
                        "SESSION_EXPIRED",
                        "Kết nối đã đóng. Vui lòng đăng nhập lại.",
                        401,
                    )
                if reply["type"] == "ERROR":
                    code, _, text = reply["content"].partition(": ")
                    raise ApiError(code, text or "Yêu cầu không thành công.")
                if reply["type"] == "HISTORY_ITEM":
                    rows.append(json.loads(reply["content"]))
                if reply["type"] == expected:
                    if kind == "HISTORY":
                        return rows
                    return reply

    def close(self):
        self.alive.clear()
        try:
            self.conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.conn.close()
