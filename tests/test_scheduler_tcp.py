"""A+C: scheduler behavior through real TCP and storage."""

import threading
import time
import unittest
from unittest.mock import patch
from scheduler import RequestScheduler
from server import encode, packet
from test_support import Harness, PASSWORD, befriend


class ScheduledTCPTests(unittest.TestCase):
    def test_pipelined_login_chat_history_in_all_modes(self):
        for mode in RequestScheduler.MODES:
            with self.subTest(mode=mode):
                h = Harness(scheduler_mode=mode, request_workers=4)
                try:
                    for name in ("Nam", "Lan"):
                        h.server.store.register_user(name, PASSWORD)
                    befriend(h.server.store, "Nam", "Lan")
                    a, b = h.peer(), h.peer()
                    b.login("Lan")
                    # All arrive in one TCP write; a high-priority PING must not
                    # jump in front of LOGIN/CHAT/HISTORY from the same client.
                    frames = [packet("LOGIN", "Nam", "server", PASSWORD)]
                    frames += [packet("CHAT", "Nam", "Lan", str(i)) for i in range(8)]
                    frames += [
                        packet("HISTORY", "Nam", "Lan", "20"),
                        packet("PING", "Nam", "server", ""),
                    ]
                    a.sock.sendall(b"".join(map(encode, frames)))
                    a.kind("PONG")
                    types = [m["type"] for m in a.events if m["type"] != "USERS"]
                    self.assertEqual(
                        types,
                        ["LOGIN_OK"]
                        + ["CHAT"] * 8
                        + ["HISTORY_BEGIN"]
                        + ["HISTORY_ITEM"] * 8
                        + ["HISTORY_END", "PONG"],
                    )
                    rows = h.server.store.get_private_history(
                        h.server.store.find_user("Nam")["id"], "Lan"
                    )
                    self.assertEqual(
                        [r["content"] for r in rows], list(map(str, range(8)))
                    )
                finally:
                    h.stop()

    def test_tiny_queue_backpressure_keeps_all_ping_replies(self):
        h = Harness(request_workers=1, request_capacity=1, per_client_queue=1)
        try:
            p = h.peer()
            p.sock.sendall(
                b"".join(
                    encode(packet("PING", f"p{i}", "server", "")) for i in range(60)
                )
            )
            replies = [p.kind("PONG")["receiver"] for _ in range(60)]
            self.assertEqual(replies, [f"p{i}" for i in range(60)])
            self.assertLessEqual(h.server.scheduler.snapshot()["peak_pending"], 1)
        finally:
            h.stop()

    def test_disconnect_during_login_does_not_leave_ghost_account(self):
        h = Harness(request_workers=2)
        entered, release = threading.Event(), threading.Event()
        try:
            h.server.store.register_user("Nam", PASSWORD)
            original = h.server.store.authenticate_user

            def delayed(*args):
                account = original(*args)
                entered.set()
                release.wait(5)
                return account

            with patch.object(h.server.store, "authenticate_user", side_effect=delayed):
                p = h.peer()
                p.send("LOGIN", "Nam", content=PASSWORD)
                self.assertTrue(entered.wait(3))
                with h.server.lock:
                    session = next(iter(h.server.clients.values()))
                p.close()
                self.assertTrue(session.stopped.wait(3))
                release.set()
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    with h.server.lock:
                        gone = session.conn not in h.server.clients
                    if gone:
                        break
                    threading.Event().wait(0.01)
                self.assertTrue(gone)
                self.assertEqual(h.server.names, {})
                q = h.peer()
                self.assertEqual(q.login("Nam"), "Nam")
        finally:
            release.set()
            h.stop()
