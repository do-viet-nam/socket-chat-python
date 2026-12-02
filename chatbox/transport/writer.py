"""Writer: drain one session's outbox. Only this loop sends normal TCP frames."""

import queue


def write_client(session):
    try:
        while not session.stopped.is_set():
            try:
                data = session.outbox.get(timeout=0.2)
            except queue.Empty:
                continue
            session.conn.sendall(data)
    except OSError as exc:
        if not session.stopped.is_set():
            print(f"[SEND ERROR] {session.sender}: {exc}", flush=True)
    finally:
        session.stop()
