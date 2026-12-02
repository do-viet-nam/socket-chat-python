"""Reader: buffer TCP bytes, extract LF frames, validate and submit."""

import socket
from chatbox.protocol import MAX_MESSAGE_BYTES, process_message


def read_client(server, session):
    # Khong dung makefile/readline voi socket timeout.
    # Buffer byte tu giu lai tin chua hoan chinh qua nhieu lan recv.
    buffer = bytearray()
    while not server.stopped.is_set() and not session.stopped.is_set():
        try:
            chunk = session.conn.recv(4096)
        except socket.timeout:
            continue  # Client im lang van duoc giu ket noi.
        if not chunk:
            return
        buffer.extend(chunk)
        while b"\n" in buffer:
            end = buffer.index(b"\n") + 1
            if end > MAX_MESSAGE_BYTES:
                print(f"[SIZE ERROR] {session.sender}", flush=True)
                return
            line = bytes(buffer[:end])
            del buffer[:end]
            message = process_message(line)
            if not server.scheduler.submit(
                session,
                message,
                priority=server.request_priority(message),
                stop_event=session.stopped,
            ):
                return
            if session.stopped.is_set() or server.stopped.is_set():
                return
        if len(buffer) >= MAX_MESSAGE_BYTES:
            # Da du 4096 byte ma chua co newline: khong the hop le.
            print(f"[SIZE ERROR] {session.sender}", flush=True)
            return
