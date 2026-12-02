"""Regression tests for offline, devices, cursors, WebSocket and request budgets."""

import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import socket
import sqlite3
import struct
import tempfile
import threading
import time
import unittest
from urllib.parse import quote

import test_web
from test_support import Harness, PASSWORD, befriend, make_group
from chatbox.http.websocket import control_frames, FrameError
from chatbox.runtime.deadlines import (
    DeadlineLock,
    RequestBudget,
    RequestTimeout,
    use_budget,
    checkpoint,
)
from chatbox.persistence.store import ChatStore
from chatbox.scheduling.scheduler import RequestScheduler


class UpgradeWebTests(unittest.TestCase):
    setUp = test_web.WebTests.setUp
    tearDown = test_web.WebTests.tearDown
    call = test_web.WebTests.call
    account = test_web.WebTests.account
    state = test_web.WebTests.state
    action = test_web.WebTests.action
    friends = test_web.WebTests.friends

    def login(self, name):
        code, data, cookie = self.call(
            "POST", "/api/login", {"username": name, "password": PASSWORD}
        )
        self.assertEqual(code, 200, data)
        return cookie.split(";")[0]

    def test_offline_message_persisted_and_read_after_login(self):
        a, b = self.account("Nam"), self.account("Lan")
        self.friends(a, b)
        target = "#" + self.state(b)["user"]["tag"]
        self.call("POST", "/api/logout", {}, b)
        code, ack, _ = self.call(
            "POST", "/api/send", {"target": target, "content": "offline saved"}, a
        )
        self.assertEqual(code, 200, ack)
        self.assertEqual(ack["status"], "stored")
        b = self.login("Lan")
        rows = self.state(b, "#" + self.state(a)["user"]["tag"])["messages"]
        self.assertEqual(
            [(r["id"], r["content"]) for r in rows], [(ack["id"], "offline saved")]
        )

    def test_two_devices_same_user_logout_one_keeps_other_and_ack_distinct(self):
        a, b = self.account("Nam"), self.account("Lan")
        self.friends(a, b)
        a2 = self.login("Nam")
        target = "#" + self.state(b)["user"]["tag"]

        def send(cookie):
            return self.call(
                "POST", "/api/send", {"target": target, "content": "identical"}, cookie
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(send, [a, a2]))
        self.assertTrue(all(r[0] == 200 for r in replies), replies)
        self.assertEqual(len({r[1]["id"] for r in replies}), 2)
        self.assertEqual(len(self.state(a2, target)["messages"]), 2)
        self.call("POST", "/api/logout", {}, a)
        self.assertEqual(self.call("GET", "/api/state", cookie=a)[0], 401)
        self.assertEqual(self.call("GET", "/api/state", cookie=a2)[0], 200)
        self.assertTrue(self.state(b)["people"][0]["online"])
        self.assertEqual(send(a2)[0], 200)

    def test_history_cursor_pages_no_gaps_duplicates_and_permissions(self):
        a, b, c = self.account("Nam"), self.account("Lan"), self.account("Other")
        self.friends(a, b)
        au, bu = self.state(a)["user"], self.state(b)["user"]
        target = "#" + bu["tag"]
        ids = [
            self.app.backend.store.save_message(au["id"], str(i), receiver_id=bu["id"])
            for i in range(125)
        ]
        latest = self.state(a, target)["messages"]
        self.assertEqual([r["id"] for r in latest], ids[-50:])
        url = "/api/history?target=" + quote(target, safe="") + "&before_id="
        code, page, _ = self.call("GET", url + str(latest[0]["id"]), cookie=a)
        self.assertEqual(code, 200, page)
        oldest = self.call("GET", url + str(page["messages"][0]["id"]), cookie=a)[1]
        got = oldest["messages"] + page["messages"] + latest
        self.assertEqual([r["id"] for r in got], ids)
        self.assertFalse(oldest["has_more"])
        self.assertEqual(self.call("GET", url + str(ids[-1]), cookie=c)[0], 400)
        self.assertEqual(self.call("GET", url + "-1", cookie=a)[0], 400)
        self.assertEqual(self.call("GET", url + "abc", cookie=a)[0], 400)
        self.assertEqual(self.call("GET", url + "1&after_id=2", cookie=a)[0], 400)
        after = (
            "/api/history?target="
            + quote(target, safe="")
            + "&after_id="
            + str(ids[10])
        )
        self.assertEqual(
            [r["id"] for r in self.call("GET", after, cookie=a)[1]["messages"]],
            ids[11:61],
        )

    def test_group_history_denied_after_leaving_even_with_old_cursor(self):
        a, b = self.account("Nam"), self.account("Lan")
        self.friends(a, b)
        bid = self.state(b)["user"]["id"]
        key = self.action(a, "group_create", name="private", member_ids=[bid])[1]["key"]
        self.call("POST", "/api/send", {"target": key, "content": "secret"}, a)
        self.action(b, "group_leave", target=key)
        code, reply, _ = self.call(
            "GET",
            "/api/history?target=" + quote(key, safe="") + "&before_id=999",
            cookie=b,
        )
        self.assertEqual(code, 400, reply)
        self.assertEqual(reply["error"], "GROUP_FORBIDDEN")

    def ws(self, cookie, origin=None):
        conn = socket.create_connection(("127.0.0.1", self.http.server_port), timeout=3)
        host = "127.0.0.1:" + str(self.http.server_port)
        key = base64.b64encode(os.urandom(16)).decode()
        conn.sendall(
            (
                f'GET /ws HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: {key}\r\nOrigin: {origin or "http://"+host}\r\nCookie: {cookie}\r\n\r\n'
            ).encode()
        )
        reader = conn.makefile("rb")
        status = reader.readline().decode()
        while reader.readline() != b"\r\n":
            pass
        return conn, reader, status

    def ws_frame(self, reader):
        head = reader.read(2)
        self.assertEqual(len(head), 2)
        n = head[1] & 127
        if n == 126:
            n = struct.unpack("!H", reader.read(2))[0]
        if n == 127:
            n = struct.unpack("!Q", reader.read(8))[0]
        return head[0] & 15, reader.read(n)

    def test_websocket_authenticated_push_origin_and_logout(self):
        a = self.account("Nam")
        conn, reader, status = self.ws(a)
        try:
            self.assertIn("101", status)
            opcode, payload = self.ws_frame(reader)
            self.assertEqual(opcode, 1)
            old = json.loads(payload)["revision"]
            self.action(a, "edit_profile", display_name="New name", bio="")
            while True:
                opcode, payload = self.ws_frame(reader)
                if opcode == 1 and json.loads(payload)["revision"] > old:
                    break
            self.assertEqual(set(json.loads(payload)), {"type", "revision"})
            # Browser-masked ping, then the server must answer pong.
            mask = b"abcd"
            data = b"test"
            conn.sendall(
                bytes([0x89, 0x80 | len(data)])
                + mask
                + bytes(v ^ mask[i % 4] for i, v in enumerate(data))
            )
            while True:
                opcode, payload = self.ws_frame(reader)
                if opcode == 10:
                    break
            self.assertEqual(payload, data)
            self.call("POST", "/api/logout", {}, a)
            while self.ws_frame(reader)[0] != 8:
                pass
        finally:
            reader.close()
            conn.close()
        for cookie, origin, status_code in [
            ("", None, "401"),
            (self.login("Nam"), "http://evil.example", "403"),
        ]:
            conn, reader, status = self.ws(cookie, origin)
            try:
                self.assertIn(status_code, status)
            finally:
                reader.close()
                conn.close()

    def test_javascript_assets_allowlist_does_not_expose_source(self):
        for p in ["/js/state.js", "/js/realtime.js", "/js/conversations.js"]:
            self.assertEqual(self.call("GET", p)[0], 200)
        for p in ["/js/../../data/chat.db", "/chatbox/config.py", "/data/chat.db"]:
            self.assertEqual(self.call("GET", p)[0], 404)


class DeadlineTests(unittest.TestCase):
    def test_blocked_database_lock_times_out_and_same_worker_serves_next_client(self):
        h = Harness(max_clients=3, request_workers=1, request_timeout=0.7)
        try:
            for name in ["Nam", "Lan"]:
                h.server.store.register_user(name, PASSWORD)
            befriend(h.server.store, "Nam", "Lan")
            a, b = h.peer(), h.peer()
            a.login("Nam")
            b.login("Lan")
            # Main thread owns lock; worker cannot enter storage in its budget.
            with h.server.store.write_lock:
                a.send("CHAT", "Nam", "Lan", "must not commit")
                reply = a.kind("ERROR")
                self.assertTrue(reply["content"].startswith("REQUEST_TIMEOUT:"), reply)
                b.send("PING", "Lan")
                self.assertEqual(b.kind("PONG")["content"], "ok")
            self.assertEqual(
                h.server.store.get_private_history(
                    h.server.store.find_user("Nam")["id"], "Lan"
                ),
                [],
            )
            self.assertTrue(h.server.scheduler.wait_idle())
            self.assertEqual(h.server.scheduler.snapshot()["timed_out"], 1)
            a.send("CHAT", "Nam", "Lan", "works after timeout")
            a.kind("CHAT")
            b.kind("CHAT")
        finally:
            h.stop()

    def test_expired_transaction_rolls_back_and_long_query_is_interrupted(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = ChatStore(Path(tmp) / "test.db")
            budget = RequestBudget(1)
            with self.assertRaises(RequestTimeout), use_budget(budget):
                with closing(store.connect()) as conn, conn:
                    conn.execute("INSERT INTO app_meta VALUES('rollback-test','x')")
                    budget.cancelled.set()
            with closing(store.connect()) as conn:
                self.assertIsNone(
                    conn.execute(
                        "SELECT * FROM app_meta WHERE key='rollback-test'"
                    ).fetchone()
                )
            with use_budget(RequestBudget(0.05)), closing(store.connect()) as conn:
                with self.assertRaises(sqlite3.OperationalError):
                    conn.execute(
                        "WITH RECURSIVE x(n) AS (VALUES(1) UNION ALL SELECT n+1 FROM x WHERE n<100000000) SELECT sum(n) FROM x"
                    ).fetchone()

    def test_noncooperative_handler_stays_active_until_it_really_exits(self):
        entered, release = threading.Event(), threading.Event()

        def handler(client, payload):
            entered.set()
            release.wait(3)

        scheduler = RequestScheduler(handler, workers=1, request_timeout=0.05)
        scheduler.submit("same-client", 1)
        scheduler.submit("same-client", 2)
        scheduler.start()
        try:
            self.assertTrue(entered.wait(1))
            deadline = time.monotonic() + 1
            while scheduler.snapshot()["overdue"] == 0 and time.monotonic() < deadline:
                time.sleep(0.01)
            state = scheduler.snapshot()
            self.assertEqual(state["overdue_active"], 1)
            self.assertEqual(state["active"], 1)
            self.assertEqual(state["pending"], 1)
        finally:
            scheduler.close()
            release.set()
            scheduler.join()
        self.assertEqual(scheduler.snapshot()["active"], 0)

    def test_websocket_control_decoder_fragment_and_invalid_mask(self):
        data = bytearray(b"\x89\x81abcd" + bytes([ord("x") ^ ord("a")]))
        partial = data[:3]
        self.assertEqual(list(control_frames(partial)), [])
        partial.extend(data[3:])
        self.assertEqual(list(control_frames(partial)), [(9, b"x")])
        with self.assertRaises(FrameError):
            list(control_frames(bytearray(b"\x89\x01x")))
