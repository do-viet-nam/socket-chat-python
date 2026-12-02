"""Small server-push WebSocket endpoint; HTTP remains the command API.

Browser sends control frames only. Application data/fragmentation is rejected
with a close frame. No compression/extensions are negotiated. See RFC 6455.
"""

import base64
import hashlib
import json
import select
import struct
import time
from urllib.parse import urlsplit
from .errors import ApiError

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def frame(opcode, payload=b""):
    header = bytes((0x80 | opcode,))
    length = len(payload)
    if length < 126:
        header += bytes((length,))
    elif length < 65536:
        header += b"\x7e" + struct.pack("!H", length)
    else:
        header += b"\x7f" + struct.pack("!Q", length)
    return header + payload


class FrameError(Exception):
    pass


def control_frames(buffer):
    """Consume complete masked control frames, retain partial bytes."""
    while len(buffer) >= 2:
        first, second = buffer[0], buffer[1]
        opcode, length = first & 15, second & 127
        if first & 0x70 or not first & 0x80 or not second & 0x80:
            raise FrameError("Invalid control frame flags")
        if opcode not in (8, 9, 10) or length > 125:
            raise FrameError("Only small control frames supported")
        if len(buffer) < 6 + length:
            return
        mask = buffer[2:6]
        payload = bytes(b ^ mask[i % 4] for i, b in enumerate(buffer[6 : 6 + length]))
        del buffer[: 6 + length]
        if opcode == 8:
            if length == 1:
                raise FrameError("Invalid close payload")
            if length >= 2:
                code = struct.unpack("!H", payload[:2])[0]
                if (
                    code
                    not in {
                        1000,
                        1001,
                        1002,
                        1003,
                        1007,
                        1008,
                        1009,
                        1010,
                        1011,
                        1012,
                        1013,
                        1014,
                    }
                    and not 3000 <= code <= 4999
                ):
                    raise FrameError("Invalid close code")
                try:
                    payload[2:].decode("utf-8")
                except UnicodeError:
                    raise FrameError("Invalid close text") from None
        yield opcode, payload


def serve_events(handler):
    """Authenticate before upgrade; revalidate the cookie during the connection."""
    app = handler.server.app
    token = handler.token()
    app.session(token)
    origin = urlsplit(handler.headers.get("Origin", ""))
    if origin.scheme not in ("http", "https") or origin.netloc != handler.headers.get(
        "Host"
    ):
        raise ApiError("INVALID_ORIGIN", "Nguồn WebSocket không hợp lệ.", 403)
    if handler.headers.get("Upgrade", "").lower() != "websocket" or "upgrade" not in [
        x.strip().lower() for x in handler.headers.get("Connection", "").split(",")
    ]:
        raise ApiError("INVALID_WEBSOCKET", "Yêu cầu WebSocket không hợp lệ.")
    if handler.headers.get("Sec-WebSocket-Version") != "13":
        raise ApiError("INVALID_WEBSOCKET", "Cần WebSocket phiên bản 13.", 426)
    key = handler.headers.get("Sec-WebSocket-Key", "")
    try:
        if len(base64.b64decode(key, validate=True)) != 16:
            raise ValueError()
    except ValueError:
        raise ApiError("INVALID_WEBSOCKET", "Khóa WebSocket không hợp lệ.") from None
    accept = base64.b64encode(
        hashlib.sha1((key + GUID).encode("ascii")).digest()
    ).decode("ascii")
    handler.send_response(101)
    handler.send_header("Upgrade", "websocket")
    handler.send_header("Connection", "Upgrade")
    handler.send_header("Sec-WebSocket-Accept", accept)
    handler.end_headers()
    handler.wfile.flush()
    handler.close_connection = True
    conn = handler.connection
    conn.settimeout(2)
    hub = app.events
    if not hub.attach(conn):
        return
    previous = -1
    last_ping = last_pong = time.monotonic()
    buffer = bytearray()
    try:
        while not hub.closed.is_set():
            try:
                app.session(token, touch=False)
            except ApiError:
                conn.sendall(frame(8, struct.pack("!H", 1008)))
                return
            revision = hub.version()
            if revision != previous:
                conn.sendall(
                    frame(
                        1,
                        json.dumps({"type": "refresh", "revision": revision}).encode(),
                    )
                )
                previous = revision
            now = time.monotonic()
            if now - last_ping >= 20:
                conn.sendall(frame(9, b"chatbox"))
                last_ping = now
            if now - last_pong > 65:
                conn.sendall(frame(8, struct.pack("!H", 1001)))
                return
            readable, _, _ = select.select([conn], [], [], 0.1)
            if not readable:
                continue
            data = conn.recv(1024)
            if not data:
                return
            buffer.extend(data)
            for opcode, payload in control_frames(buffer):
                if opcode == 8:
                    conn.sendall(frame(8, payload))
                    return
                if opcode == 9:
                    conn.sendall(frame(10, payload))
                if opcode == 10:
                    last_pong = time.monotonic()
    except FrameError:
        try:
            conn.sendall(frame(8, struct.pack("!H", 1002)))
        except OSError:
            pass
    except (OSError, ValueError):
        pass
    finally:
        hub.detach(conn)
