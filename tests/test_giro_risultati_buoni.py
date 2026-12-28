"""Un guasto non toglie mai il risultato buono di prima."""

import json

import pytest
from fakes import giro

from ingestion import batch

CATALOG = "knowledge/ej200/v/{}/{}.json"


class Runs:
    """Più giri sugli stessi documenti: 12 RN, un modello finto."""

    def __init__(self, count: int = 12) -> None:
        self.source, self.store = giro.Source(giro.repairs(count)), giro.Store()
        self.model, self.number = giro.Model(), 0

    def run(self, **config) -> batch.RunReport:
        self.number += 1
        return batch.run(giro.ej200_config(**config),
                         giro.factory(self.source, self.store, giro.model_backend(self.model)),
                         run_id=f"r{self.number}")

    def change(self, *numbers: int) -> None:
        new = giro.repairs(12, "seconda stesura")
        self.source.files.update({key: new[key] for key in
                                  (f"{giro.RN_FOLDER}RN_{n:03d}.pdf" for n in numbers)})

    def index(self, name: str = "catalog"):
        version = json.loads(self.store.objects["knowledge/ej200/current.json"])["version"]
        return json.loads(self.store.objects[CATALOG.format(version, name)])


@pytest.fixture
def runs() -> Runs:
    runs = Runs()
    first = runs.run()
    assert first.complete and first.knowledge["documents"] == 12
    return runs


def test_a_silent_model_does_not_replace_a_good_document(runs):
    runs.change(3)
    runs.model.down = True
    report = runs.run()
    outcome = giro.by_name(report)["RN_003.pdf"]
    assert outcome.kept and outcome.json == "complete" and outcome.status != "blocked"
    assert not report.complete and report.counts["kept"] == 1
    # L'indice resta intero e dice che per la RN 3 si usa il file di prima.
    assert len(runs.index()) == 12
    assert [(row["code"], row["reasons"]) for row in runs.index("uncertainty")["catalog"]] == [
        ("RN-1003", ["edizione_precedente_per_blocco"])]
    # Il modello torna: la RN 3 si rifà e l'avviso sparisce.
    runs.model.down = False
    assert runs.run().complete
    assert runs.index("uncertainty")["catalog"] == []


def test_a_silent_model_is_tried_at_every_run(runs):
    runs.change(3)
    runs.model.down = True
    for _ in range(5):
        assert giro.by_name(runs.run())["RN_003.pdf"].skipped is None


def test_a_document_that_always_fails_is_left_after_three_runs(runs):
    runs.change(3)
    runs.model.refuse = True
    calls = []
    for _ in range(5):
        before = runs.model.calls
        report = runs.run()
        calls.append(runs.model.calls - before)
    assert calls == [1, 1, 1, 0, 0]
    outcome = giro.by_name(report)["RN_003.pdf"]
    assert outcome.skipped == "failed_before" and outcome.old_edition
    assert len(runs.index()) == 12 and len(runs.index("uncertainty")["catalog"]) == 1
    runs.model.refuse = False
    runs.source.files.update(giro.repairs(4, "terza stesura"))
    assert giro.by_name(runs.run())["RN_003.pdf"].skipped is None


def test_a_new_document_that_always_fails_is_left_too():
    runs = Runs(2)
    runs.source.files[f"{giro.RN_FOLDER}RN_ROTTA.pdf"] = b"non e un pdf"
    assert [giro.by_name(runs.run())["RN_ROTTA.pdf"].skipped for _ in range(4)] == [
        None, None, None, "failed_before"]


def test_the_spend_cap_stops_the_run_without_writing(runs):
    runs.change(3, 4, 5, 6)
    runs.model.cap_after = runs.model.calls + 2
    report = runs.run()
    names = giro.by_name(report)
    assert report.stopped == "spend_cap" and not report.complete
    assert [names[f"RN_{n:03d}.pdf"].skipped for n in (3, 4, 5, 6)] == [
        None, None, "spend_cap", "spend_cap"]
    assert len(runs.index()) == 12 and report.knowledge["status"] == "published"
    runs.model.cap_after, runs.model.cap_reached = None, False
    assert runs.run().complete


def test_an_unreadable_source_keeps_the_document_in_the_index(runs):
    runs.change(3)
    runs.source.fail = {f"{giro.RN_FOLDER}RN_003.pdf"}
    report = runs.run()
    assert giro.by_name(report)["RN_003.pdf"].kept and not report.complete
    assert report.knowledge["documents"] == 12


def test_another_model_does_not_lose_the_good_results(runs):
    runs.model.down = True
    report = runs.run(model_id="eu.anthropic.claude-haiku-5-5")
    assert report.counts["kept"] == 12 and len(runs.index()) == 12
    # Stesso file: non è un'edizione vecchia.
    assert runs.index("uncertainty")["catalog"] == []


def test_an_unreadable_note_keeps_the_index_as_it_is(runs):
    runs.change(3)
    runs.store.fail_get = {"file_ingestion/ej200/rn/RN_005/RN_005.source.json"}
    report = runs.run()
    assert report.knowledge["status"] == "skipped_notes_unreadable" and not report.complete
    assert len(runs.index()) == 12
