"""A+B: shared wire format and validation. No server/storage imports."""

import json
import re

MAX_MESSAGE_BYTES = 4096
MAX_CONTENT_CHARS = 500
FIELDS = {"type", "sender", "receiver", "content"}


def encode(message):
    return json.dumps(message, ensure_ascii=False).encode("utf-8") + b"\n"


def packet(kind, sender, receiver, content):
    return dict(type=kind, sender=sender, receiver=receiver, content=content)


def error(code, message, receiver=""):
    return packet("ERROR", "server", receiver, f"{code}: {message}")


def process_message(line):
    try:
        msg = json.loads(line.decode("utf-8"))
    except (ValueError, RecursionError):
        return error("INVALID_JSON", "JSON hoac UTF-8 khong hop le")
    if not isinstance(msg, dict) or set(msg) != FIELDS:
        return error(
            "INVALID_FIELDS", "Can dung 4 truong: type, sender, receiver, content"
        )
    if not all(isinstance(v, str) for v in msg.values()):
        return error("INVALID_FIELD_TYPE", "Ca 4 truong phai la chuoi")
    try:
        for value in msg.values():
            value.encode("utf-8")
    except UnicodeEncodeError:
        return error("INVALID_UNICODE", "Unicode khong hop le")
    if len(msg["sender"]) > 64 or len(msg["receiver"]) > 64:
        return error("INVALID_ADDRESS", "sender va receiver toi da 64 ky tu")
    sender, kind = msg["sender"], msg["type"]
    if kind not in (
        "PING",
        "CHAT",
        "CHAT_SEND",
        "HELLO",
        "LIST",
        "JOIN",
        "LEAVE",
        "ROOMS",
        "REGISTER",
        "LOGIN",
        "HISTORY",
        "SOCIAL",
    ):
        return error("UNKNOWN_TYPE", "Loai tin nhan chua duoc ho tro", sender)
    if kind not in ("CHAT", "CHAT_SEND", "HISTORY") and msg["receiver"] != "server":
        return error("INVALID_RECEIVER", "Lenh dieu khien gui den server", sender)
    if kind == "PING":
        # B v1.0: no registration and no request_id required.
        return packet("PONG", "server", sender, "ok")
    if kind == "JOIN" and not re.fullmatch(r"[A-Za-z0-9_]{1,20}", msg["content"]):
        return error(
            "INVALID_ROOM", "Ten phong gom 1-20 chu cai ASCII, so hoac _", sender
        )
    if kind == "HISTORY":
        try:
            history_options(msg["content"])
        except ValueError:
            return error(
                "INVALID_LIMIT", "History: limit 1..50, một cursor ID dương", sender
            )
    if kind in ("CHAT", "CHAT_SEND", "HISTORY"):
        target = msg["receiver"]
        if target != "*" and not re.fullmatch(
            r"@[A-Za-z0-9_]{1,20}|#[0-9]{5}|[A-Za-z0-9_]{3,20}(?:#[0-9]{5})?", target
        ):
            return error(
                "INVALID_RECIPIENT", "Nguoi nhan hoac phong khong hop le", sender
            )
    if kind in ("CHAT", "CHAT_SEND"):
        if not msg["content"].strip() or "\x00" in msg["content"]:
            return error("INVALID_CONTENT", "Noi dung khong duoc rong", sender)
        if len(msg["content"]) > MAX_CONTENT_CHARS:
            return error("CONTENT_TOO_LONG", "Toi da 500 ky tu", sender)
        target = msg["receiver"]
        if target != "*" and not re.fullmatch(
            r"@[A-Za-z0-9_]{1,20}|#[0-9]{5}|[A-Za-z0-9_]{3,20}(?:#[0-9]{5})?", target
        ):
            return error(
                "INVALID_RECIPIENT", "Nguoi nhan hoac phong khong hop le", sender
            )
    return msg


def history_options(content):
    """Old numeric limit or a JSON string containing limit/before_id/after_id."""
    try:
        value = json.loads(content)
    except (ValueError, RecursionError):
        raise ValueError("Invalid history options") from None
    if type(value) is int:
        value = {"limit": value}
    if not isinstance(value, dict) or set(value) - {"limit", "before_id", "after_id"}:
        raise ValueError("Invalid history fields")
    limit = value.get("limit", 50)
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("Invalid history limit")
    before, after = value.get("before_id"), value.get("after_id")
    if before is not None and after is not None:
        raise ValueError("Only one cursor is allowed")
    for cursor in (before, after):
        if cursor is not None and (type(cursor) is not int or not 0 < cursor < 2**63):
            raise ValueError("Invalid cursor")
    return dict(limit=limit, before_id=before, after_id=after)
