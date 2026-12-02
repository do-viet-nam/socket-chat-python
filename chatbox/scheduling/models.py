from dataclasses import dataclass


@dataclass
class Request:
    client: object
    payload: object
    priority: int
    sequence: int
    submitted: float
