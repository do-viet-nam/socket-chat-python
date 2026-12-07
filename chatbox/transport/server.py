"""TCP listener and session lifecycle. Business rules are delegated to services."""

import json
import socket
import threading
from chatbox.config import DEFAULT_DB, IO_TIMEOUT, REQUEST_TIMEOUT
from chatbox.runtime.deadlines import DeadlineLock, RequestTimeout, checkpoint
from chatbox.protocol import encode, packet, error
from chatbox.persistence.store import ChatStore
from chatbox.persistence.batch_writer import BatchWriter
from chatbox.scheduling.scheduler import RequestScheduler
from chatbox.services.dispatcher import dispatch_request
from .session import Session
from .reader import read_client


class ChatServer:
    def __init__(
        self,
        host,
        port,
        max_clients,
        db_path=DEFAULT_DB,
        *,
        scheduler_mode="rr",
        request_workers=4,
        request_capacity=256,
        per_client_queue=32,
        aging_seconds=1.0,
        request_timeout=REQUEST_TIMEOUT,
    ):
        if not 1 <= max_clients <= 100:
            raise ValueError("max_clients phai trong 1..100")
        self.scheduler = RequestScheduler(
            self.execute_request,
            mode=scheduler_mode,
            workers=request_workers,
            capacity=request_capacity,
            per_client=per_client_queue,
            aging_seconds=aging_seconds,
            request_timeout=request_timeout,
        )
        self.store = ChatStore(db_path)
        self.batch_writer = BatchWriter(self.store)
        self.auth_slots = threading.BoundedSemaphore(4)
        self.ready = threading.Event()
        self.startup_complete = threading.Event()
        self.startup_error = None
        self.host, self.port = host, port
        self.slots = threading.BoundedSemaphore(max_clients)
        self.clients = {}
        self.names = {}  # lower-case username -> set[Session]; protected by self.lock
        self.rooms = {}
        self.revision = 0
        self.reader_threads = set()
        self.lock = DeadlineLock()
        self.change_listener = lambda: None
        self.stopped = threading.Event()

    def execute_request(self, session, message):
        if session.stopped.is_set() or self.stopped.is_set():
            return
        try:
            checkpoint()
            self.dispatch(session, message)
        except RequestTimeout:
            session.enqueue(
                encode(
                    error(
                        "REQUEST_TIMEOUT",
                        "Yeu cau qua han; hay kiem tra trang thai truoc khi thu lai",
                        session.username or "",
                    )
                )
            )
            raise
        except Exception:
            session.enqueue(
                encode(
                    error(
                        "INTERNAL_ERROR",
                        "Khong xu ly duoc yeu cau",
                        session.username or "",
                    )
                )
            )
            raise  # Scheduler records the failure and keeps its worker alive.

    @staticmethod
    def request_priority(message):
        # Server-assigned, never trust a client-supplied numeric priority.
        return {"PONG": 0, "ERROR": 1, "LIST": 1, "ROOMS": 1, "HISTORY": 3}.get(
            message["type"], 2
        )

    def remove_from_room_locked(self, session):
        room = session.room
        if room in self.rooms:
            self.rooms[room].discard(session)
            if room != "lobby" and not self.rooms[room]:
                del self.rooms[room]

    def presence_locked(self):
        # Caller holds self.lock. Online users are unique, connections are not.
        sessions = [p for group in self.names.values() for p in group]
        users = sorted({p.username for p in sessions})
        content = json.dumps({"revision": self.revision, "users": users})
        return content, sessions

    @staticmethod
    def publish_presence(snapshot):
        content, recipients = snapshot
        for recipient in recipients:
            recipient.enqueue(
                encode(packet("USERS", "server", recipient.username, content))
            )

    def read_loop(self, session):
        read_client(self, session)

    def handle_client(self, session):
        writer = threading.Thread(
            target=session.write_loop, name=f"writer-{session.sender}"
        )
        started = False
        try:
            writer.start()
            started = True
            self.read_loop(session)
        except (OSError, RuntimeError) as exc:
            if not session.stopped.is_set():
                print(f"[CLIENT ERROR] {session.sender}: {exc}", flush=True)
        finally:
            session.stop()
            # No state/DB lock is held while waiting for a running job.
            # Discard queued requests; finish the active one BEFORE removing names.
            self.scheduler.cancel_client(session)
            if started:
                writer.join()
            session.conn.close()
            with self.lock:
                self.clients.pop(session.conn, None)
                self.reader_threads.discard(threading.current_thread())
                snapshot = None
                if session.username is not None:
                    group = self.names.get(session.username.lower(), set())
                    group.discard(session)
                    if not group:
                        self.names.pop(session.username.lower(), None)
                    self.remove_from_room_locked(session)
                    self.revision += 1
                    snapshot = self.presence_locked()
                online = len(self.names)
            self.slots.release()
            self.change_listener()
            if snapshot is not None and not self.stopped.is_set():
                self.publish_presence(snapshot)
            print(f"[DISCONNECT] {session.sender} | Named online: {online}", flush=True)

    def serve_forever(self):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
                listener.bind((self.host, self.port))
                listener.listen()
                self.port = listener.getsockname()[1]
                self.batch_writer.start()
                self.scheduler.start()
                self.ready.set()
                self.startup_complete.set()
                listener.settimeout(0.5)
                print(f"[SERVER] Listening {self.host}:{self.port}", flush=True)
                print(
                    f"[SCHEDULER] {self.scheduler.mode} | workers={self.scheduler.worker_count} | "
                    f"queue={self.scheduler.capacity} | per-client={self.scheduler.per_client}",
                    flush=True,
                )
                while not self.stopped.is_set():
                    try:
                        conn, addr = listener.accept()
                    except socket.timeout:
                        continue
                    if not self.slots.acquire(blocking=False):
                        print(f"[REJECT] {addr}: SERVER_FULL", flush=True)
                        with conn:
                            try:
                                conn.settimeout(0.2)
                                conn.sendall(
                                    encode(error("SERVER_FULL", "Server da day"))
                                )
                            except OSError:
                                pass
                        continue
                    session = Session(conn, addr)
                    worker = threading.Thread(
                        target=self.handle_client,
                        args=(session,),
                        name=f"reader-{session.sender}",
                    )
                    try:
                        conn.settimeout(IO_TIMEOUT)
                        with self.lock:
                            self.clients[conn] = session
                            self.reader_threads.add(worker)
                            online = len(self.clients)
                        worker.start()
                    except (RuntimeError, OSError):
                        with self.lock:
                            self.clients.pop(conn, None)
                            self.reader_threads.discard(worker)
                        conn.close()
                        self.slots.release()
                        raise
                    print(
                        f"[CONNECT] {session.sender} | Connections: {online}",
                        flush=True,
                    )
        except OSError as exc:
            self.startup_error = exc
            print(
                f"[SERVER ERROR] Cannot listen on {self.host}:{self.port}: {exc}",
                flush=True,
            )
        except KeyboardInterrupt:
            print("\n[SERVER] Dang dung...", flush=True)
        finally:
            self.startup_complete.set()
            self.stopped.set()
            self.scheduler.close()
            with self.lock:
                sessions = list(self.clients.values())
                workers = list(self.reader_threads)
            for session in sessions:
                session.stop()
            for worker in workers:
                worker.join()
            self.scheduler.join()
            self.batch_writer.close()
            print(
                "[SCHEDULER METRICS] " + json.dumps(self.scheduler.snapshot()),
                flush=True,
            )
            print("[SERVER] Da dong ket noi va dung cac worker.", flush=True)

    def dispatch(self, session, message):
        dispatch_request(self, session, message)

    @property
    def workers(self):
        """Old name for reader threads; request workers live in scheduler.threads."""
        return self.reader_threads
