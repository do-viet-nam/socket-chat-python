"""Map validated protocol commands to business functions."""

import json
import sqlite3
from chatbox.persistence.common import DataError
from chatbox.protocol import MAX_MESSAGE_BYTES, encode, packet, error
from .auth import authenticate
from .history import send_history
from .chat import deliver_chat
from chatbox.runtime.deadlines import checkpoint


def dispatch_request(server, session, message):
    try:
        dispatch_checked(server, session, message)
        if message["type"] in ("SOCIAL", "JOIN", "LEAVE"):
            server.change_listener()
    except DataError as exc:
        session.enqueue(
            encode(
                error(exc.code, str(exc), session.username or message.get("sender", ""))
            )
        )
    except sqlite3.Error:
        checkpoint()
        # Never print raw packets/passwords or DB data in error logs.
        print("[DB ERROR] Khong the thuc hien thao tac SQLite", flush=True)
        session.enqueue(
            encode(
                error(
                    "STORAGE_ERROR",
                    "Khong truy cap duoc CSDL; thu lai",
                    session.username or "",
                )
            )
        )


def dispatch_checked(server, session, message):
    kind = message["type"]
    if kind in ("ERROR", "PONG"):
        session.enqueue(encode(message))
        return
    if kind in ("REGISTER", "LOGIN"):
        authenticate(server, session, message)
        return
    if kind == "HELLO":
        raise DataError("LOGIN_REQUIRED", "HELLO khong dang nhap; hay dung LOGIN")
    if session.user_id is None:
        raise DataError("LOGIN_REQUIRED", "Can dang nhap truoc khi chat/xem lich su")
    if message["sender"] != session.username:
        raise DataError("SENDER_MISMATCH", "sender khac tai khoan da dang nhap")
    name = session.username
    if kind == "SOCIAL":
        try:
            data = json.loads(message["content"])
        except (ValueError, RecursionError):
            raise DataError("INVALID_REQUEST", "JSON không hợp lệ.")
        if not isinstance(data, dict):
            raise DataError("INVALID_REQUEST", "Cần JSON object.")
        result = server.store.social(session.user_id, data.get("action"), data)
        if data.get("action") == "group_leave" and data.get("target") == "@" + (
            session.room or ""
        ):
            with server.lock:
                server.remove_from_room_locked(session)
                session.room = None
        session.enqueue(
            encode(
                packet(
                    "SOCIAL_OK", "server", name, json.dumps(result, ensure_ascii=False)
                )
            )
        )
        return
    if kind == "HISTORY":
        send_history(server, session, message)
        return
    if kind == "LIST":
        with server.lock:
            content, _ = server.presence_locked()
        session.enqueue(encode(packet("USERS", "server", name, content)))
        return
    if kind == "ROOMS":
        groups = server.store.social_catalog(session.user_id, set())["rooms"]
        frame = encode(packet("ROOMS", "server", name, json.dumps({"rooms": groups})))
        if len(frame) > MAX_MESSAGE_BYTES:
            raise DataError(
                "RESPONSE_TOO_LARGE",
                "Danh sách dài; dùng giao diện web để xem tất cả nhóm.",
            )
        session.enqueue(frame)
        return
    if kind in ("JOIN", "LEAVE"):
        if kind == "LEAVE":
            if not session.room:
                raise DataError("GROUP_FORBIDDEN", "Chưa chọn nhóm.")
            server.store.social(
                session.user_id, "group_leave", {"target": "@" + session.room}
            )
            with server.lock:
                server.remove_from_room_locked(session)
                session.room = None
            session.enqueue(encode(packet("JOINED", "server", name, "")))
            return
        destination = message["content"].lower()
        server.store.require_access(session.user_id, "@" + destination)
        with server.lock:
            server.remove_from_room_locked(session)
            server.rooms.setdefault(destination, set()).add(session)
            session.room = destination
        session.enqueue(encode(packet("JOINED", "server", name, destination)))
        return
    deliver_chat(server, session, message)
