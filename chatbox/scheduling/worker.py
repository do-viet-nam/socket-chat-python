"""Worker execution loop, separate from queue selection policy."""

from chatbox.runtime.deadlines import RequestBudget, RequestTimeout, use_budget


def run_worker(scheduler):
    while True:
        with scheduler.condition:
            while not scheduler.closed and not scheduler.ready:
                scheduler.condition.wait()
            if scheduler.closed:
                return
            request = scheduler._take_locked()
            started = scheduler.clock()
            wait = max(0, started - request.submitted)
            budget = RequestBudget(scheduler.request_timeout)
            scheduler.running[request.sequence] = budget
        failed = False
        timed_out = False
        try:
            with use_budget(budget):
                scheduler.handler(request.client, request.payload)
        except RequestTimeout:
            failed = timed_out = True
        except Exception as exc:
            failed = True
            # No message body/password/user identifiers in scheduler logs.
            print(f"[WORKER ERROR] {type(exc).__name__}", flush=True)
        finally:
            elapsed = max(0, scheduler.clock() - started)
            with scheduler.condition:
                scheduler.running.pop(request.sequence, None)
                scheduler.timed_out += int(timed_out)
                scheduler.active.remove(request.client)
                own_queue = scheduler.queues.get(request.client)
                if own_queue:
                    scheduler.ready.append(request.client)
                else:
                    scheduler.queues.pop(request.client, None)
                scheduler.completed += 1
                scheduler.failed += int(failed)
                scheduler.wait_total += wait
                scheduler.run_total += elapsed
                if not failed:
                    scheduler.service_estimates.observe(request.payload, elapsed)
                scheduler.wait_samples.append(wait)
                scheduler.condition.notify_all()
