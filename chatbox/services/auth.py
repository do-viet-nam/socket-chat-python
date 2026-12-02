"""Account registration and authenticated sessions."""

import time
from chatbox.persistence.common import DataError
from chatbox.protocol import encode, packet, error


def authenticate(server, session, message):
    name, kind = message["sender"], message["type"]
    if session.user_id is not None:
        session.enqueue(
            encode(
                error(
                    "ALREADY_LOGGED_IN",
                    "Thoat ket noi truoc khi doi tai khoan",
                    session.username,
                )
            )
        )
        return
    if time.monotonic() < session.next_login:
        session.enqueue(
            encode(error("AUTH_RATE_LIMIT", "Doi 1 giay roi thu lai", name))
        )
        return
    if not server.auth_slots.acquire(blocking=False):
        session.enqueue(
            encode(error("SERVER_BUSY", "Dang xu ly nhieu dang nhap; thu lai", name))
        )
        return
    try:
        if kind == "REGISTER":
            account = server.store.register_user(name, message["content"])
            session.enqueue(
                encode(
                    packet(
                        "REGISTER_OK", "server", account["username"], "Hay dang nhap"
                    )
                )
            )
            return
        try:
            account = server.store.authenticate_user(name, message["content"])
        except DataError:
            session.next_login = time.monotonic() + 1.0
            raise
    finally:
        server.auth_slots.release()
    with server.lock:
        session.username = account["username"]
        session.user_id = account["id"]
        session.room = None
        server.names.setdefault(session.username.lower(), set()).add(session)
        server.revision += 1
        snapshot = server.presence_locked()
    session.enqueue(encode(packet("LOGIN_OK", "server", session.username, "")))
    server.publish_presence(snapshot)
    server.change_listener()
