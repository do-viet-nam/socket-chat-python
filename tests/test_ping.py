"""Manual integration test: start server first, then py test_ping.py --host IP."""

import argparse
import json
import socket


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()
    request = {
        "type": "PING",
        "sender": "client_B",
        "receiver": "server",
        "content": "hello",
    }
    expected = {
        "type": "PONG",
        "sender": "server",
        "receiver": "client_B",
        "content": "ok",
    }
    with socket.create_connection((args.host, args.port), timeout=5) as conn:
        conn.sendall(json.dumps(request, ensure_ascii=False).encode("utf-8") + b"\n")
        with conn.makefile("rb") as reader:
            line = reader.readline(4097)
            assert line.endswith(b"\n") and len(line) <= 4096, "Invalid framing"
            response = json.loads(line.decode("utf-8"))
            print("SEND:", request)
            print("RECV:", response)
            assert response == expected, response
            print("PASS: PONG dung mau cua B.")


if __name__ == "__main__":
    main()
