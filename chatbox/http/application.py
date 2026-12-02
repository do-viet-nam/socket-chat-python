"""Web sessions and application startup/shutdown."""

from collections import defaultdict, deque
import json
import secrets
import threading
import time
from chatbox.config import DEFAULT_DB
from chatbox.transport.server import ChatServer
from .errors import ApiError
from .bridge import Bridge
from .events import EventHub


class Application:
    def __init__(
        self, db_path=DEFAULT_DB, tcp_port=5000, max_clients=30, **scheduler_config
    ):
        self.backend = ChatServer(
            "127.0.0.1", tcp_port, max_clients, db_path, **scheduler_config
        )
        self.events = EventHub()
        self.backend.change_listener = self.events.publish
        self.backend_thread = threading.Thread(
            target=self.backend.serve_forever, daemon=True
        )
        self.backend_thread.start()
        if not self.backend.startup_complete.wait(5) or not self.backend.ready.is_set():
            raise RuntimeError(
                "Khong mo duoc TCP server. Dung server.py cu hoac doi --tcp-port."
            )
        self.sessions = {}
        self.lock = threading.Lock()
        self.attempts = defaultdict(deque)
        self.stopped = threading.Event()
        self.janitor = threading.Thread(target=self.cleanup, daemon=True)
        self.janitor.start()

    def cleanup(self):
        while not self.stopped.wait(10):
            now = time.monotonic()
            with self.lock:
                expired = [
                    token
                    for token, s in self.sessions.items()
                    if not s.alive.is_set()
                    or now - s.last_used > 1800
                    or now - s.created > 28800
                ]
                old = [self.sessions.pop(t) for t in expired]
                for ip in list(self.attempts):
                    if not self.attempts[ip] or now - self.attempts[ip][-1] > 60:
                        del self.attempts[ip]
            for s in old:
                s.close()

    def throttle(self, ip):
        now = time.monotonic()
        with self.lock:
            q = self.attempts[ip]
            while q and now - q[0] > 60:
                q.popleft()
            if len(q) >= 15:
                raise ApiError(
                    "AUTH_RATE_LIMIT",
                    "Bạn đã thử nhiều lần. Đợi một phút rồi thử lại.",
                    429,
                )
            q.append(now)

    def session(self, token, *, touch=True):
        with self.lock:
            s = self.sessions.get(token)
        if not s or not s.alive.is_set() or time.monotonic() - s.created > 28800:
            raise ApiError("SESSION_EXPIRED", "Vui lòng đăng nhập để tiếp tục.", 401)
        if touch:
            s.last_used = time.monotonic()
        return s

    def logout(self, token):
        # Close this device only. Other devices retain their TCP and web sessions.
        with self.lock:
            session = self.sessions.pop(token, None)
        if session:
            session.close()
            self.backend.change_listener()

    def login(self, name, password):
        s = Bridge(self.backend.port)
        try:
            reply = s.command("LOGIN", content=password, name=name)
            s.username = reply["receiver"]
            account = self.backend.store.find_user(s.username)
            s.user_id = account["id"]
            token = secrets.token_urlsafe(32)
            with self.lock:
                self.sessions[token] = s
            return token, s
        except Exception:
            s.close()
            raise

    def register(self, name, password):
        s = Bridge(self.backend.port)
        try:
            s.command("REGISTER", content=password, name=name)
        finally:
            s.close()

    def catalog(self, s):
        with self.backend.lock:
            online = {p.user_id for group in self.backend.names.values() for p in group}
        return self.backend.store.social_catalog(s.user_id, online)

    def social(self, s, data):
        return json.loads(
            s.command("SOCIAL", content=json.dumps(data, ensure_ascii=False))["content"]
        )

    def close(self):
        self.events.close()
        self.stopped.set()
        with self.lock:
            sessions = list(self.sessions.values())
            self.sessions.clear()
        for s in sessions:
            s.close()
        self.backend.stopped.set()
        self.backend_thread.join(8)
        self.janitor.join(2)
