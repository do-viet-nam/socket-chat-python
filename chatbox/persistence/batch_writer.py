"""Opt-in SQLite batching prototype; not wired to the TCP server."""

from collections import deque
from concurrent.futures import Future, TimeoutError as FutureTimeout
from contextlib import closing
from dataclasses import dataclass
import sqlite3
import threading
import time

from chatbox.persistence.common import DataError, utc_now
from chatbox.runtime.deadlines import current_budget, checkpoint, RequestTimeout


@dataclass
class Job:
    operation: object
    on_commit: object
    budget: object
    future: Future

    @property
    def expired(self):
        return self.budget is not None and self.budget.expired


class RetryExpiredBatch(Exception):
    pass


class BatchWriter:
    def __init__(self, store, *, size=32, wait=0.010, capacity=256):
        if size < 1 or wait < 0 or capacity < 1:
            raise ValueError("Invalid batch configuration")
        self.store = store
        self.size, self.wait, self.capacity = size, wait, capacity
        self.pending = deque()
        self.condition = threading.Condition()
        self.closed = False
        self.thread = threading.Thread(target=self._run, name="sqlite-batch-writer")
        self.started = False

    def start(self):
        with self.condition:
            if self.closed or self.started:
                raise RuntimeError("Batch writer cannot start twice")
            self.thread.start()
            self.started = True

    def submit(self, operation, on_commit=None):
        """Wait for a committed result; never wait while holding store.write_lock."""
        checkpoint()
        job = Job(operation, on_commit, current_budget(), Future())
        with self.condition:
            if self.closed or not self.started:
                raise DataError("STORAGE_ERROR", "Batch writer is not running")
            if len(self.pending) >= self.capacity:
                raise DataError("SERVER_BUSY", "SQLite message queue is full")
            self.pending.append(job)
            self.condition.notify()
        while True:
            if job.future.done():
                return job.future.result()
            if job.expired and job.future.cancel():
                raise RequestTimeout("Message expired before database execution")
            try:
                return job.future.result(timeout=0.05)
            except FutureTimeout:
                if job.future.done():
                    return job.future.result()
                # A running job must finish/rollback before its caller leaves.

    def close(self):
        """Reject new submissions, drain accepted jobs and join the writer."""
        with self.condition:
            self.closed = True
            self.condition.notify_all()
        if self.started:
            self.thread.join()

    def _take(self):
        with self.condition:
            while not self.pending and not self.closed:
                self.condition.wait()
            if not self.pending:
                return []
            deadline = time.monotonic() + self.wait
            while len(self.pending) < self.size and not self.closed:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                self.condition.wait(left)
            return [self.pending.popleft()
                    for _ in range(min(self.size, len(self.pending)))]

    def _run(self):
        while True:
            jobs = self._take()
            if not jobs:
                return
            active = []
            try:
                # Jobs stay cancellable while another operation owns the lock.
                with self.store.write_lock:
                    for job in jobs:
                        if job.future.set_running_or_notify_cancel():
                            active.append(job)
                    self._write(active)
            except Exception as exc:
                for job in active:
                    if not job.future.done():
                        job.future.set_exception(exc)
                # Also resolve jobs if acquiring the lock itself failed.
                for job in jobs:
                    if not job.future.done() and job not in active:
                        if job.future.set_running_or_notify_cancel():
                            job.future.set_exception(exc)

    def _write(self, active):
        # Called under the store lock. Operations must have only SQL side effects.
        while active:
            live = []
            for job in active:
                if job.expired:
                    job.future.set_exception(RequestTimeout("Message deadline expired"))
                else:
                    live.append(job)
            active = live
            if not active:
                return
            results = []
            try:
                with closing(self.store.connect()) as conn, conn:
                    conn.execute("BEGIN IMMEDIATE")
                    for job in active:
                        conn.execute("SAVEPOINT message_job")
                        try:
                            if job.expired:
                                raise RequestTimeout("Message deadline expired")
                            result = job.operation(conn)
                            if job.expired:
                                raise RequestTimeout("Message deadline expired")
                        except (DataError, ValueError, sqlite3.IntegrityError, RequestTimeout) as exc:
                            conn.execute("ROLLBACK TO message_job")
                            conn.execute("RELEASE message_job")
                            results.append((job, None, exc))
                        else:
                            conn.execute("RELEASE message_job")
                            results.append((job, result, None))
                    # A successful operation may expire while later jobs execute.
                    # Roll back and replay only the still-live SQL operations.
                    if any(job.expired for job, _, error in results if error is None):
                        raise RetryExpiredBatch()
            except RetryExpiredBatch:
                continue
            # COMMIT has succeeded. Publish in insert order, under the same lock
            # as membership mutations. Do not run network socket writes here.
            for job, result, error in results:
                if error is not None:
                    job.future.set_exception(error)
                    continue
                try:
                    if job.on_commit is not None:
                        job.on_commit(result)
                except Exception as exc:
                    # Storage already committed; do not replay or claim rollback.
                    job.future.set_exception(
                        DataError("DELIVERY_ERROR", "Message stored; check history before retry")
                    )
                else:
                    job.future.set_result(result)
            return


def insert_message(store, conn, sender_id, content, *, receiver_id=None, room=None):
    """Demo-only adapter matching the current baseline validation; caller commits."""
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
        store.require_friend(conn, sender_id, receiver_id)
    else:
        store.require_member(conn, sender_id, room)
    cur = conn.execute(
        "INSERT INTO messages(kind,sender_id,receiver_id,room,content,created_at,group_id) VALUES(?,?,?,?,?,?,?)",
        (
            "room" if room is not None else "private",
            sender_id,
            receiver_id,
            room,
            content,
            utc_now(),
            store.group_id(room) if room else None,
        ),
    )
    return cur.lastrowid

