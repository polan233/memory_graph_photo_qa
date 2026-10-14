import threading
import time

from mgx.concurrency import max_workers, thread_map


def test_thread_map_keeps_input_order_when_items_finish_out_of_order(monkeypatch):
    monkeypatch.delenv("MGX_CONCURRENCY", raising=False)
    finished = []

    def work(delay):
        time.sleep(delay)
        finished.append(delay)
        return delay * 10

    assert thread_map(work, [0.3, 0.2, 0.1, 0.0]) == [3.0, 2.0, 1.0, 0.0]
    assert finished == [0.0, 0.1, 0.2, 0.3]


def test_concurrency_one_runs_in_calling_thread(monkeypatch):
    monkeypatch.setenv("MGX_CONCURRENCY", "1")
    assert max_workers() == 1
    threads = thread_map(lambda _: threading.get_ident(), range(5))
    assert threads == [threading.get_ident()] * 5


def test_max_workers_default_and_floor(monkeypatch):
    monkeypatch.delenv("MGX_CONCURRENCY", raising=False)
    assert max_workers() == 8
    monkeypatch.setenv("MGX_CONCURRENCY", "0")
    assert max_workers() == 1


def test_max_workers_named_env_and_explicit_workers(monkeypatch):
    monkeypatch.delenv("MGX_INGEST_CONCURRENCY", raising=False)
    assert max_workers("MGX_INGEST_CONCURRENCY", 3) == 3
    monkeypatch.setenv("MGX_INGEST_CONCURRENCY", "2")
    assert max_workers("MGX_INGEST_CONCURRENCY", 3) == 2

    monkeypatch.setenv("MGX_CONCURRENCY", "8")
    active, peak = [0], [0]
    lock = threading.Lock()

    def work(_):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        with lock:
            active[0] -= 1

    thread_map(work, range(8), workers=2)
    assert peak[0] == 2
