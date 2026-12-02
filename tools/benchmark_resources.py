"""Isolated TCP group-chat benchmark; CPU/RSS measured in server process only."""
import argparse
import csv
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
import math
import multiprocessing as mp
import os
from pathlib import Path
import tempfile
import threading
import time

import psutil
from chatbox.persistence.store import ChatStore
from chatbox.scheduling.scheduler import RequestScheduler
from chatbox.transport.server import ChatServer
from tests.test_support import Peer, PASSWORD, befriend, make_group


def serve(db, clients, mode, workers, pipe, stop):
    with open(os.devnull, 'w') as log, redirect_stdout(log):
        server = ChatServer('127.0.0.1', 0, clients, db,
                            scheduler_mode=mode, request_workers=workers)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            if not server.ready.wait(10):
                raise RuntimeError('Server did not start')
            pipe.send(server.port)
            stop.wait()
        finally:
            server.stopped.set()
            thread.join(15)
            pipe.close()


def cpu_seconds(proc):
    t = proc.cpu_times()
    return t.user + t.system


def benchmark(mode, clients, messages, workers, repeat):
    with tempfile.TemporaryDirectory() as tmp:
        db = str(Path(tmp) / 'test.db')
        store = ChatStore(db)
        names = [f'Load{i:03}' for i in range(clients)]
        for name in names:
            store.register_user(name, PASSWORD)
        for name in names[1:]:
            befriend(store, names[0], name)
        room = make_group(store, names[0], names[1:])
        ctx = mp.get_context('spawn')
        parent, child = ctx.Pipe(duplex=False)
        stop = ctx.Event()
        process = ctx.Process(target=serve, args=(db, clients, mode, workers, child, stop))
        peers = []
        process.start()
        child.close()
        try:
            if not parent.poll(15):
                raise RuntimeError('Server startup timed out')
            port = parent.recv()
            for name in names:
                p = Peer(port)
                peers.append(p)
                p.login(name)
            expected = {f'load_{i}_{j}' for i in range(clients) for j in range(messages)}
            sent = {}
            def send(i):
                for j in range(messages):
                    key = f'load_{i}_{j}'
                    sent[key] = time.perf_counter()
                    peers[i].send('CHAT', names[i], '@' + room, key)
            def receive(peer):
                seen = set()
                delays = []
                while len(seen) < len(expected):
                    msg = peer.until(lambda m: m['type'] in ('CHAT', 'ERROR'), timeout=30)
                    if msg['type'] == 'ERROR':
                        raise RuntimeError(msg['content'])
                    key = msg['content']
                    if msg['receiver'] != '@' + room or key not in expected or key in seen:
                        raise AssertionError('Unexpected or duplicate message')
                    seen.add(key)
                    delays.append((time.perf_counter() - sent[key]) * 1000)
                return delays
            proc = psutil.Process(process.pid)
            rss = [proc.memory_info().rss]
            sampling_done = threading.Event()
            def sample():
                while not sampling_done.wait(0.05):
                    rss.append(proc.memory_info().rss)
            with ThreadPoolExecutor(max_workers=clients * 2) as pool:
                receivers = [pool.submit(receive, p) for p in peers]
                cpu_start = cpu_seconds(proc)
                start = time.perf_counter()
                sampler = threading.Thread(target=sample)
                sampler.start()
                try:
                    senders = [pool.submit(send, i) for i in range(clients)]
                    for future in senders:
                        future.result()
                    delays = sorted(d for f in receivers for d in f.result())
                    elapsed = time.perf_counter() - start
                    cpu_used = cpu_seconds(proc) - cpu_start
                    rss.append(proc.memory_info().rss)
                finally:
                    sampling_done.set()
                    sampler.join()
            conn = store.connect()
            try:
                saved = conn.execute('SELECT count(*) FROM messages').fetchone()[0]
            finally:
                conn.close()
            assert saved == clients * messages
            assert len(delays) == clients * clients * messages
            return dict(mode=mode, clients=clients, workers=workers, repeat=repeat,
                        messages_per_client=messages, messages_saved=saved,
                        deliveries=len(delays), seconds=round(elapsed, 4),
                        server_cpu_avg_percent=round(100 * cpu_used / elapsed, 2),
                        server_ram_peak_mib=round(max(rss) / 2**20, 2),
                        messages_per_second=round(saved / elapsed, 2),
                        deliveries_per_second=round(len(delays) / elapsed, 2),
                        latency_p95_ms=round(delays[math.ceil(.95 * len(delays))-1], 2),
                        result='PASS')
        finally:
            for peer in peers:
                peer.close()
            stop.set()
            process.join(20)
            if process.is_alive():
                process.terminate()
                process.join()
            parent.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--clients', type=int, nargs='+', default=[5])
    parser.add_argument('--messages', type=int, default=20)
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--repeats', type=int, default=1)
    parser.add_argument('--output', default='docs/measurements/resources_comparison.csv')
    args = parser.parse_args()
    if any(not 2 <= n <= 30 for n in args.clients) or not 1 <= args.messages <= 100 or not 1 <= args.workers <= 32 or args.repeats < 1:
        parser.error('clients 2..30; messages 1..100; workers 1..32; repeats >= 1')
    path = Path(args.output)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', newline='', encoding='utf-8') as f:
        writer = None
        for clients in args.clients:
            for repeat in range(1, args.repeats + 1):
                for mode in RequestScheduler.MODES:
                    print(f'Running {mode}: {clients} clients, repeat {repeat}', flush=True)
                    row = benchmark(mode, clients, args.messages, args.workers, repeat)
                    if writer is None:
                        writer = csv.DictWriter(f, fieldnames=list(row))
                        writer.writeheader()
                    writer.writerow(row)
                    f.flush()
                    print(row, flush=True)
    print(f'Saved {path}')


if __name__ == '__main__':
    mp.freeze_support()
    main()
