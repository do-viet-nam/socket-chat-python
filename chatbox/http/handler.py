"""HTTP routes and response headers. No SQL or password hashing here."""

from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import sqlite3
from urllib.parse import parse_qs, urlsplit
from chatbox.config import WEB_ROOT
from chatbox.persistence.common import DataError
from .errors import ApiError
from .websocket import serve_events
from .assets import ASSETS
from chatbox.protocol import history_options
from chatbox.runtime.deadlines import RequestBudget, RequestTimeout, use_budget


class Handler(BaseHTTPRequestHandler):
    server_version = "Chatbox/2.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def token(self):
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except Exception:
            return ""
        return cookie["chatbox_session"].value if "chatbox_session" in cookie else ""

    def reply(self, status, data, mime="application/json; charset=utf-8", cookie=None):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "same-origin")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'",
        )
        if cookie is not None:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def cookie(self, token):
        return f"chatbox_session={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={28800 if token else 0}"

    def do_GET(self):
        if urlsplit(self.path).path == "/ws":
            return self.get_route()
        try:
            with use_budget(RequestBudget(12)):
                return self.get_route()
        except RequestTimeout:
            self.reply(504, {"error": "REQUEST_TIMEOUT", "message": "Yêu cầu quá hạn."})

    def get_route(self):
        try:
            path = urlsplit(self.path).path
            if path == "/ws":
                serve_events(self)
                return
            assets = ASSETS
            if path in assets:
                file = WEB_ROOT / assets[path]
                mime = {
                    ".html": "text/html; charset=utf-8",
                    ".css": "text/css; charset=utf-8",
                    ".js": "text/javascript; charset=utf-8",
                }[file.suffix]
                self.reply(200, file.read_bytes(), mime)
                return
            if path == "/api/info":
                s = self.server.app.session(self.token())
                q = parse_qs(urlsplit(self.path).query)
                if "user_id" in q:
                    info = self.server.app.backend.store.profile(
                        s.user_id, int(q["user_id"][0])
                    )
                else:
                    target = q.get("target", [""])[0]
                    if not target.startswith("@"):
                        raise ApiError("INVALID_TARGET", "Chọn nhóm hợp lệ.")
                    info = self.server.app.backend.store.group_info(
                        s.user_id, target[1:]
                    )
                self.reply(200, info)
                return
            if path == "/api/history":
                session = self.server.app.session(self.token())
                query = parse_qs(urlsplit(self.path).query)
                target = query.get("target", [""])[0]
                if not target:
                    raise ApiError("INVALID_TARGET", "Chọn cuộc trò chuyện.")
                options = {"limit": 50}
                try:
                    for name in ("before_id", "after_id"):
                        if name in query:
                            options[name] = int(query[name][0])
                    history_options(json.dumps(options))
                except ValueError:
                    raise ApiError(
                        "INVALID_CURSOR", "Cursor lịch sử không hợp lệ."
                    ) from None
                rows = session.command("HISTORY", target, json.dumps(options))
                self.reply(200, {"messages": rows, "has_more": len(rows) == 50})
                return
            if path != "/api/state":
                raise ApiError("NOT_FOUND", "Không tìm thấy.", 404)
            s = self.server.app.session(self.token())
            target = parse_qs(urlsplit(self.path).query).get("target", [""])[0]
            state = self.server.app.catalog(s)
            # A group removed by another session must disappear immediately.
            keys = {c["key"] for c in state["conversations"]}
            if target and target not in keys:
                target = ""
            query = parse_qs(urlsplit(self.path).query)
            options = {"limit": 50}
            if "after_id" in query:
                try:
                    options["after_id"] = int(query["after_id"][0])
                    history_options(json.dumps(options))
                except ValueError:
                    raise ApiError(
                        "INVALID_CURSOR", "Cursor lịch sử không hợp lệ."
                    ) from None
            state["messages"] = (
                s.command("HISTORY", target, json.dumps(options)) if target else []
            )
            state["target"] = target
            self.reply(200, state)
        except RequestTimeout:
            raise
        except DataError as exc:
            self.reply(403, {"error": exc.code, "message": str(exc)})
        except ApiError as exc:
            self.reply(exc.status, {"error": exc.code, "message": str(exc)})
        except (OSError, sqlite3.Error, ValueError, KeyError):
            self.reply(
                503,
                {
                    "error": "SERVER_ERROR",
                    "message": "Chưa kết nối được server. Vui lòng thử lại.",
                },
            )

    def do_POST(self):
        try:
            with use_budget(RequestBudget(15)):
                return self.post_route()
        except RequestTimeout:
            self.reply(
                504,
                {
                    "error": "REQUEST_TIMEOUT",
                    "message": "Yêu cầu quá hạn; kiểm tra trạng thái trước khi thử lại.",
                },
            )

    def post_route(self):
        try:
            if (
                self.headers.get("X-Chatbox-Client") != "web"
                or self.headers.get("Content-Type", "").split(";")[0]
                != "application/json"
            ):
                raise ApiError("INVALID_REQUEST", "Yêu cầu không hợp lệ.", 403)
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 8192:
                raise ApiError("INVALID_REQUEST", "Nội dung quá dài hoặc trống.")
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ApiError("INVALID_REQUEST", "Dữ liệu không hợp lệ.")
            path = urlsplit(self.path).path
            app = self.server.app
            if path in ("/api/login", "/api/register"):
                app.throttle(self.client_address[0])
                name, password = data.get("username"), data.get("password")
                if (
                    not isinstance(name, str)
                    or not isinstance(password, str)
                    or not name
                ):
                    raise ApiError("INVALID_REQUEST", "Nhập tên tài khoản và mật khẩu.")
                if path == "/api/register":
                    app.register(name, password)
                    self.reply(200, {"ok": True})
                    return
                app.logout(self.token())
                token, s = app.login(name, password)
                self.reply(
                    200, {"user": app.catalog(s)["user"]}, cookie=self.cookie(token)
                )
                return
            if path == "/api/logout":
                app.logout(self.token())
                self.reply(200, {"ok": True}, cookie=self.cookie(""))
                return
            s = app.session(self.token())
            if path == "/api/social":
                self.reply(200, app.social(s, data))
                return
            target = data.get("target")
            if not isinstance(target, str) or not re.fullmatch(
                r"@[A-Za-z0-9_]{1,20}|#[0-9]{5}", target
            ):
                raise ApiError("INVALID_TARGET", "Tên người hoặc nhóm không hợp lệ.")
            if path == "/api/select":
                if target.startswith("@"):
                    r = s.command("JOIN", content=target[1:])
                    s.room = r["content"]
                    target = "@" + s.room
                else:
                    user = app.backend.store.find_user(target)
                    if not user:
                        raise ApiError(
                            "USER_NOT_FOUND", "Không tìm thấy tài khoản này."
                        )
                    app.backend.store.require_access(s.user_id, target)
                    target = "#" + user["tag"]
                self.reply(200, {"target": target})
                return
            if path == "/api/send":
                content = data.get("content")
                if not isinstance(content, str):
                    raise ApiError("INVALID_CONTENT", "Tin nhắn phải là văn bản.")
                ack = s.command("CHAT", target, content)
                self.reply(200, {"ok": True, **json.loads(ack["content"])})
                return
            raise ApiError("NOT_FOUND", "Không tìm thấy.", 404)
        except RequestTimeout:
            raise
        except DataError as exc:
            self.reply(403, {"error": exc.code, "message": str(exc)})
        except ApiError as exc:
            self.reply(exc.status, {"error": exc.code, "message": str(exc)})
        except (ValueError, UnicodeError):
            self.reply(
                400, {"error": "INVALID_REQUEST", "message": "Dữ liệu không hợp lệ."}
            )
        except (OSError, sqlite3.Error, KeyError):
            self.reply(
                503,
                {
                    "error": "SERVER_ERROR",
                    "message": "Chưa kết nối được server. Vui lòng thử lại.",
                },
            )


def make_http(app, host="127.0.0.1", port=8765):
    http = ThreadingHTTPServer((host, port), Handler)
    http.app = app
    return http
