"""Bounded invalidation channel. Contains NO message bodies or user identifiers."""

import threading


class EventHub:
    def __init__(self):
        self.lock = threading.Lock()
        self.revision = 0
        self.sockets = set()
        self.closed = threading.Event()

    def publish(self):
        with self.lock:
            self.revision += 1

    def version(self):
        with self.lock:
            return self.revision

    def attach(self, connection):
        with self.lock:
            if self.closed.is_set():
                return False
            self.sockets.add(connection)
            return True

    def detach(self, connection):
        with self.lock:
            self.sockets.discard(connection)

    def close(self):
        self.closed.set()
        with self.lock:
            sockets = list(self.sockets)
        for connection in sockets:
            try:
                connection.shutdown(2)
            except OSError:
                pass
