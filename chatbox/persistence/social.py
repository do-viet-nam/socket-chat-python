"""Social operations; composed into the single ChatStore facade."""

from contextlib import closing
import re
from .common import DataError, utc_now


class SocialMixin:
    @staticmethod
    def relation(conn, actor, peer):
        if actor == peer:
            return "self"
        row = conn.execute(
            "SELECT * FROM friendships WHERE low_id=? AND high_id=?",
            tuple(sorted((actor, peer))),
        ).fetchone()
        if not row:
            return "none"
        if row["status"] == "accepted":
            return "friends"
        return "outgoing" if row["requester_id"] == actor else "incoming"

    @classmethod
    def require_friend(cls, conn, actor, peer):
        if cls.relation(conn, actor, peer) != "friends":
            raise DataError(
                "FRIEND_REQUIRED",
                "Hai tài khoản cần chấp nhận kết bạn trước khi nhắn riêng.",
            )

    @staticmethod
    def group_id(room):
        if not isinstance(room, str) or not re.fullmatch(r"g_[1-9][0-9]{0,10}", room):
            raise DataError("GROUP_FORBIDDEN", "Bạn không có quyền truy cập nhóm này.")
        return int(room[2:])

    @classmethod
    def require_member(cls, conn, actor, room):
        gid = cls.group_id(room)
        row = conn.execute(
            """SELECT g.* FROM chat_groups g JOIN group_members m ON m.group_id=g.id
            WHERE g.id=? AND m.user_id=? AND g.archived=0""",
            (gid, actor),
        ).fetchone()
        if not row:
            raise DataError("GROUP_FORBIDDEN", "Bạn không có quyền truy cập nhóm này.")
        return row

    def require_access(self, actor, target):
        with closing(self.connect()) as conn:
            if target.startswith("@"):
                self.require_member(conn, actor, target[1:])
            else:
                peer = self.find_user(target)
                if not peer:
                    raise DataError("USER_NOT_FOUND", "Không tìm thấy tài khoản.")
                self.require_friend(conn, actor, peer["id"])

    def member_ids(self, actor, room):
        with self.write_lock, closing(self.connect()) as conn:
            self.require_member(conn, actor, room)
            return [
                r[0]
                for r in conn.execute(
                    "SELECT user_id FROM group_members WHERE group_id=?",
                    (self.group_id(room),),
                )
            ]

    def group_info(self, actor, room):
        with self.write_lock, closing(self.connect()) as conn:
            g = self.require_member(conn, actor, room)
            members = [
                self.profile_row(r)
                for r in conn.execute(
                    """SELECT u.* FROM users u JOIN group_members m ON m.user_id=u.id
                WHERE m.group_id=? ORDER BY m.joined_at,u.id""",
                    (g["id"],),
                )
            ]
            return {
                "id": g["id"],
                "key": "@g_" + str(g["id"]),
                "name": g["name"],
                "owner_id": g["owner_id"],
                "created_at": g["created_at"],
                "members": members,
                "count": len(members),
                "private": True,
            }

    def social(self, actor, action, data):
        """All mutation actor IDs come from the authenticated TCP session."""
        if not isinstance(data, dict):
            raise DataError("INVALID_REQUEST", "Dữ liệu không hợp lệ.")
        if action == "profile":
            return self.profile(actor, data.get("user_id", actor))
        if action == "find":
            handle = data.get("handle", "")
            if not isinstance(handle, str) or not re.fullmatch(r"#?[0-9]{5}", handle):
                raise DataError("INVALID_HANDLE", "Nhập ID 5 chữ số, ví dụ #03872.")
            user = self.find_user("#" + handle.lstrip("#"))
            if not user:
                raise DataError(
                    "USER_NOT_FOUND", "Không tìm thấy tài khoản mang mã này."
                )
            return self.profile(actor, user["id"])
        with self.write_lock, closing(self.connect()) as conn, conn:
            if action == "edit_profile":
                name, bio = data.get("display_name", ""), data.get("bio", "")
                if (
                    not isinstance(name, str)
                    or not 1 <= len(name.strip()) <= 40
                    or not isinstance(bio, str)
                    or len(bio) > 160
                    or "\x00" in name + bio
                ):
                    raise DataError(
                        "INVALID_PROFILE",
                        "Tên hiển thị 1–40 ký tự; giới thiệu tối đa 160 ký tự.",
                    )
                conn.execute(
                    "UPDATE users SET display_name=?,bio=? WHERE id=?",
                    (name.strip(), bio, actor),
                )
                return {"ok": True}
            if action in (
                "friend_request",
                "friend_accept",
                "friend_reject",
                "friend_cancel",
            ):
                peer = data.get("user_id")
                if (
                    type(peer) is not int
                    or peer == actor
                    or not conn.execute(
                        "SELECT 1 FROM users WHERE id=?", (peer,)
                    ).fetchone()
                ):
                    raise DataError("INVALID_USER", "Chọn tài khoản khác hợp lệ.")
                pair = tuple(sorted((actor, peer)))
                status = self.relation(conn, actor, peer)
                if action == "friend_request":
                    if status != "none":
                        raise DataError(
                            "REQUEST_EXISTS", "Đã có lời mời hoặc hai bạn đã kết bạn."
                        )
                    conn.execute(
                        "INSERT INTO friendships VALUES(?,?,?,'pending',?)",
                        (*pair, actor, utc_now()),
                    )
                elif action == "friend_cancel":
                    if status != "outgoing":
                        raise DataError(
                            "REQUEST_FORBIDDEN", "Không có lời mời do bạn gửi."
                        )
                    conn.execute(
                        "DELETE FROM friendships WHERE low_id=? AND high_id=?", pair
                    )
                else:
                    if status != "incoming":
                        raise DataError(
                            "REQUEST_FORBIDDEN",
                            "Chỉ người nhận lời mời mới được phản hồi.",
                        )
                    if action == "friend_accept":
                        conn.execute(
                            "UPDATE friendships SET status='accepted' WHERE low_id=? AND high_id=?",
                            pair,
                        )
                    else:
                        conn.execute(
                            "DELETE FROM friendships WHERE low_id=? AND high_id=?", pair
                        )
                return {"ok": True}
            if action == "group_create":
                name = data.get("name", "")
                ids = data.get("member_ids", [])
                if (
                    not isinstance(name, str)
                    or not 1 <= len(name.strip()) <= 50
                    or "\x00" in name
                ):
                    raise DataError("INVALID_GROUP", "Tên nhóm cần 1–50 ký tự.")
                if (
                    not isinstance(ids, list)
                    or not ids
                    or len(ids) > 49
                    or any(type(i) is not int for i in ids)
                ):
                    raise DataError(
                        "INVALID_MEMBERS", "Chọn từ 1 đến 49 người bạn để tạo nhóm."
                    )
                ids = set(ids) - {actor}
                if not ids:
                    raise DataError("INVALID_MEMBERS", "Chọn ít nhất một người bạn.")
                for uid in ids:
                    self.require_friend(conn, actor, uid)
                cur = conn.execute(
                    "INSERT INTO chat_groups(name,owner_id,created_at) VALUES(?,?,?)",
                    (name.strip(), actor, utc_now()),
                )
                gid = cur.lastrowid
                conn.executemany(
                    "INSERT INTO group_members VALUES(?,?,?)",
                    [(gid, i, utc_now()) for i in ids | {actor}],
                )
                return {"key": "@g_" + str(gid)}
            if action in ("group_add", "group_leave"):
                key = data.get("target", "")
                if not isinstance(key, str) or not key.startswith("@"):
                    raise DataError("GROUP_FORBIDDEN", "Nhóm không khả dụng.")
                g = self.require_member(conn, actor, key[1:])
                gid = g["id"]
                if action == "group_add":
                    uid = data.get("user_id")
                    if type(uid) is not int:
                        raise DataError("INVALID_USER", "ID tài khoản không hợp lệ.")
                    self.require_friend(conn, actor, uid)
                    if (
                        conn.execute(
                            "SELECT count(*) FROM group_members WHERE group_id=?",
                            (gid,),
                        ).fetchone()[0]
                        >= 50
                    ):
                        raise DataError("GROUP_FULL", "Nhóm tối đa 50 thành viên.")
                    conn.execute(
                        "INSERT OR IGNORE INTO group_members VALUES(?,?,?)",
                        (gid, uid, utc_now()),
                    )
                else:
                    conn.execute(
                        "DELETE FROM group_members WHERE group_id=? AND user_id=?",
                        (gid, actor),
                    )
                    next_member = conn.execute(
                        "SELECT user_id FROM group_members WHERE group_id=? ORDER BY joined_at,user_id LIMIT 1",
                        (gid,),
                    ).fetchone()
                    if not next_member:
                        conn.execute(
                            "UPDATE chat_groups SET archived=1 WHERE id=?", (gid,)
                        )
                    elif g["owner_id"] == actor:
                        conn.execute(
                            "UPDATE chat_groups SET owner_id=? WHERE id=?",
                            (next_member[0], gid),
                        )
                return {"ok": True}
        raise DataError("UNKNOWN_ACTION", "Thao tác chưa được hỗ trợ.")

    def social_catalog(self, actor, online):
        with self.write_lock, closing(self.connect()) as conn:
            me = self.profile_row(
                conn.execute("SELECT * FROM users WHERE id=?", (actor,)).fetchone()
            )
            me["username"] = conn.execute(
                "SELECT username FROM users WHERE id=?", (actor,)
            ).fetchone()[0]
            me["instance"] = conn.execute(
                "SELECT value FROM app_meta WHERE key='instance'"
            ).fetchone()[0]
            rows = conn.execute(
                """SELECT u.* FROM users u JOIN friendships f
                ON u.id=CASE WHEN f.low_id=? THEN f.high_id ELSE f.low_id END
                WHERE f.low_id=? OR f.high_id=?""",
                (actor, actor, actor),
            ).fetchall()
            people = []
            requests = []
            for r in rows:
                p = self.profile_row(r)
                p["relationship"] = self.relation(conn, actor, p["id"])
                p["online"] = p["id"] in online
                (people if p["relationship"] == "friends" else requests).append(p)
            groups = []
            conversations = []
            for g in conn.execute(
                """SELECT g.* FROM chat_groups g JOIN group_members m ON m.group_id=g.id
                WHERE m.user_id=? AND g.archived=0 ORDER BY g.id""",
                (actor,),
            ).fetchall():
                key = "@g_" + str(g["id"])
                count = conn.execute(
                    "SELECT count(*) FROM group_members WHERE group_id=?", (g["id"],)
                ).fetchone()[0]
                groups.append(
                    {
                        "name": "g_" + str(g["id"]),
                        "title": g["name"],
                        "members": count,
                        "key": key,
                        "private": True,
                    }
                )
                last = conn.execute(
                    """SELECT m.*,u.display_name AS sender FROM messages m JOIN users u ON u.id=m.sender_id
                    WHERE m.group_id=? ORDER BY m.id DESC LIMIT 1""",
                    (g["id"],),
                ).fetchone()
                c = {
                    "key": key,
                    "name": g["name"],
                    "group": True,
                    "members": count,
                    "private": True,
                }
                conversations.append(c | self.preview(last))
            for p in people:
                last = conn.execute(
                    """SELECT m.*,u.display_name AS sender FROM messages m JOIN users u ON u.id=m.sender_id
                    WHERE kind='private' AND ((sender_id=? AND receiver_id=?) OR (sender_id=? AND receiver_id=?))
                    ORDER BY m.id DESC LIMIT 1""",
                    (actor, p["id"], p["id"], actor),
                ).fetchone()
                conversations.append(
                    {
                        "key": "#" + p["tag"],
                        "name": p["display_name"],
                        "handle": p["handle"],
                        "user_id": p["id"],
                        "group": False,
                        "online": p["online"],
                    }
                    | self.preview(last)
                )
            return {
                "user": me,
                "people": people,
                "requests": requests,
                "rooms": groups,
                "conversations": conversations,
            }

    @staticmethod
    def preview(row):
        if not row:
            return {
                "last_id": 0,
                "preview": "Bắt đầu cuộc trò chuyện",
                "sender": "",
                "timestamp": None,
            }
        return {
            "last_id": row["id"],
            "preview": row["content"],
            "sender": row["sender"],
            "sender_id": row["sender_id"],
            "timestamp": row["created_at"],
        }
