"""Start TCP only. Implementation: chatbox/transport/."""

import argparse
from chatbox.config import DEFAULT_DB, QUEUE_SIZE, IO_TIMEOUT
from chatbox.protocol import (
    MAX_MESSAGE_BYTES,
    MAX_CONTENT_CHARS,
    FIELDS,
    encode,
    packet,
    error,
    process_message,
)
from chatbox.transport.server import ChatServer
from chatbox.transport.session import Session
from chatbox.scheduling.scheduler import add_scheduler_arguments, scheduler_options

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Chat server - protocol B, four string fields"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--max-clients", type=int, default=3)
    parser.add_argument("--db", default=str(DEFAULT_DB))
    add_scheduler_arguments(parser)
    args = parser.parse_args()
    if not 1 <= args.max_clients <= 100:
        parser.error("--max-clients phai trong 1..100")
    try:
        server = ChatServer(
            args.host, args.port, args.max_clients, args.db, **scheduler_options(args)
        )
    except ValueError as exc:
        parser.error(str(exc))
    server.serve_forever()
