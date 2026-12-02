"""History request and bounded response framing."""

import json
from chatbox.persistence.common import DataError
from chatbox.protocol import MAX_MESSAGE_BYTES, encode, packet, history_options


def send_history(server, session, message):
    options, target = history_options(message["content"]), message["receiver"]
    if target == "*" or target.startswith("@"):
        with server.lock:
            room = session.room
        room = room if target == "*" else target[1:].lower()
        target = "@" + (room or "")
        rows = server.store.get_room_history(room, actor_id=session.user_id, **options)
    else:
        rows = server.store.get_private_history(session.user_id, target, **options)
    summary = json.dumps({"target": target, "count": len(rows)}, ensure_ascii=False)
    frames = [packet("HISTORY_BEGIN", "server", session.username, summary)]
    frames += [
        packet(
            "HISTORY_ITEM",
            "server",
            session.username,
            json.dumps(row, ensure_ascii=False),
        )
        for row in rows
    ]
    frames += [packet("HISTORY_END", "server", session.username, summary)]
    # Validate the complete batch BEFORE sending BEGIN.
    data = [encode(frame) for frame in frames]
    if any(len(frame) > MAX_MESSAGE_BYTES for frame in data):
        raise DataError("HISTORY_TOO_LARGE", "Mot tin luu tru vuot gioi han frame")
    for frame in data:
        if not session.enqueue(frame):
            break
