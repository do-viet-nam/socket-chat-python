"""C: local, isolated load test; does NOT contact or modify the real chat server."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
import time
from tests.test_support import Harness, PASSWORD, befriend, make_group


def run(clients, messages):
    h = Harness(max_clients=clients)
    try:
        names = [f"Load{i:03}" for i in range(clients)]
        # Setup excluded from measured chat interval; no reduced KDF work factor.
        for n in names:
            h.server.store.register_user(n, PASSWORD)
        for n in names[1:]:
            befriend(h.server.store, names[0], n)
        room = make_group(h.server.store, names[0], names[1:])
        peers = [h.peer() for _ in names]
        for p, n in zip(peers, names):
            p.login(n)
        expected = {f"load_{i}_{j}" for i in range(clients) for j in range(messages)}
        sent_times = {}

        def receive(peer):
            received = set()
            latencies = []
            while len(received) < len(expected):
                m = peer.until(lambda m: m["type"] in ("CHAT", "ERROR"), timeout=20)
                if m["type"] == "ERROR":
                    raise AssertionError(m["content"])
                assert m["receiver"] == "@" + room
                assert m["content"] in expected
                assert m["content"] not in received, "Duplicate live message"
                received.add(m["content"])
                latencies.append(
                    (time.perf_counter() - sent_times[m["content"]]) * 1000
                )
            return len(received), latencies

        def send(index):
            for j in range(messages):
                key = f"load_{index}_{j}"
                sent_times[key] = time.perf_counter()
                peers[index].send("CHAT", names[index], "@" + room, key)

        start = time.perf_counter()
        with ThreadPoolExecutor(max_workers=clients * 2) as pool:
            receivers = [pool.submit(receive, p) for p in peers]
            senders = [pool.submit(send, i) for i in range(clients)]
            for future in senders:
                future.result()
            results = [f.result() for f in receivers]
        elapsed = time.perf_counter() - start
        samples = sorted(v for _, values in results for v in values)
        with h.server.store.connect() as conn:
            stored = conn.execute("SELECT count(*) FROM messages").fetchone()[0]
        conn.close()
        assert stored == clients * messages, (stored, clients * messages)
        return {
            "clients": clients,
            "messages_per_client": messages,
            "messages_saved": stored,
            "deliveries_received": sum(count for count, _ in results),
            "expected_deliveries": clients * clients * messages,
            "seconds": round(elapsed, 3),
            "deliveries_per_second": round(len(samples) / elapsed, 1),
            "latency_p50_ms": round(samples[math.ceil(len(samples) * 0.5) - 1], 2),
            "latency_p95_ms": round(samples[math.ceil(len(samples) * 0.95) - 1], 2),
            "result": "PASS",
        }
    finally:
        h.stop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--clients", type=int, default=5)
    parser.add_argument("--messages", type=int, default=20)
    args = parser.parse_args()
    if not 2 <= args.clients <= 30 or not 1 <= args.messages <= 100:
        parser.error("clients 2..30; messages 1..100")
    print(json.dumps(run(args.clients, args.messages), indent=2))
