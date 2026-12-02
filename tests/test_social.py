"""Authorization, ID allocation, persistence and old-data migration regressions."""

from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from storage import ChatStore, DataError
from test_support import Harness, PASSWORD, befriend, make_group


class SocialTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "test.db"
        self.store = ChatStore(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_random_tag_collision_leading_zero_rename_and_restart(self):
        with patch("storage.secrets.randbelow", side_effect=[7, 7, 42]):
            a = self.store.register_user("login_a", PASSWORD)
            b = self.store.register_user("login_b", PASSWORD)
        self.assertEqual(a["tag"], "00007")
        self.assertEqual(b["tag"], "00042")
        befriend(self.store, a["id"], b["id"])
        key = make_group(self.store, a["id"], [b["id"]])
        self.store.save_message(a["id"], "retained", receiver_id=b["id"])
        self.store.save_message(a["id"], "group retained", room=key)
        self.store.social(
            a["id"], "edit_profile", {"display_name": "Tên giống nhau", "bio": "bio"}
        )
        self.store.social(
            b["id"], "edit_profile", {"display_name": "Tên giống nhau", "bio": ""}
        )
        newer = ChatStore(self.path)
        self.assertEqual(newer.find_user("#00007")["id"], a["id"])
        self.assertEqual(newer.authenticate_user("login_a", PASSWORD)["id"], a["id"])
        self.assertEqual(
            newer.get_private_history(a["id"], "#00042")[0]["content"], "retained"
        )
        self.assertEqual(newer.group_info(b["id"], key)["count"], 2)
        self.assertEqual(
            newer.get_room_history(key, actor_id=b["id"])[0]["content"],
            "group retained",
        )
        self.assertEqual(
            newer.profile(a["id"], b["id"])["display_name"], "Tên giống nhau"
        )

    def test_pending_requests_reject_cancel_and_racing_decisions(self):
        a = self.store.register_user("Nam", PASSWORD)["id"]
        b = self.store.register_user("Lan", PASSWORD)["id"]
        self.store.social(a, "friend_request", {"user_id": b})
        with self.assertRaises(DataError):
            self.store.save_message(a, "blocked", receiver_id=b)
        self.store.social(b, "friend_reject", {"user_id": a})
        self.store.social(a, "friend_request", {"user_id": b})
        self.store.social(a, "friend_cancel", {"user_id": b})
        self.store.social(a, "friend_request", {"user_id": b})

        def decide(action):
            try:
                self.store.social(b, action, {"user_id": a})
                return "ok"
            except DataError:
                return "denied"

        with ThreadPoolExecutor(max_workers=2) as pool:
            r = list(pool.map(decide, ["friend_accept", "friend_reject"]))
        self.assertEqual(sorted(r), ["denied", "ok"])

    def test_migrate_old_accounts_preserve_ids_no_public_history_leak(self):
        old = Path(self.tmp.name) / "old.db"
        with closing(sqlite3.connect(old)) as c, c:
            c.executescript(
                """CREATE TABLE users(id INTEGER PRIMARY KEY,username TEXT UNIQUE COLLATE NOCASE,salt BLOB,password_hash BLOB,iterations INTEGER,created_at TEXT);
            CREATE TABLE messages(id INTEGER PRIMARY KEY AUTOINCREMENT,kind TEXT,sender_id INTEGER,receiver_id INTEGER,room TEXT,content TEXT,created_at TEXT);"""
            )
            digest = hashlib.pbkdf2_hmac(
                "sha256", PASSWORD.encode(), b"fixture-salt", 1000
            )
            for i, name in [(11, "OldA"), (22, "OldB")]:
                c.execute(
                    "INSERT INTO users VALUES(?,?,?,?,?,?)",
                    (i, name, b"fixture-salt", digest, 1000, "2026-01-01T00:00:00Z"),
                )
            c.execute(
                "INSERT INTO messages(kind,sender_id,room,content,created_at) VALUES('room',11,'g_1','old public content','2026-01-01T00:00:00Z')"
            )
        migrated = ChatStore(old)
        self.assertEqual(migrated.authenticate_user("OldA", PASSWORD)["id"], 11)
        self.assertTrue(list(old.parent.glob("old.db.before-social-*.bak")))
        self.assertEqual(migrated.social_catalog(11, set())["rooms"], [])
        befriend(migrated, 11, 22)
        room = make_group(migrated, 11, [22])
        self.assertEqual(room, "g_1")
        self.assertEqual(migrated.get_room_history(room, actor_id=11), [])
        with closing(migrated.connect()) as c:
            self.assertEqual(
                c.execute("SELECT count(*) FROM messages").fetchone()[0], 1
            )


class TCPPrivacyTests(unittest.TestCase):
    def test_raw_tcp_cannot_bypass_friend_or_private_group_permissions(self):
        h = Harness()
        try:
            for n in ["Nam", "Lan", "Other"]:
                h.server.store.register_user(n, PASSWORD)
            a, b, c = h.peer(), h.peer(), h.peer()
            for p, n in [(a, "Nam"), (b, "Lan"), (c, "Other")]:
                p.login(n)
            a.send("CHAT", "Nam", "Lan", "blocked")
            self.assertTrue(a.kind("ERROR")["content"].startswith("FRIEND_REQUIRED:"))
            befriend(h.server.store, "Nam", "Lan")
            room = make_group(h.server.store, "Nam", ["Lan"])
            c.send("ROOMS", "Other")
            self.assertEqual(json.loads(c.kind("ROOMS")["content"])["rooms"], [])
            for kind, content in [
                ("JOIN", room),
                ("HISTORY", "20"),
                ("CHAT", "blocked"),
            ]:
                c.send(
                    kind, "Other", "server" if kind == "JOIN" else "@" + room, content
                )
                self.assertTrue(
                    c.kind("ERROR")["content"].startswith("GROUP_FORBIDDEN:")
                )
            a.send("CHAT", "Nam", "@" + room, "members only")
            a.kind("CHAT")
            self.assertEqual(b.kind("CHAT")["content"], "members only")
            c.send("PING", "Other")
            c.kind("PONG")
            self.assertFalse(any(m["type"] == "CHAT" for m in c.events))
            c.send(
                "SOCIAL",
                "Other",
                content=json.dumps(
                    {
                        "action": "group_add",
                        "target": "@" + room,
                        "user_id": h.server.store.find_user("Other")["id"],
                    }
                ),
            )
            self.assertTrue(c.kind("ERROR")["content"].startswith("GROUP_FORBIDDEN:"))
        finally:
            h.stop()


if __name__ == "__main__":
    unittest.main(verbosity=2)
