"""Cooperative deadlines: never kill a thread or release its active slot early."""

from contextlib import contextmanager
from contextvars import ContextVar
import threading
import time


class RequestTimeout(TimeoutError):
    """The request could not complete a cancellable operation in its budget."""


class RequestBudget:
    def __init__(self, seconds):
        self.started = time.monotonic()
        self.deadline = self.started + seconds
        self.cancelled = threading.Event()
        self.warned = False

    @property
    def expired(self):
        return self.cancelled.is_set() or time.monotonic() >= self.deadline


_budget = ContextVar("chatbox_request_budget", default=None)


def current_budget():
    return _budget.get()


def checkpoint():
    budget = current_budget()
    if budget and budget.expired:
        raise RequestTimeout("Request exceeded its processing deadline")


def remaining(default=5.0):
    checkpoint()
    budget = current_budget()
    return (
        max(0.001, min(default, budget.deadline - time.monotonic()))
        if budget
        else default
    )


@contextmanager
def use_budget(budget):
    token = _budget.set(budget)
    try:
        checkpoint()
        yield
    finally:
        _budget.reset(token)


class DeadlineLock:
    """Lock/RLock whose request-side waits observe the current deadline.

    Lifecycle cleanup outside a request still waits normally. This wrapper is
    intentionally NOT used as Condition's internal lock.
    """

    def __init__(self, reentrant=False):
        self.lock = threading.RLock() if reentrant else threading.Lock()

    def acquire(self, blocking=True, timeout=-1):
        if not blocking:
            checkpoint()
            return self.lock.acquire(False)
        budget = current_budget()
        if budget is None:
            return self.lock.acquire(timeout=timeout)
        end = None if timeout < 0 else time.monotonic() + timeout
        while True:
            checkpoint()
            wait = remaining(0.05)
            if end is not None:
                wait = max(0, min(wait, end - time.monotonic()))
            if self.lock.acquire(timeout=wait):
                try:
                    checkpoint()
                except RequestTimeout:
                    self.lock.release()
                    raise
                return True
            if end is not None and time.monotonic() >= end:
                return False

    def release(self):
        self.lock.release()

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *exc):
        self.release()
