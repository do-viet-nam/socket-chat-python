import json
from pathlib import Path
import socket
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from server import packet, encode, Session, QUEUE_SIZE
from test_support import Harness, PASSWORD, befriend, make_group


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.h = Harness()
        self.addCleanup(self.h.stop)
        for n in ["Nam", "Lan", "Other"]:
            self.h.server.store.register_user(n, PASSWORD)
        befriend(self.h.server.store, "Nam", "Lan")

    def test_ping_framing_validation_and_auth_boundary(self):
        p = self.h.peer()
        wire = encode(packet("PING", "client_B", "server", "hello"))
        p.sock.sendall(wire[:10])
        time.sleep(2.1)
        p.sock.sendall(wire[10:] + wire)
        for _ in range(2):
            self.assertEqual(p.kind("PONG"), packet("PONG", "server", "client_B", "ok"))
        for kind, receiver, content in [
            ("HELLO", "server", ""),
            ("CHAT", "Lan", "x"),
            ("HISTORY", "Lan", "20"),
        ]:
            p.send(kind, "Nam", receiver, content)
            self.assertTrue(p.kind("ERROR")["content"].startswith("LOGIN_REQUIRED:"))
        for wire in [
            b"{bad}\n",
            b"\xff\n",
            encode({"type": "PING"}),
            encode(packet("PING", 2, "server", "")),
            json.dumps(packet("PING", "\ud800", "server", "")).encode() + b"\n",
        ]:
            p.sock.sendall(wire)
            p.kind("ERROR")
        p.send("LOGIN", "Nam", content="wrong123")
        self.assertTrue(p.kind("ERROR")["content"].startswith("AUTH_FAILED:"))
        p.send("LOGIN", "Nam", content=PASSWORD)
        self.assertTrue(p.kind("ERROR")["content"].startswith("AUTH_RATE_LIMIT:"))

    def test_register_login_race_and_sender_spoof(self):
        a, b = self.h.peer(), self.h.peer()
        a.send("REGISTER", "NewUser", content=PASSWORD)
        self.assertEqual(a.kind("REGISTER_OK")["receiver"], "NewUser")
        a.send("CHAT", "NewUser", "Lan", "x")
        self.assertTrue(a.kind("ERROR")["content"].startswith("LOGIN_REQUIRED:"))
        jobs = [
            threading.Thread(target=p.send, args=("LOGIN", n, "server", PASSWORD))
            for p, n in [(a, "Nam"), (b, "nam")]
        ]
        for j in jobs:
            j.start()
        for j in jobs:
            j.join()
        results = [
            p.until(lambda m: m["type"] in ("LOGIN_OK", "ERROR")) for p in (a, b)
        ]
        self.assertEqual(sum(r["type"] == "LOGIN_OK" for r in results), 2)
        self.assertEqual(len(self.h.server.names["nam"]), 2)
        p = (a, b)[next(i for i, r in enumerate(results) if r["type"] == "LOGIN_OK")]
        p.send("CHAT", "Lan", "Other", "forged")
        self.assertTrue(p.kind("ERROR")["content"].startswith("SENDER_MISMATCH:"))

    def test_private_history_access_and_storage_failure(self):
        a, b, c = self.h.peer(), self.h.peer(), self.h.peer()
        for p, n in [(a, "Nam"), (b, "Lan"), (c, "Other")]:
            p.login(n)
        content = "Xin chào 😀 '; DROP TABLE messages; --"
        a.send("CHAT", "Nam", "Lan", content)
        self.assertEqual(b.kind("CHAT")["content"], content)
        a.kind("CHAT")
        self.assertEqual(a.history("Nam", "Lan")[0]["content"], content)
        self.assertEqual(b.history("Lan", "Nam")[0]["content"], content)
        c.send("HISTORY", "Other", "Lan", "20")
        self.assertTrue(c.kind("ERROR")["content"].startswith("FRIEND_REQUIRED:"))
        c.send("HISTORY", "Nam", "Lan", "20")
        self.assertTrue(c.kind("ERROR")["content"].startswith("SENDER_MISMATCH:"))
        c.send("PING", "Other")
        c.kind("PONG")
        self.assertFalse(any(m["type"] == "CHAT" for m in c.events))
        with patch.object(
            self.h.server.store,
            "save_message",
            side_effect=sqlite3.OperationalError("test"),
        ):
            a.send("CHAT", "Nam", "Lan", "must not broadcast")
            self.assertTrue(a.kind("ERROR")["content"].startswith("STORAGE_ERROR:"))
        b.send("PING", "Lan")
        b.kind("PONG")
        self.assertFalse(
            any(
                m["type"] == "CHAT" and m["content"] == "must not broadcast"
                for m in b.events
            )
        )
        self.assertEqual(len(a.history("Nam", "Lan")), 1)

    def test_room_history_limits_and_frame_sizes(self):
        a, b = self.h.peer(), self.h.peer()
        a.login("Nam")
        b.login("Lan")
        room = make_group(self.h.server.store, "Nam", ["Lan"])
        a.send("JOIN", "Nam", content=room)
        a.kind("JOINED")
        uid = self.h.server.store.find_user("Nam")["id"]
        for i in range(55):
            self.h.server.store.save_message(uid, "\x01" * 495 + str(i), room=room)
        rows = a.history("Nam", "*", 50)
        self.assertEqual(len(rows), 50)
        self.assertEqual(rows[0]["content"], "\x01" * 495 + "5")
        self.assertEqual([r["id"] for r in rows], sorted(r["id"] for r in rows))
        self.assertEqual(len(b.history("Lan", "@" + room)), 20)
        for limit in ["0", "51", "true"]:
            a.send("HISTORY", "Nam", "*", limit)
            self.assertTrue(a.kind("ERROR")["content"].startswith("INVALID_LIMIT:"))
        a.send("CHAT", "Nam", "*", "hello room")
        a.kind("CHAT")
        self.assertEqual(b.kind("CHAT")["receiver"], "@" + room)

    def test_capacity_disconnect_and_queue(self):
        a, b, c = self.h.peer(), self.h.peer(), self.h.peer()
        a.login("Nam")
        d = self.h.peer()
        self.assertTrue(d.kind("ERROR")["content"].startswith("SERVER_FULL:"))
        a.close()
        self.h.peers.remove(a)
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            with self.h.server.lock:
                if "nam" not in self.h.server.names:
                    break
            time.sleep(0.01)
        self.assertEqual(self.h.peer().login("Nam"), "Nam")
        b.sock.sendall(b"x" * 4096)
        self.assertEqual(b.sock.recv(1), b"")
        x, y = socket.socketpair()
        try:
            session = Session(x, ("test", 1))
            for _ in range(QUEUE_SIZE + 1):
                session.enqueue(b"x")
            self.assertTrue(session.stopped.is_set())
        finally:
            x.close()
            y.close()


class PersistenceTests(unittest.TestCase):
    def test_full_server_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "persist.db"
            h = Harness(db_path=db)
            try:
                h.server.store.register_user("Nam", PASSWORD)
                h.server.store.register_user("Lan", PASSWORD)
                befriend(h.server.store, "Nam", "Lan")
                a, b = h.peer(), h.peer()
                a.login("Nam")
                b.login("Lan")
                a.send("CHAT", "Nam", "Lan", "retained after restart")
                a.kind("CHAT")
                b.kind("CHAT")
            finally:
                h.stop()
            h = Harness(db_path=db)
            try:
                a = h.peer()
                a.login("Nam")
                self.assertEqual(
                    a.history("Nam", "Lan")[0]["content"], "retained after restart"
                )
            finally:
                h.stop()


if __name__ == "__main__":
    unittest.main(verbosity=2)
