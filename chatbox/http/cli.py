import argparse
from chatbox.config import DEFAULT_DB
from .application import Application
from .handler import make_http


def main():
    from chatbox.scheduling.scheduler import add_scheduler_arguments, scheduler_options

    parser = argparse.ArgumentParser(description="Chatbox web + TCP server, local lab")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--tcp-port", type=int, default=5000)
    parser.add_argument("--max-clients", type=int, default=30)
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--strictPort", action="store_true", help=argparse.SUPPRESS)
    add_scheduler_arguments(parser)
    args = parser.parse_args()
    try:
        app = Application(
            args.db,
            args.tcp_port,
            max_clients=args.max_clients,
            **scheduler_options(args),
        )
    except (ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    http = None
    try:
        http = make_http(app, args.host, args.port)
        print(
            f"[WEB] Mo http://127.0.0.1:{http.server_port} trong trinh duyet",
            flush=True,
        )
        if args.host == "0.0.0.0":
            print(
                "[WEB] May khac dung http://IP_MAY_SERVER:" + str(http.server_port),
                flush=True,
            )
        http.serve_forever()
    except OSError as exc:
        parser.error(f"Cannot open HTTP port {args.port}: {exc}")
    except KeyboardInterrupt:
        print("\n[WEB] Dang dung...", flush=True)
    finally:
        app.events.close()
        if http:
            http.server_close()
        app.close()
