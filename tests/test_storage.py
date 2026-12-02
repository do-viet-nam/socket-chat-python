from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import tempfile
import unittest
from storage import ChatStore, DataError, ITERATIONS
from test_support import PASSWORD, befriend, make_group


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "db.sqlite"
        self.store = ChatStore(self.db)

    def tearDown(self):
        self.temp.cleanup()

    def test_hash_salt_login_duplicate_and_restart(self):
        self.store.register_user("Nam", PASSWORD)
        self.store.register_user("Lan", PASSWORD)
        with closing(self.store.connect()) as conn:
            rows = conn.execute("SELECT * FROM users ORDER BY id").fetchall()
        self.assertNotEqual(rows[0]["salt"], rows[1]["salt"])
        self.assertNotEqual(rows[0]["password_hash"], rows[1]["password_hash"])
        self.assertTrue(
            all(
                r["iterations"] == ITERATIONS and len(r["password_hash"]) == 32
                for r in rows
            )
        )
        self.assertEqual(
            ChatStore(self.db).authenticate_user("nam", PASSWORD)["username"], "Nam"
        )
        for name, pw in [("Nam", "wrong123"), ("Unknown", PASSWORD)]:
            with self.assertRaises(DataError) as e:
                self.store.authenticate_user(name, pw)
            self.assertEqual(e.exception.code, "AUTH_FAILED")
        with self.assertRaises(DataError):
            self.store.register_user("NAM", PASSWORD)
        self.assertNotIn(PASSWORD.encode(), self.db.read_bytes())

    def test_concurrent_registration_and_parameter_binding(self):
        def register(name):
            try:
                return self.store.register_user(name, PASSWORD)
            except DataError as e:
                return e.code

        with ThreadPoolExecutor(max_workers=2) as pool:
            result = list(pool.map(register, ["Nam", "nam"]))
        self.assertEqual(sum(isinstance(x, dict) for x in result), 1)
        a = self.store.find_user("Nam")
        self.store.register_user("Lan", PASSWORD)
        befriend(self.store, "Nam", "Lan")
        room = make_group(self.store, "Nam", ["Lan"])
        content = "Tiếng Việt 😀 '); DROP TABLE users; --"
        with ThreadPoolExecutor(max_workers=4) as pool:
            ids = list(
                pool.map(
                    lambda i: self.store.save_message(
                        a["id"], content + str(i), room=room
                    ),
                    range(30),
                )
            )
        self.assertEqual(len(set(ids)), 30)
        rows = self.store.get_room_history(room, 50, actor_id=a["id"])
        self.assertEqual(len(rows), 30)
        self.assertEqual([r["id"] for r in rows], sorted(ids))
        self.assertTrue(all(r["content"].startswith(content) for r in rows))
        self.assertIsNotNone(self.store.find_user("Nam"))
        with self.assertRaises(DataError):
            self.store.get_room_history("team3", True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
