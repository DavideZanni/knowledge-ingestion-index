"""Tornare a una versione di prima dell'indice, e restarci finché lo dice una persona."""

import io
import json

import pytest
from fakes import giro
from knowledge.test_indice_finto import civil, ej200

from ingestion import batch, cli
from ingestion.knowledge.build import files_fingerprint
from ingestion.knowledge.publish import COUNTS
from ingestion.knowledge.restore import _counts

ROOT = "knowledge/civil"


@pytest.fixture
def world(monkeypatch):
    ids = iter(f"r{i}" for i in range(1, 9))
    monkeypatch.setattr(batch, "new_run_id", lambda _now: next(ids))
    store, source = giro.Store(), giro.Source(giro.manuals(3))
    env = {"INGESTION_SOURCE_PREFIXES": batch.CIVIL_PREFIX, "INGESTION_MODEL_ID": giro.MODEL,
           "INGESTION_CROSS_MODEL_ID": giro.MODEL, "INGESTION_MODEL_REGION": "eu-south-1"}

    def command(*options: str) -> tuple[int, dict]:
        out = io.StringIO()
        code = cli.main([*options, "--program", "civil"], environ=env, stdout=out,
                        run_factory=lambda _env: giro.factory(source, store))
        return code, json.loads(out.getvalue() or "{}")

    def run() -> str:
        return batch.run(giro.config(), giro.factory(source, store)).knowledge["status"]

    def more(name: str) -> None:
        source.files[f"{batch.CIVIL_PREFIX}SPM_{name}_ch1.pdf"] = giro.pdf(name)

    return store, command, run, more


def pointer(store) -> dict:
    return json.loads(store.objects[f"{ROOT}/current.json"])


def test_back_to_the_first_version_and_forward_again(world):
    store, command, run, more = world
    assert run() == "published"
    first = pointer(store)
    more("NUOVO")
    assert run() == "published" and pointer(store)["documents"] == 4
    written = len(store.puts)
    code, shown = command("index", "--to", "r1")
    assert code == 1 and not shown["changed"] and len(store.puts) == written  # solo una prova
    code, shown = command("index", "--to", "r1", "--yes")
    assert code == 0 and shown["changed"] and shown["held"] and shown["version"] == "r1"
    now = pointer(store)
    assert {**now, "history": first["history"]} == first and now["history"] == ["r1", "r2"]
    more("ALTRO")
    assert run() == "held" and pointer(store) == now  # il giro non lo rimette avanti
    assert "resta quella finché non si toglie il fermo" in store.objects[
        "reports/civil/ultimo.md"].decode()
    page = "reports/civil/indice.md"  # la pagina torna quella della versione in uso
    assert store.objects[page] == store.objects["reports/civil/runs/r1/knowledge.md"]
    assert command("index", "--release", "--yes")[1]["held"] is False
    assert run() == "published" and pointer(store)["documents"] == 5


def test_a_version_that_is_not_whole_is_refused(world, capsys):
    store, command, run, more = world
    run()
    more("NUOVO")
    run()
    before = pointer(store)
    assert command("index", "--to", "r9", "--yes")[0] == 1
    assert "version_unknown" in capsys.readouterr().err
    page = next(key for key in store.objects if key.startswith(f"{ROOT}/v/r1/documents/"))
    store.objects[page] += b"altro"
    assert command("index", "--to", "r1", "--yes")[0] == 1
    assert "version_changed" in capsys.readouterr().err
    del store.objects[page]
    assert command("index", "--to", "r1", "--yes")[0] == 1
    assert "version_changed" in capsys.readouterr().err
    assert pointer(store) == before and f"{ROOT}/hold.json" not in store.objects


def test_the_consent_to_a_drop_is_written_for_the_version_in_use(world):
    store, command, run, _more = world
    run()
    assert command("index", "--accept-drop")[0] == 1
    assert f"{ROOT}/accept_drop.json" not in store.objects
    assert command("index", "--accept-drop", "--yes")[0] == 0
    assert json.loads(store.objects[f"{ROOT}/accept_drop.json"])["version"] == "r1"


def test_without_options_it_only_shows_the_index(world):
    store, command, run, _more = world
    assert command("index")[0] == 1  # non c'è ancora
    run()
    written = len(store.puts)
    code, shown = command("index")
    assert code == 0 and shown["version"] == "r1" and not shown["changed"]
    assert len(store.puts) == written


def test_the_counts_of_a_version_are_those_it_was_published_with():
    for index in (civil(), ej200()):
        assert files_fingerprint(index.files) == index.fingerprint
        assert _counts(index.program, index.files) == {n: getattr(index, n) for n in COUNTS}
