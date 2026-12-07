"""Persist chat through the batch writer; publish only after commit."""

import json
from chatbox.persistence.common import DataError
from chatbox.protocol import encode, packet


def deliver_chat(server, session, message):
    target_name = message["receiver"]
    sender_id = session.user_id
    sender_name = session.username
    content = message["content"]
    kind = message["type"]

    if target_name == "*" or target_name.startswith("@"):
        room = session.room if target_name == "*" else target_name[1:].lower()
        if not room:
            raise DataError("GROUP_FORBIDDEN", "Chưa chọn nhóm.")
        peer = None
    else:
        room = None
        peer = server.store.find_user(target_name)
        if not peer:
            raise DataError("USER_NOT_FOUND", "Không tìm thấy tài khoản.")

    def insert(conn):
        if room is not None:
            message_id = server.store.insert_message(conn, sender_id, content, room=room)
            ids = {r[0] for r in conn.execute(
                "SELECT user_id FROM group_members WHERE group_id=?",
                (server.store.group_id(room),),
            )}
            return message_id, ids, "@" + room
        message_id = server.store.insert_message(
            conn, sender_id, content, receiver_id=peer["id"]
        )
        return message_id, {sender_id, peer["id"]}, peer["username"]

    def publish(result):
        message_id, ids, recipient_name = result
        with server.lock:
            recipients = [
                p for group in server.names.values() for p in group if p.user_id in ids
            ]
        data = encode(packet("CHAT", sender_name, recipient_name, content))
        for recipient in recipients:
            if recipient is not session or kind == "CHAT":
                recipient.enqueue(data)
        if kind == "CHAT_SEND":
            session.enqueue(encode(packet(
                "CHAT_ACK", "server", sender_name,
                json.dumps({"id": message_id, "status": "stored"}),
            )))

    # Never hold store.write_lock on this thread while waiting for the writer.
    server.batch_writer.submit(insert, publish)
    server.change_listener()
