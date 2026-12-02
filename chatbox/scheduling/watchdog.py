"""Monitor overdue handlers. Signals cooperative cancellation; never frees active."""


def monitor_workers(scheduler):
    while not scheduler.watchdog_stop.wait(0.1):
        with scheduler.condition:
            for sequence, budget in scheduler.running.items():
                if budget.expired and not budget.warned:
                    budget.warned = True
                    budget.cancelled.set()
                    scheduler.overdue += 1
                    # No account name, message body or password in diagnostics.
                    print(
                        f"[WATCHDOG] request={sequence} exceeded processing deadline; "
                        "waiting for cooperative cancellation",
                        flush=True,
                    )
