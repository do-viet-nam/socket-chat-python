# SQLite Batch Writer (standalone prototype)

The default server is unchanged: each chat request uses ChatStore.save_message
and commits individually. ChatServer does not start or call BatchWriter.
This branch adds a separate opt-in module and test/demo code only.

The prototype uses one FIFO writer, max batch size 32, max collection window
10 ms, capacity 256. Each batch uses BEGIN IMMEDIATE, a SAVEPOINT per message,
and a single COMMIT. Results are returned only after commit. The demo-only
insert_message adapter mirrors the baseline message validation and SQL; when
integrating later, consolidate the duplicate INSERT logic and re-test delivery,
authorization, deadlines and server lifecycle.

Run the isolated tests:
    python -m unittest discover -s tests -p test_batch_writer.py -v

Run a standalone comparison (temporary databases, no real chat data):
    python -m tools.benchmark_batch_writer --clients 10 --messages 10
    python -m tools.benchmark_batch_writer --clients 50 --messages 10
    python -m tools.benchmark_batch_writer --clients 100 --messages 10

This compares database persistence only, not end-to-end TCP. Use multiple runs
and report measured throughput, latency and COMMIT count, not assumed gains.
No caller may hold store.write_lock while waiting for a batch result.
