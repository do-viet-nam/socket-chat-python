"""Compare per-message commits and the opt-in BatchWriter at storage level."""
import argparse
import csv
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from pathlib import Path
import math
import statistics
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from chatbox.persistence.store import ChatStore
from chatbox.persistence.batch_writer import BatchWriter, insert_message


class MeasuredStore(ChatStore):
    def __init__(self, path):
        self.measure = False
        self.commits = 0
        self.counter_lock = threading.Lock()
        super().__init__(path)

    def connect(self):
        conn = super().connect()
        if self.measure:
            conn.set_trace_callback(self.trace)
        return conn

    def trace(self, sql):
        if sql.strip().upper() in ('COMMIT', 'END', 'END TRANSACTION'):
            with self.counter_lock:
                self.commits += 1


def run_case(mode, workers, messages, repeat, batch_size, wait_ms):
    with tempfile.TemporaryDirectory(prefix='chat_bench_') as folder:
        store = MeasuredStore(Path(folder) / 'bench.db')
        for name in ('BenchSender', 'BenchReceiver'):
            store.register_user(name, 'Test-only_2026!')
        sender = store.find_user('BenchSender')['id']
        receiver = store.find_user('BenchReceiver')['id']
        store.social(sender, 'friend_request', {'user_id': receiver})
        store.social(receiver, 'friend_accept', {'user_id': sender})
        writer = None
        if mode == 'batch':
            writer = BatchWriter(store, size=batch_size, wait=wait_ms / 1000,
                                 capacity=max(256, workers))
            writer.start()
        store.measure = True
        ready = threading.Barrier(workers + 1, timeout=60)

        def send(worker):
            ready.wait()
            results = []
            for index in range(messages):
                content = f'worker-{worker}-message-{index}'
                start = time.perf_counter()
                try:
                    if writer is None:
                        msg_id = store.save_message(sender, content, receiver_id=receiver)
                    else:
                        msg_id = writer.submit(lambda conn: insert_message(
                            store, conn, sender, content, receiver_id=receiver))
                    results.append((msg_id, content, (time.perf_counter()-start)*1000, None))
                except Exception as exc:
                    results.append((None, content, None, f'{type(exc).__name__}: {exc}'))
            return results

        try:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futures = [pool.submit(send, i) for i in range(workers)]
                # Wait for worker startup outside the measured interval.
                deadline = time.monotonic() + 60
                while ready.n_waiting < workers:
                    if time.monotonic() >= deadline:
                        ready.abort()
                        raise RuntimeError('Worker startup timed out')
                    time.sleep(0.001)
                start = time.perf_counter()
                ready.wait()
                results = [r for f in futures for r in f.result()]
                elapsed = time.perf_counter() - start
        finally:
            if writer is not None:
                writer.close()
            store.measure = False

        with closing(store.connect()) as conn:
            rows = conn.execute('SELECT id, content FROM messages').fetchall()
        expected = workers * messages
        successful = [(i, c) for i, c, _, e in results if e is None]
        errors = [e for _, _, _, e in results if e is not None]
        latencies = sorted(ms for _, _, ms, e in results if e is None)
        actual = [(r['id'], r['content']) for r in rows]
        expected_content = {f'worker-{w}-message-{i}' for w in range(workers) for i in range(messages)}
        valid = (not errors and len(actual) == len(successful) == expected
                 and len({i for i, _ in successful}) == expected
                 and set(actual) == set(successful)
                 and {c for _, c in actual} == expected_content)
        row = dict(mode=mode, repeat=repeat, threads=workers,
                   messages_per_thread=messages, expected=expected,
                   successful=len(successful), saved=len(actual), errors=len(errors),
                   seconds=round(elapsed, 6),
                   throughput_msg_s=round(len(successful)/elapsed, 2),
                   avg_latency_ms=round(statistics.mean(latencies), 3) if latencies else '',
                   p95_latency_ms=round(latencies[math.ceil(0.95*len(latencies))-1], 3) if latencies else '',
                   max_latency_ms=round(latencies[-1], 3) if latencies else '',
                   commit_statements=store.commits,
                   batch_size=batch_size if writer else '',
                   batch_wait_ms=wait_ms if writer else '',
                   status='PASS' if valid else 'FAIL',
                   first_error=errors[0] if errors else '')
        print(f'{mode:8} | threads={workers:3} | run={repeat} | '
              f'{len(actual)}/{expected} saved | {elapsed:.3f}s | '
              f'{row["throughput_msg_s"]:.2f} msg/s | '
              f'avg={row["avg_latency_ms"]} ms | p95={row["p95_latency_ms"]} ms | '
              f'commits={store.commits} | {row["status"]}', flush=True)
        return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--threads', type=int, nargs='+', default=[1, 10, 50, 100, 200])
    parser.add_argument('--messages', type=int, default=10)
    parser.add_argument('--repeat', type=int, default=3)
    parser.add_argument('--batch-size', type=int, default=32)
    parser.add_argument('--wait-ms', type=float, default=10)
    args = parser.parse_args()
    if min(*args.threads, args.messages, args.repeat, args.batch_size) < 1 or args.wait_ms < 0:
        parser.error('Counts must be positive and wait-ms must be nonnegative')
    out = ROOT / 'tests' / 'results'
    out.mkdir(parents=True, exist_ok=True)
    path = out / f'batch_writer_benchmark_{datetime.now():%Y%m%d_%H%M%S_%f}.csv'
    all_pass = True
    with path.open('x', newline='', encoding='utf-8') as stream:
        csv_writer = None
        for workers in args.threads:
            for repeat in range(1, args.repeat + 1):
                # Alternate order to reduce systematic first-run effects.
                modes = ('baseline', 'batch') if repeat % 2 else ('batch', 'baseline')
                for mode in modes:
                    row = run_case(mode, workers, args.messages, repeat, args.batch_size, args.wait_ms)
                    if csv_writer is None:
                        csv_writer = csv.DictWriter(stream, fieldnames=list(row))
                        csv_writer.writeheader()
                    csv_writer.writerow(row)
                    stream.flush()
                    all_pass &= row['status'] == 'PASS'
    print(f'\nCSV: {path}')
    return 0 if all_pass else 1


if __name__ == '__main__':
    raise SystemExit(main())
