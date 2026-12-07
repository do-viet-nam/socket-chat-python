"""Compare one COMMIT per message vs standalone batching on temporary databases."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from statistics import mean
import tempfile
import threading
import time

from chatbox.persistence.batch_writer import BatchWriter, insert_message
from chatbox.persistence.store import ChatStore


class MeasuredStore(ChatStore):
    def __init__(self, path):
        self.commits = 0
        self.counter_lock = threading.Lock()
        super().__init__(path)

    def connect(self):
        conn = super().connect()
        def trace(sql):
            if sql.strip().upper() == "COMMIT":
                with self.counter_lock:
                    self.commits += 1
        conn.set_trace_callback(trace)
        return conn


def run(path, clients, messages, batched):
    store = MeasuredStore(path)
    a = store.register_user("Sender", "Demo-only-password123")["id"]
    b = store.register_user("Receiver", "Demo-only-password123")["id"]
    store.social(a, "friend_request", {"user_id": b})
    store.social(b, "friend_accept", {"user_id": a})
    store.commits = 0
    writer = BatchWriter(store) if batched else None
    barrier = threading.Barrier(clients)
    if writer:
        writer.start()

    def producer(index):
        barrier.wait(timeout=30)
        samples, ids = [], []
        for n in range(messages):
            content = f"{index}:{n}"
            before = time.perf_counter()
            if writer:
                mid = writer.submit(lambda conn: insert_message(
                    store, conn, a, content, receiver_id=b
                ))
            else:
                mid = store.save_message(a, content, receiver_id=b)
            samples.append((time.perf_counter() - before) * 1000)
            ids.append(mid)
        return samples, ids

    try:
        with ThreadPoolExecutor(max_workers=clients) as pool:
            start = time.perf_counter()
            results = list(pool.map(producer, range(clients)))
            elapsed = time.perf_counter() - start
    finally:
        if writer:
            writer.close()
    samples = sorted(s for result, _ in results for s in result)
    ids = [mid for _, result in results for mid in result]
    with closing(store.connect()) as conn:
        rows = conn.execute("SELECT id, content FROM messages").fetchall()
    expected = clients * messages
    assert len(rows) == len(set(ids)) == expected
    assert {r["id"] for r in rows} == set(ids)
    assert {r["content"] for r in rows} == {
        f"{i}:{n}" for i in range(clients) for n in range(messages)
    }
    p95 = samples[(95 * len(samples) + 99) // 100 - 1]
    mode = "Batch Writer" if batched else "Per-request COMMIT"
    print(f"{mode}: {expected} messages | {store.commits} COMMITs | "
          f"{elapsed:.3f}s | {expected/elapsed:.2f} msg/s | "
          f"mean {mean(samples):.2f}ms | p95 {p95:.2f}ms")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clients", type=int, default=10)
    parser.add_argument("--messages", type=int, default=10)
    args = parser.parse_args()
    if not 1 <= args.clients <= 100 or not 1 <= args.messages <= 1000:
        parser.error("clients must be 1..100, messages 1..1000")
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp) / "baseline.db", args.clients, args.messages, False)
        run(Path(tmp) / "batch.db", args.clients, args.messages, True)


if __name__ == "__main__":
    main()
