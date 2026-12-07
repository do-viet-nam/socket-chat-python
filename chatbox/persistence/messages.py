"""Messages operations; composed into the single ChatStore facade."""

from contextlib import closing
from .common import DataError, utc_now


class MessagesMixin:
    def save_message(self, sender_id, content, *, receiver_id=None, room=None):
        with self.write_lock, closing(self.connect()) as conn, conn:
            return self.insert_message(conn, sender_id, content, receiver_id=receiver_id, room=room)

    def insert_message(self, conn, sender_id, content, *, receiver_id=None, room=None):
        """Insert using the caller-owned transaction; never commit here."""
        if (receiver_id is None) == (room is None):
            raise ValueError("Choose exactly one receiver_id or room")
        if not isinstance(content, str) or not content.strip() or len(content) > 500:
            raise DataError(
                "INVALID_CONTENT", "Noi dung can 1-500 ky tu va khong chi khoang trang"
            )
        # Reject NUL (SQLite length stops at it) and invalid Unicode consistently.
        if "\x00" in content:
            raise DataError("INVALID_CONTENT", "Khong ho tro ky tu NUL")
        content.encode("utf-8")
        if room is None:
            self.require_friend(conn, sender_id, receiver_id)
        else:
            self.require_member(conn, sender_id, room)
        cur = conn.execute(
            "INSERT INTO messages(kind,sender_id,receiver_id,room,content,created_at,group_id) VALUES(?,?,?,?,?,?,?)",
            (
                "room" if room is not None else "private",
                sender_id,
                receiver_id,
                room,
                content,
                utc_now(),
                self.group_id(room) if room else None,
            ),
        )
        return cur.lastrowid

    @staticmethod
    def check_limit(limit):
        if type(limit) is not int or not 1 <= limit <= 50:
            raise DataError("INVALID_LIMIT", "So tin lich su phai trong 1..50")

    @staticmethod
    def rows_to_messages(rows):
        return [
            {
                "id": r["id"],
                "sender": r["sender"],
                "receiver": "@" + r["room"] if r["kind"] == "room" else r["recipient"],
                "sender_id": r["sender_id"],
                "receiver_id": r["receiver_id"],
                "content": r["content"],
                "timestamp": r["created_at"],
            }
            for r in reversed(rows)
        ]

    def get_private_history(
        self, actor_id, peer_name, limit=20, *, before_id=None, after_id=None
    ):
        self.check_limit(limit)
        clause, args, order = history_cursor(before_id, after_id)
        peer = self.find_user(peer_name)
        if peer is None:
            raise DataError("USER_NOT_FOUND", "Tài khoản người nhận không tồn tại")
        with self.write_lock, closing(self.connect()) as conn:
            self.require_friend(conn, actor_id, peer["id"])
            rows = conn.execute(
                """SELECT m.*, s.display_name AS sender, ('#'||r.tag) AS recipient
                FROM messages m JOIN users s ON s.id=m.sender_id
                LEFT JOIN users r ON r.id=m.receiver_id
                WHERE m.kind='private' AND ((m.sender_id=? AND m.receiver_id=?)
                OR (m.sender_id=? AND m.receiver_id=?))"""
                + clause
                + " ORDER BY m.id "
                + order
                + " LIMIT ?",
                (actor_id, peer["id"], peer["id"], actor_id, *args, limit),
            ).fetchall()
        return self.rows_to_messages(rows if order == "DESC" else list(reversed(rows)))

    def get_room_history(
        self, room, limit=20, *, actor_id=None, before_id=None, after_id=None
    ):
        self.check_limit(limit)
        clause, args, order = history_cursor(before_id, after_id)
        with self.write_lock, closing(self.connect()) as conn:
            self.require_member(conn, actor_id, room)
            rows = conn.execute(
                """SELECT m.*, s.display_name AS sender, NULL AS recipient
                FROM messages m JOIN users s ON s.id=m.sender_id
                WHERE m.kind='room' AND m.group_id=?"""
                + clause
                + " ORDER BY m.id "
                + order
                + " LIMIT ?",
                (self.group_id(room), *args, limit),
            ).fetchall()
        return self.rows_to_messages(rows if order == "DESC" else list(reversed(rows)))


def history_cursor(before_id, after_id):
    if before_id is not None and after_id is not None:
        raise DataError("INVALID_CURSOR", "Chỉ chọn một cursor")
    for cursor in (before_id, after_id):
        if cursor is not None and (type(cursor) is not int or not 0 < cursor < 2**63):
            raise DataError("INVALID_CURSOR", "Cursor phải là ID dương")
    if before_id is not None:
        return " AND m.id < ?", (before_id,), "DESC"
    if after_id is not None:
        return " AND m.id > ?", (after_id,), "ASC"
    return "", (), "DESC"
