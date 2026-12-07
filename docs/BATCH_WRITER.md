# SQLite Batch Writer

The TCP writer still drains each session outbox. The database batch writer owns
a bounded FIFO queue of chat persistence jobs. Defaults: 32 jobs, up to 10 ms
collection window, 256 pending jobs, one writer. Other store APIs retain their
synchronous behavior and share the existing write lock.

Each batch uses BEGIN IMMEDIATE, one SAVEPOINT per message, and one COMMIT.
Authorization and group recipient selection happen in the transaction. A failed
validation or integrity check rolls back only that message. A transaction-level
failure rejects all uncommitted jobs. TCP fanout and CHAT_ACK occur only after
commit, in insertion order, while holding the shared write lock. No caller may
hold that lock while submitting a job.

Queued expired requests can be cancelled; running requests wait until their
transaction resolves. A deadline observed before commit causes the affected
successful transaction to roll back and the remaining live SQL jobs to replay.
As with the original store, a deadline can race with physical commit; check
history before retrying a timed-out request. No retry is performed after an
uncertain SQLite commit or a post-commit delivery failure. Shutdown drains
accepted jobs after scheduler shutdown.

Run: python -m unittest discover -s tests -p test_batch_writer.py -v
Then run: python -m unittest discover -s tests -v

Benchmark before claiming speed improvements; with four request workers the
usual batch contains at most four outstanding chat requests. Compare identical
workloads and worker counts, throughput, p50/p95 latency and error counts.
