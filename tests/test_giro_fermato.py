"""Il comando `run` di giorno: come finisce se è fermato a mano o se un altro giro lavora."""

import json
import signal
from datetime import UTC, datetime

import pytest
from fakes import giro

from ingestion import batch, cli

ENV = {"INGESTION_MODEL_ID": giro.MODEL, "INGESTION_CROSS_MODEL_ID": giro.MODEL,
       "INGESTION_MODEL_REGION": "eu-south-1", "INGESTION_SOURCE_PREFIXES": batch.CIVIL_PREFIX}


def command(store: giro.Store) -> int:
    return cli.main(["run", "--program", "civil"], environ=ENV,
                    run_factory=lambda _env: giro.factory(giro.Source(giro.manuals(1)), store))


def test_a_stop_by_hand_leaves_the_command_as_before(monkeypatch):
    def stopped(*_args, **_options):
        raise KeyboardInterrupt

    monkeypatch.setattr(batch, "run", stopped)
    with pytest.raises(KeyboardInterrupt):
        command(giro.Store())


def test_another_run_in_progress_is_an_incomplete_run(capsys):
    store = giro.Store()
    store.put("state/civil/run.lock", json.dumps(
        {"run_id": "x", "started_at": datetime.now(UTC).isoformat()}).encode())
    assert command(store) == cli.EXIT_INCOMPLETE
    assert "in progress" in capsys.readouterr().err


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGINT])
def test_a_signal_frees_the_lock_and_the_next_run_goes_on(number):
    source, store = Signalled(giro.manuals(4)), giro.Store()
    source.stop = (sorted(source.files)[2], number)
    before = signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT)
    with pytest.raises(KeyboardInterrupt):
        batch.run(giro.config(), giro.factory(source, store), run_id="r1")
    assert (signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT)) == before
    assert json.loads(store.objects["state/civil/run.lock"])["released"] is True
    assert "il giro è stato fermato" in store.objects["reports/civil/runs/r1/report.md"].decode()
    assert "knowledge/civil/current.json" not in store.objects
    source.stop = None
    again = batch.run(giro.config(), giro.factory(source, store), run_id="r2")
    assert again.counts["skipped"] == 2 and again.knowledge["status"] == "published"


class Signalled(giro.Source):
    """Il segnale arriva mentre si legge il documento indicato in `stop`."""

    stop: tuple[str, signal.Signals] | None = None

    def read(self, key, **options):
        if self.stop is not None and key == self.stop[0]:
            signal.raise_signal(self.stop[1])
        return super().read(key, **options)
