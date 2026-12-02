"""SQLite waits, long queries and transaction completion honor request budgets."""

import sqlite3
from .deadlines import current_budget, checkpoint, remaining, RequestTimeout


class BudgetConnection(sqlite3.Connection):
    def __exit__(self, kind, error, traceback):
        try:
            if kind is None:
                checkpoint()
        except RequestTimeout as exc:
            self.set_progress_handler(None, 0)
            super().__exit__(type(exc), exc, exc.__traceback__)
            raise
        # Rollback must always be allowed, even when the request has expired.
        if kind is not None:
            self.set_progress_handler(None, 0)
        return super().__exit__(kind, error, traceback)


def connect_database(path):
    budget = current_budget()
    conn = sqlite3.connect(
        path, timeout=remaining(5), isolation_level="DEFERRED", factory=BudgetConnection
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    if budget:
        conn.set_progress_handler(lambda: int(budget.expired), 1000)
    return conn
