"""Connection state and bounded outgoing queue; no business rules."""

import socket
import queue
import threading
from chatbox.config import QUEUE_SIZE
from .writer import write_client


class Session:
    def __init__(self, conn, addr):
        self.conn = conn
        self.sender = f"{addr[0]}:{addr[1]}"
        self.username = None
        self.user_id = None
        self.next_login = 0.0
        self.room = None
        self.outbox = queue.Queue(maxsize=QUEUE_SIZE)
        self.stopped = threading.Event()

    def stop(self):
        self.stopped.set()
        # shutdown danh thuc recv/send; reader so huu viec close cuoi cung.
        try:
            self.conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def enqueue(self, data):
        if self.stopped.is_set():
            return False
        try:
            self.outbox.put_nowait(data)
            return True
        except queue.Full:
            print(f"[SLOW] {self.sender}: hang doi day", flush=True)
            self.stop()
            return False

    def write_loop(self):
        """Compatibility entry; the actual send loop is in writer.py."""
        write_client(self)
