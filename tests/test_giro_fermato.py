"""Il comando `run` di giorno: come finisce se è fermato a mano o se un altro giro lavora."""

import json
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
