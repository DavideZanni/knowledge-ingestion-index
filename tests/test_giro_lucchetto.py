"""Il lucchetto del giro e il giro interrotto."""

import json
import threading
from datetime import UTC, datetime, timedelta

import pytest
from fakes import giro

from ingestion import batch
from ingestion.lock import RunLock, RunLocked

KEY = "state/civil/run.lock"
NOW = datetime(2030, 1, 7, 6, tzinfo=UTC)


class Clock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


def lock(store, clock=None, run_id="r1", **options) -> RunLock:
    return RunLock(store, KEY, run_id, clock or Clock(), timedelta(hours=24), **options)


def held(store) -> dict:
    return json.loads(store.objects[KEY])


def test_two_runs_started_in_the_same_second():
    store = giro.Store()
    first, second = lock(store), lock(store)  # stesso nome di giro
    first.acquire()
    with pytest.raises(RunLocked):
        second.acquire()
    second.release()
    assert "released" not in held(store)
    first.release()
    assert held(store)["released"] is True
    second.acquire()
    second.release()


def test_a_dead_run_blocks_for_half_an_hour_only():
    store, clock = giro.Store(), Clock()
    lock(store, clock).acquire()
    clock.now += timedelta(minutes=29)
    with pytest.raises(RunLocked):
        lock(store, clock).acquire()
    clock.now += timedelta(minutes=1)
    lock(store, clock).acquire()


def test_a_lock_of_the_version_before_lasts_a_day():
    store, clock = giro.Store(), Clock()
    store.put(KEY, json.dumps({"run_id": "r0", "started_at": NOW.isoformat()}).encode())
    clock.now += timedelta(hours=23)
    with pytest.raises(RunLocked):
        lock(store, clock).acquire()
    clock.now += timedelta(hours=1)
    lock(store, clock).acquire()


def test_the_beat_keeps_the_lock_and_sees_when_it_is_lost():
    store, clock = giro.Store(), Clock()
    mine = lock(store, clock, beat=timedelta(milliseconds=10))
    mine.acquire()
    clock.now += timedelta(minutes=20)
    assert _soon(lambda: held(store)["beat_at"] == clock.now.isoformat())
    store.put(KEY, json.dumps({"run_id": "r2", "token": "altro"}).encode())
    assert _soon(lambda: mine.lost)
    mine.release()
    assert held(store) == {"run_id": "r2", "token": "altro"}


def _soon(condition) -> bool:
    waiting = threading.Event()
    for _ in range(300):
        if condition():
            return True
        waiting.wait(0.01)
    return False


class LostAnswer(giro.Store):
    """S3 scrive il lucchetto ma la risposta non arriva."""

    def put_if_absent(self, key, data):
        super().put_if_absent(key, data)
        raise ConnectionError


def test_a_lost_answer_does_not_lock_the_run_out():
    store = LostAnswer()
    mine = lock(store)
    mine.acquire()
    mine.release()
    assert held(store)["released"] is True


class Stopping(giro.Source):
    """Il segnale di stop arriva mentre si legge il documento `stop_at`."""

    stop_at = ""

    def read(self, key, **options):
        if key.endswith(self.stop_at):
            raise KeyboardInterrupt
        return super().read(key, **options)


def test_a_stopped_run_leaves_a_report_and_keeps_its_work():
    source, store = Stopping(giro.manuals(4)), giro.Store()
    source.stop_at = sorted(source.files)[2]
    with pytest.raises(KeyboardInterrupt):
        batch.run(giro.config(), giro.factory(source, store), run_id="r1")
    report = json.loads(store.objects["reports/civil/runs/r1/report.json"])
    assert report["stopped"] == "interrupted"
    assert report["knowledge"]["status"] == "skipped_interrupted"
    assert "knowledge/civil/current.json" not in store.objects
    assert held(store)["released"] is True
    source.stop_at = "nessuno"
    again = batch.run(giro.config(), giro.factory(source, store), run_id="r2")
    assert again.complete and again.counts["skipped"] == 2


def test_a_run_that_lost_the_lock_does_not_publish():
    store = giro.Store()

    class Stealing(giro.Source):
        def read(self, key, **options):
            store.put(KEY, json.dumps({"run_id": "r9", "token": "altro"}).encode())
            return super().read(key, **options)

    report = batch.run(giro.config(), giro.factory(Stealing(giro.manuals(2)), store),
                       run_id="r1")
    assert report.knowledge == {"status": "skipped_lock_lost"} and not report.complete
    assert held(store)["run_id"] == "r9"
