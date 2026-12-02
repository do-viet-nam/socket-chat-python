"""Selection only: called while the scheduler Condition is held."""


def choose_client(ready, queues, mode, now, aging_seconds):
    if mode == "rr":
        return ready.popleft()

    def rank(client):
        request = queues[client][0]
        if mode == "fcfs":
            return (request.sequence,)
        effective = request.priority - int(
            max(0, now - request.submitted) / aging_seconds
        )
        return effective, request.sequence

    client = min(ready, key=rank)
    ready.remove(client)
    return client
