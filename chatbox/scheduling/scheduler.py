"""Bounded queues, per-client serialization and worker pool lifecycle."""

from collections import deque
import math
import threading
import time
from .models import Request
from .policies import choose_client
from .hrrn import ServiceEstimates
from .worker import run_worker
from .watchdog import monitor_workers
from chatbox.config import REQUEST_TIMEOUT


class RequestScheduler:
    MODES = ("fcfs", "rr", "priority", "hrrn")

    def __init__(
        self,
        handler,
        *,
        mode="rr",
        workers=4,
        capacity=256,
        per_client=32,
        aging_seconds=1.0,
        clock=time.monotonic,
        request_timeout=REQUEST_TIMEOUT,
    ):
        if mode not in self.MODES:
            raise ValueError("scheduler phai la fcfs, rr, priority hoac hrrn")
        if not 1 <= workers <= 32:
            raise ValueError("workers phai trong 1..32")
        if not 1 <= capacity <= 10000 or not 1 <= per_client <= capacity:
            raise ValueError("Can 1 <= per-client-queue <= request-queue <= 10000")
        if not math.isfinite(aging_seconds) or aging_seconds <= 0:
            raise ValueError("aging-seconds phai huu han va > 0")
        self.handler, self.mode, self.clock = handler, mode, clock
        self.worker_count, self.capacity = workers, capacity
        self.per_client, self.aging_seconds = per_client, aging_seconds
        if not math.isfinite(request_timeout) or request_timeout <= 0:
            raise ValueError("request-timeout must be finite and positive")
        self.request_timeout = request_timeout
        self.running = {}
        self.timed_out = 0
        self.overdue = 0
        self.watchdog_stop = threading.Event()
        self.watchdog = None
        self.condition = threading.Condition()
        self.queues = {}
        self.ready = deque()  # Each eligible client occurs exactly once.
        self.active = set()
        self.threads = []
        self.closed = False
        self.started = False
        self.pending = self.sequence = 0
        self.accepted = self.completed = self.cancelled = self.failed = 0
        self.peak_pending = self.peak_active = self.admission_waits = 0
        self.wait_total = self.run_total = 0.0
        self.wait_samples = deque(maxlen=10000)
        self.service_estimates = ServiceEstimates()

    def start(self):
        with self.condition:
            if self.closed or self.started:
                raise RuntimeError("Scheduler already started or closed")
            self.started = True
        try:
            self.watchdog = threading.Thread(
                target=monitor_workers,
                args=(self,),
                name="worker-watchdog",
                daemon=True,
            )
            self.watchdog.start()
            for index in range(self.worker_count):
                thread = threading.Thread(
                    target=run_worker, args=(self,), name=f"request-worker-{index+1}"
                )
                thread.start()
                self.threads.append(thread)
        except BaseException:
            self.close()
            self.join()
            raise

    def submit(self, client, payload, *, priority=2, stop_event=None, timeout=None):
        """Backpressure: wait for space; False on timeout, disconnect or shutdown.

        A reader holds at most one parsed request outside the bounded queue.
        Waiting releases the Condition. No response is sent out of sequence.
        """
        deadline = None if timeout is None else time.monotonic() + timeout
        waited = False
        with self.condition:
            while True:
                if self.closed or (stop_event is not None and stop_event.is_set()):
                    return False
                own_queue = self.queues.get(client)
                if self.pending < self.capacity and (
                    own_queue is None or len(own_queue) < self.per_client
                ):
                    break
                if not waited:
                    self.admission_waits += 1
                    waited = True
                remaining = None if deadline is None else deadline - time.monotonic()
                if remaining is not None and remaining <= 0:
                    return False
                self.condition.wait(0.2 if remaining is None else min(0.2, remaining))
            if client not in self.queues:
                self.queues[client] = deque()
            own_queue = self.queues[client]
            if not own_queue and client not in self.active:
                self.ready.append(client)
            self.sequence += 1
            own_queue.append(
                Request(client, payload, priority, self.sequence, self.clock())
            )
            self.pending += 1
            self.accepted += 1
            self.peak_pending = max(self.peak_pending, self.pending)
            self.condition.notify_all()
            return True

    def _take_locked(self):
        if not self.ready:
            return None
        client = choose_client(
            self.ready, self.queues, self.mode, self.clock(), self.aging_seconds,
            self.service_estimates
        )
        request = self.queues[client].popleft()
        self.pending -= 1
        self.active.add(client)
        self.peak_active = max(self.peak_active, len(self.active))
        self.condition.notify_all()
        return request

    def cancel_client(self, client):
        """Caller must stop that client's producer first; wait for its running job.

        The reader calls this before deleting authenticated state. Therefore a
        late LOGIN cannot recreate an online account after disconnect cleanup.
        """
        with self.condition:
            removed = len(self.queues.pop(client, ()))
            self.pending -= removed
            self.cancelled += removed
            if client in self.ready:
                self.ready.remove(client)
            self.condition.notify_all()
            while client in self.active:
                self.condition.wait()

    def wait_idle(self, timeout=10):
        deadline = time.monotonic() + timeout
        with self.condition:
            while self.pending or self.active:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self.condition.wait(remaining)
            return True

    def close(self):
        self.watchdog_stop.set()
        with self.condition:
            self.closed = True
            self.cancelled += self.pending
            self.pending = 0
            self.queues.clear()
            self.ready.clear()
            self.condition.notify_all()

    def join(self):
        for thread in self.threads:
            thread.join()
        if self.watchdog:
            self.watchdog.join()

    def snapshot(self):
        with self.condition:
            samples = sorted(self.wait_samples)
            return dict(
                mode=self.mode,
                service_estimates_ms=self.service_estimates.snapshot(),
                workers=self.worker_count,
                capacity=self.capacity,
                per_client=self.per_client,
                aging_seconds=self.aging_seconds,
                pending=self.pending,
                active=len(self.active),
                accepted=self.accepted,
                completed=self.completed,
                cancelled=self.cancelled,
                failed=self.failed,
                timed_out=self.timed_out,
                overdue=self.overdue,
                overdue_active=sum(b.expired for b in self.running.values()),
                request_timeout=self.request_timeout,
                peak_pending=self.peak_pending,
                peak_active=self.peak_active,
                admission_waits=self.admission_waits,
                mean_queue_wait_ms=1000 * self.wait_total / max(1, self.completed),
                p95_queue_wait_ms=(
                    1000 * samples[math.ceil(0.95 * len(samples)) - 1] if samples else 0
                ),
                p95_sample_count=len(samples),
                mean_service_ms=1000 * self.run_total / max(1, self.completed),
            )


def add_scheduler_arguments(parser):
    parser.add_argument("--scheduler", choices=RequestScheduler.MODES, default="rr")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--request-queue", type=int, default=256)
    parser.add_argument("--per-client-queue", type=int, default=32)
    parser.add_argument("--aging-seconds", type=float, default=1.0)
    parser.add_argument(
        "--request-timeout",
        type=float,
        default=REQUEST_TIMEOUT,
        help="Cooperative handler deadline in seconds; not forced thread termination",
    )


def scheduler_options(args):
    return dict(
        scheduler_mode=args.scheduler,
        request_workers=args.workers,
        request_capacity=args.request_queue,
        per_client_queue=args.per_client_queue,
        aging_seconds=args.aging_seconds,
        request_timeout=args.request_timeout,
    )
