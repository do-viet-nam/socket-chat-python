"""Client B integration example: REGISTER/LOGIN and HISTORY in four-string packets."""

import argparse
import getpass
import json
import socket
import threading

FIELDS = {"type", "sender", "receiver", "content"}
MAX_MESSAGE_BYTES = 4096


def packet(kind, sender, receiver="server", content=""):
    return dict(type=kind, sender=sender, receiver=receiver, content=content)


def encode(msg):
    data = json.dumps(msg, ensure_ascii=False).encode("utf-8") + b"\n"
    if len(data) > MAX_MESSAGE_BYTES:
        raise ValueError("Tin vuot 4096 byte")
    return data


def read_message(reader):
    line = reader.readline(MAX_MESSAGE_BYTES + 1)
    if not line:
        raise EOFError("Server da dong ket noi")
    if len(line) > MAX_MESSAGE_BYTES or not line.endswith(b"\n"):
        raise ValueError("Phan hoi sai kich thuoc/ranh gioi")
    msg = json.loads(line.decode("utf-8"))
    if (
        not isinstance(msg, dict)
        or set(msg) != FIELDS
        or not all(isinstance(v, str) for v in msg.values())
    ):
        raise ValueError("Phan hoi khong dung 4 truong chuoi")
    return msg


def parse_input(text, name):
    if text.startswith("/social "):
        return packet("SOCIAL", name, content=text[len("/social ") :])
    parts = text.split(maxsplit=2)
    command = parts[0]
    if command == "/help":
        print("/ping | /list | /rooms | /join g_1 | /leave | /msg #12345 noi_dung")
        print("/history [#12345|@g_1|*] [1..50] | /social JSON | /logout | /quit")
        return None
    if command in ("/ping", "/list", "/rooms", "/leave") and len(parts) == 1:
        return packet(
            {"/ping": "PING", "/list": "LIST", "/rooms": "ROOMS", "/leave": "LEAVE"}[
                command
            ],
            name,
        )
    if command == "/join" and len(parts) == 2:
        return packet("JOIN", name, content=parts[1])
    if command == "/msg" and len(parts) == 3:
        msg = packet("CHAT", name, parts[1], parts[2])
    elif command == "/history":
        target = "*"
        limit = "20"
        if len(parts) == 2:
            if parts[1].isdigit():
                limit = parts[1]
            else:
                target = parts[1]
        elif len(parts) == 3:
            target, limit = parts[1:]
        if not limit.isascii() or not limit.isdigit() or not 1 <= int(limit) <= 50:
            print("So tin can trong 1..50")
            return None
        return packet("HISTORY", name, target, str(int(limit)))
    elif command.startswith("/"):
        print("Sai lenh. Dung /help.")
        return None
    else:
        msg = packet("CHAT", name, "*", text)
    if len(msg["content"]) > 500 or "\x00" in msg["content"]:
        print("Tin toi da 500 ky tu, khong chua NUL.")
        return None
    return msg


def receive_messages(conn, reader, stopped):
    revision = -1
    try:
        while not stopped.is_set():
            msg = read_message(reader)
            kind, content = msg["type"], msg["content"]
            if kind == "USERS":
                state = json.loads(content)
                if state["revision"] >= revision:
                    revision = state["revision"]
                    print("\n[ONLINE] " + ", ".join(state["users"]))
            elif kind == "CHAT":
                print(f"\n[{msg['sender']} -> {msg['receiver']}] {content}")
            elif kind == "ROOMS":
                state = json.loads(content)
                print(
                    "\n[PHONG] "
                    + ", ".join(
                        f"{r['title']} [{r['name']}] ({r['members']})"
                        for r in state["rooms"]
                    )
                )
            elif kind in ("HISTORY_BEGIN", "HISTORY_END"):
                state = json.loads(content)
                print(f"\n[{kind}] {state['target']}: {state['count']} tin")
            elif kind == "HISTORY_ITEM":
                row = json.loads(content)
                print(
                    f"\n[LICH SU #{row['id']} | {row['timestamp']}] {row['sender']} -> {row['receiver']}: {row['content']}"
                )
            else:
                print(f"\n[{kind}] {content}")
    except (OSError, EOFError, ValueError, KeyError, TypeError) as exc:
        if not stopped.is_set():
            print(f"\n[NGAT/LOI NHAN] {exc}")
    finally:
        stopped.set()
        try:
            conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        print("\nNhan Enter neu con dang o o nhap.")


def main(host, port, name, register=False):
    # getpass keeps password out of terminal history and command-line arguments.
    password = getpass.getpass("Mat khau (8-128 ky tu; dung mat khau thu nghiem): ")
    if not 8 <= len(password) <= 128:
        print("Mat khau can 8-128 ky tu")
        return
    if register and password != getpass.getpass("Nhap lai mat khau: "):
        print("Hai mat khau khong khop")
        return
    stopped = threading.Event()
    with socket.create_connection((host, port), timeout=10) as conn:
        with conn.makefile("rb") as reader:
            if register:
                conn.sendall(encode(packet("REGISTER", name, content=password)))
                reply = read_message(reader)
                print(f"[{reply['type']}] {reply['content']}")
                if reply["type"] != "REGISTER_OK":
                    return
            conn.sendall(encode(packet("LOGIN", name, content=password)))
            while True:
                reply = read_message(reader)
                if reply["type"] == "LOGIN_OK":
                    break
                if reply["type"] == "ERROR":
                    print("[ERROR] " + reply["content"])
                    return
            name = reply["receiver"]  # Canonical spelling from authenticated server.
            password = None
            print(f"[LOGIN_OK] {name} | Chua chon nhom")
            print("Ket ban va tao nhom tren web hoac /social. /help de xem lenh.")
            conn.settimeout(None)  # No timed makefile reads in the long-lived receiver.
            receiver = threading.Thread(
                target=receive_messages, args=(conn, reader, stopped)
            )
            receiver.start()
            try:
                while not stopped.is_set():
                    text = input("> ")
                    if stopped.is_set() or text.strip() in ("/quit", "/logout"):
                        break
                    if text.strip():
                        msg = parse_input(text, name)
                        if msg:
                            conn.sendall(encode(msg))
            finally:
                stopped.set()
                try:
                    conn.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                receiver.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--name", required=True)
    parser.add_argument(
        "--register", action="store_true", help="Create account, then login"
    )
    args = parser.parse_args()
    try:
        main(args.host, args.port, args.name, args.register)
    except (KeyboardInterrupt, EOFError):
        print("\nDa thoat.")
    except (OSError, ValueError) as exc:
        print(f"[ERROR] {exc}")
