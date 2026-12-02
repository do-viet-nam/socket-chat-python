"""Shared test helpers. All servers use isolated temporary SQLite databases."""

import json
from pathlib import Path
import socket
import tempfile
import threading
import time
from server import ChatServer, encode, packet, FIELDS

PASSWORD = "Test-only_2026!"


class Peer:
    def __init__(self, port):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout=10)
        self.buffer = bytearray()
        self.events = []

    def send(self, kind, name, receiver="server", content=""):
        self.sock.sendall(encode(packet(kind, name, receiver, content)))

    def until(self, predicate, timeout=10):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if b"\n" in self.buffer:
                line, rest = self.buffer.split(b"\n", 1)
                self.buffer = bytearray(rest)
                assert len(line) + 1 <= 4096
                msg = json.loads(line)
                assert set(msg) == FIELDS and all(
                    isinstance(v, str) for v in msg.values()
                )
                self.events.append(msg)
                if predicate(msg):
                    return msg
            else:
                self.sock.settimeout(max(0.01, deadline - time.monotonic()))
                data = self.sock.recv(4096)
                if not data:
                    raise EOFError("Server closed test connection")
                self.buffer.extend(data)
        raise AssertionError("Response timeout")

    def kind(self, kind):
        return self.until(lambda m: m["type"] == kind)

    def login(self, name, password=PASSWORD):
        self.send("LOGIN", name, content=password)
        msg = self.until(lambda m: m["type"] in ("LOGIN_OK", "ERROR"))
        assert msg["type"] == "LOGIN_OK", msg
        return msg["receiver"]

    def history(self, name, target="*", limit=20):
        self.send("HISTORY", name, target, str(limit))
        begin = self.until(lambda m: m["type"] in ("HISTORY_BEGIN", "ERROR"))
        assert begin["type"] == "HISTORY_BEGIN", begin
        rows = []
        while True:
            m = self.until(
                lambda m: m["type"] in ("HISTORY_ITEM", "HISTORY_END", "ERROR")
            )
            assert m["type"] != "ERROR", m
            if m["type"] == "HISTORY_END":
                assert (
                    len(rows)
                    == json.loads(begin["content"])["count"]
                    == json.loads(m["content"])["count"]
                )
                return rows
            rows.append(json.loads(m["content"]))

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()


class Harness:
    def __init__(self, max_clients=3, db_path=None, **scheduler_config):
        self.temp = tempfile.TemporaryDirectory() if db_path is None else None
        self.db_path = Path(self.temp.name) / "test.db" if self.temp else Path(db_path)
        self.server = ChatServer(
            "127.0.0.1", 0, max_clients, self.db_path, **scheduler_config
        )
        self.thread = threading.Thread(target=self.server.serve_forever)
        self.peers = []
        self.thread.start()
        if not self.server.ready.wait(5):
            raise RuntimeError("Server failed to start")

    def peer(self):
        p = Peer(self.server.port)
        self.peers.append(p)
        return p

    def stop(self):
        self.server.stopped.set()
        self.thread.join(10)
        for p in self.peers:
            p.close()
        assert not self.thread.is_alive(), "Server shutdown timeout"
        assert (
            not self.server.clients
            and not self.server.names
            and not self.server.workers
        )
        assert not any(t.is_alive() for t in self.server.scheduler.threads)
        if self.temp:
            self.temp.cleanup()


def befriend(store, a, b):
    a = store.find_user(a)["id"] if isinstance(a, str) else a
    b = store.find_user(b)["id"] if isinstance(b, str) else b
    store.social(a, "friend_request", {"user_id": b})
    store.social(b, "friend_accept", {"user_id": a})


def make_group(store, owner, others, name="team3"):
    owner = store.find_user(owner)["id"] if isinstance(owner, str) else owner
    ids = [store.find_user(x)["id"] if isinstance(x, str) else x for x in others]
    return store.social(owner, "group_create", {"name": name, "member_ids": ids})[
        "key"
    ][1:]
