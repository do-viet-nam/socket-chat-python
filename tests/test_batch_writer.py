"""Batch writer tests against isolated SQLite databases."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import tempfile
import unittest

from chatbox.persistence.batch_writer import BatchWriter, insert_message
from chatbox.persistence.common import DataError
from chatbox.persistence.store import ChatStore
from chatbox.runtime.deadlines import RequestBudget, RequestTimeout, use_budget
from test_support import PASSWORD, befriend, make_group


class BatchWriterTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = ChatStore(Path(self.temp.name) / "test.db")
        for name in ("Nam", "Lan", "Other"):
            self.store.register_user(name, PASSWORD)
        self.a = self.store.find_user("Nam")["id"]
        self.b = self.store.find_user("Lan")["id"]
        self.c = self.store.find_user("Other")["id"]
        befriend(self.store, self.a, self.b)
        self.room = make_group(self.store, self.a, [self.b])
        self.writer = BatchWriter(self.store, size=32, wait=0.02)
        self.writer.start()
        self.addCleanup(self.writer.close)

    def count(self):
        with closing(self.store.connect()) as conn:
            return conn.execute("SELECT count(*) FROM messages").fetchone()[0]

    def test_concurrent_ids_and_permission_failure(self):
        def send(i):
            def operation(conn):
                return insert_message(self.store,
                    conn, self.c if i == 5 else self.a, str(i), room=self.room
                )
            try:
                return self.writer.submit(operation)
            except DataError as error:
                return error.code

        with ThreadPoolExecutor(max_workers=20) as pool:
            results = list(pool.map(send, range(100)))
        self.assertEqual(results[5], "GROUP_FORBIDDEN")
        ids = [r for r in results if isinstance(r, int)]
        self.assertEqual(len(ids), 99)
        self.assertEqual(len(set(ids)), 99)
        self.assertEqual(self.count(), 99)

    def test_timeout_while_waiting_for_lock(self):
        def send():
            with use_budget(RequestBudget(0.1)):
                return self.writer.submit(lambda conn: insert_message(self.store,
                    conn, self.a, "expired", receiver_id=self.b
                ))
        with ThreadPoolExecutor(max_workers=1) as pool:
            with self.store.write_lock:
                result = pool.submit(send)
                with self.assertRaises(RequestTimeout):
                    result.result(timeout=2)
        self.writer.submit(lambda conn: insert_message(self.store,
            conn, self.a, "valid", receiver_id=self.b
        ))
        self.assertEqual(self.count(), 1)

    def test_callbacks_observe_committed_rows(self):
        observed = []
        def publish(message_id):
            with closing(self.store.connect()) as conn:
                observed.append(conn.execute(
                    "SELECT id FROM messages WHERE id=?", (message_id,)
                ).fetchone()[0])
        message_id = self.writer.submit(lambda conn: insert_message(self.store,
            conn, self.a, "committed", receiver_id=self.b
        ), publish)
        self.assertEqual(observed, [message_id])

    def test_close_drains_accepted_work(self):
        # Explicit start/close belongs to the demo, not to ChatServer.
        self.writer.submit(lambda conn: insert_message(
            self.store, conn, self.a, "saved", receiver_id=self.b
        ))
        self.writer.close()
        self.assertFalse(self.writer.thread.is_alive())
        self.assertEqual(self.count(), 1)
        with self.assertRaises(DataError):
            self.writer.submit(lambda conn: None)
