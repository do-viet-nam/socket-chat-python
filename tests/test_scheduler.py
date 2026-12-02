"""A-only scheduler tests; no B/C imports or database required."""

import threading
import unittest
from scheduler import RequestScheduler


class SchedulerTests(unittest.TestCase):
    def make(self, handler, **kwargs):
        scheduler = RequestScheduler(handler, **kwargs)
        self.addCleanup(scheduler.join)
        self.addCleanup(scheduler.close)
        return scheduler

    def run_order(self, mode):
        order = []
        scheduler = self.make(lambda c, p: order.append(p), mode=mode, workers=1)
        for client, item in [("a", "a1"), ("a", "a2"), ("b", "b1"), ("b", "b2")]:
            scheduler.submit(client, item)
        scheduler.start()
        self.assertTrue(scheduler.wait_idle())
        return order

    def test_fcfs_and_round_robin_have_different_dispatch_order(self):
        self.assertEqual(self.run_order("fcfs"), ["a1", "a2", "b1", "b2"])
        self.assertEqual(self.run_order("rr"), ["a1", "b1", "a2", "b2"])

    def test_aging_promotes_old_request_and_fifo_breaks_ties(self):
        now = [0.0]
        order = []
        s = self.make(
            lambda c, p: order.append(p),
            mode="priority",
            workers=1,
            aging_seconds=1,
            clock=lambda: now[0],
        )
        s.submit("old", "old-low", priority=3)
        now[0] = 5
        s.submit("new1", "new-high1", priority=0)
        s.submit("new2", "new-high2", priority=0)
        s.start()
        self.assertTrue(s.wait_idle())
        self.assertEqual(order, ["old-low", "new-high1", "new-high2"])

    def test_priority_cannot_overtake_same_client_head(self):
        order = []
        s = self.make(lambda c, p: order.append(p), mode="priority", workers=1)
        s.submit("a", "login", priority=3)
        s.submit("a", "ping", priority=0)
        s.submit("b", "other-ping", priority=0)
        s.start()
        self.assertTrue(s.wait_idle())
        self.assertEqual(order, ["other-ping", "login", "ping"])

    def test_global_and_per_client_capacity(self):
        s = self.make(lambda c, p: None, capacity=3, per_client=2)
        self.assertTrue(s.submit("a", 1))
        self.assertTrue(s.submit("a", 2))
        self.assertFalse(s.submit("a", 3, timeout=0))
        self.assertTrue(s.submit("b", 1))
        self.assertFalse(s.submit("c", 1, timeout=0))
        self.assertEqual(s.snapshot()["peak_pending"], 3)
        s.cancel_client("a")
        self.assertTrue(s.submit("c", 1, timeout=0))
        self.assertEqual(s.snapshot()["cancelled"], 2)

    def test_close_wakes_blocked_producer(self):
        s = self.make(lambda c, p: None, capacity=1, per_client=1)
        s.submit("a", 1)
        result = []
        producer = threading.Thread(target=lambda: result.append(s.submit("b", 2)))
        producer.start()
        s.close()
        producer.join(2)
        self.assertFalse(producer.is_alive())
        self.assertEqual(result, [False])
        self.assertEqual(s.snapshot()["pending"], 0)

    def test_worker_limit_parallel_clients_and_order(self):
        gate = threading.Event()
        both_started = threading.Event()
        lock = threading.Lock()
        active = set()
        order = {"a": [], "b": []}
        overlap = []

        def handle(client, item):
            with lock:
                if client in active:
                    overlap.append(client)
                active.add(client)
                if len(active) == 2:
                    both_started.set()
            if not gate.wait(5):
                raise RuntimeError("test gate timeout")
            with lock:
                order[client].append(item)
                active.remove(client)

        s = self.make(handle, workers=2)
        for i in range(10):
            for client in ("a", "b"):
                s.submit(client, i)
        s.start()
        try:
            self.assertTrue(both_started.wait(3))
            self.assertEqual(s.snapshot()["active"], 2)
        finally:
            gate.set()
        self.assertTrue(s.wait_idle())
        self.assertEqual(overlap, [])
        self.assertEqual(order, {"a": list(range(10)), "b": list(range(10))})
        self.assertEqual(s.snapshot()["peak_active"], 2)

    def test_cancel_discards_pending_but_waits_for_running_job(self):
        entered, release, cancelled = (
            threading.Event(),
            threading.Event(),
            threading.Event(),
        )
        seen = []

        def handle(c, p):
            entered.set()
            release.wait(5)
            seen.append(p)

        s = self.make(handle, workers=1)
        s.submit("a", 1)
        s.submit("a", 2)
        s.start()
        self.assertTrue(entered.wait(3))
        thread = threading.Thread(
            target=lambda: (s.cancel_client("a"), cancelled.set())
        )
        thread.start()
        try:
            self.assertFalse(cancelled.wait(0.05))
        finally:
            release.set()
            thread.join(3)
        self.assertTrue(cancelled.is_set())
        self.assertEqual(seen, [1])
        self.assertEqual(s.snapshot()["cancelled"], 1)

    def test_exception_does_not_kill_worker_or_stall_client(self):
        seen = []

        def handle(c, p):
            if p == 1:
                raise ValueError("intentional test error")
            seen.append(p)

        s = self.make(handle, workers=1)
        s.submit("a", 1)
        s.submit("a", 2)
        s.start()
        self.assertTrue(s.wait_idle())
        self.assertEqual(seen, [2])
        self.assertEqual(s.snapshot()["failed"], 1)

    def test_invalid_configuration(self):
        for kwargs in (
            {"workers": 0},
            {"capacity": 0},
            {"mode": "bad"},
            {"aging_seconds": float("nan")},
            {"per_client": 257},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                RequestScheduler(lambda c, p: None, **kwargs)


if __name__ == "__main__":
    unittest.main(verbosity=2)
