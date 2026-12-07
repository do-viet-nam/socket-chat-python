"""Persist one row per request, fan out to devices, acknowledge database save."""

import json
from chatbox.persistence.common import DataError
from chatbox.protocol import encode, packet


def deliver_chat(server, session, message):
    target_name = message["receiver"]
    with server.store.write_lock:
        if target_name == "*" or target_name.startswith("@"):
            room = session.room if target_name == "*" else target_name[1:].lower()
            ids = set(server.store.member_ids(session.user_id, room))
            message_id = server.store.save_message(
                session.user_id, message["content"], room=room
            )
            recipient_name = "@" + room
        else:
            peer = server.store.find_user(target_name)
            if not peer:
                raise DataError("USER_NOT_FOUND", "Không tìm thấy tài khoản.")
            # save_message rechecks friendship in the transaction, even offline.
            message_id = server.store.save_message(
                session.user_id, message["content"], receiver_id=peer["id"]
            )
            ids = {session.user_id, peer["id"]}
            recipient_name = peer["username"]
        with server.lock:
            recipients = [
                p for group in server.names.values() for p in group if p.user_id in ids
            ]
        data = encode(
            packet("CHAT", session.username, recipient_name, message["content"])
        )
        for recipient in recipients:
            # Web uses a distinct acknowledgement; unsolicited CHAT cannot satisfy it.
            if recipient is not session or message["type"] == "CHAT":
                recipient.enqueue(data)
        if message["type"] == "CHAT_SEND":
            session.enqueue(
                encode(
                    packet(
                        "CHAT_ACK",
                        "server",
                        session.username,
                        json.dumps({"id": message_id, "status": "stored"}),
                    )
                )
            )
    server.change_listener()
