"""Dopo un giro bastano poche pagine, sempre con lo stesso nome, per capire che cosa c'è."""

import io
import json

from fakes import giro

from ingestion import batch, cli
from ingestion.document_card import DocumentCard
from ingestion.models import Program
from ingestion.run_pages import documents_page
from ingestion.run_summary import render_report, short_names, when

EJ200 = "reports/ej200/"
RN = "file_ingestion/ej200/rn/"


def _run(source, store, name="r1", **config) -> batch.RunReport:
    return batch.run(giro.ej200_config(**config),
                     giro.factory(source, store, giro.model_backend(giro.Model())), run_id=name)


def _page(store, name: str) -> str:
    return store.objects[name].decode()


def test_the_pages_of_a_run_say_what_there_is_and_what_to_do():
    files = {**giro.repairs(2), f"{giro.RN_FOLDER}RN_rotta.pdf": b"%PDF rotto",
             f"{giro.RN_FOLDER}RN_copia.pdf": giro.repairs(1)[f"{giro.RN_FOLDER}RN_000.pdf"]}
    source, store = giro.Source(files), giro.Store()
    _run(source, store)
    documents = _page(store, f"{EJ200}documenti.md")
    assert "| ✅ | RN-1000 | 01 | 1 | RN_000 |  |" in documents
    assert "| ⛔ | — | — | — | RN_rotta | non letto: il perché è in `ultimo.md` |" in documents
    assert "| RN | 3 | 2 | 0 | 1 |" in documents and "Cartella: `file_ingestion/ej200/rn/`" in (
        documents)
    assert "## File non usati (1)" in documents and "è uguale a RN_" in documents
    last = _page(store, f"{EJ200}ultimo.md")
    assert "### Il PDF non si apre: è danneggiato, cifrato o vuoto (1)" in last
    assert "ricaricane una copia integra" in last and "markdown_error" not in last
    assert "| Documenti | 2 |" in _page(store, f"{EJ200}indice.md")
    assert "documenti.md" in _page(store, "LEGGIMI.md")


def test_a_run_of_some_types_or_without_changes_keeps_the_whole_list():
    source, store = giro.Source(giro.repairs(2)), giro.Store()
    _run(source, store)
    before = _page(store, f"{EJ200}documenti.md")
    _run(source, store, "r2")
    after = _page(store, f"{EJ200}documenti.md")
    assert [x for x in after.splitlines() if x[:1] == "|"] == [
        x for x in before.splitlines() if x[:1] == "|"]


def test_a_stopped_run_or_a_blocked_index_leaves_the_pages_of_before(monkeypatch):
    source, store = giro.Source(giro.repairs(8)), giro.Store()
    _run(source, store)
    before = {name: store.objects[EJ200 + name] for name in ("documenti.md", "indice.md")}
    source.files = giro.repairs(2)
    assert _run(source, store, "r2").knowledge["status"] == "drop_blocked"
    assert store.objects[f"{EJ200}indice.md"] == before["indice.md"]
    assert "troppe voci in meno" in _page(store, f"{EJ200}ultimo.md")
    documents = store.objects[f"{EJ200}documenti.md"]

    def stop(*_args):
        raise KeyboardInterrupt

    monkeypatch.setattr(batch.Run, "execute", stop)
    try:
        _run(source, store, "r3")
    except KeyboardInterrupt:
        pass
    assert store.objects[f"{EJ200}documenti.md"] == documents


def test_a_page_that_cannot_be_written_does_not_stop_the_run():
    class Store(giro.Store):
        def put(self, key, data):
            if key.endswith("documenti.md"):
                raise OSError("no")
            return super().put(key, data)

    assert _run(giro.Source(giro.repairs(1)), Store()).complete


def test_problems_are_put_together_and_notes_are_not_problems():
    def bad(name: str, *reasons: str) -> batch.DocumentOutcome:
        return batch.DocumentOutcome(f"base/a/{name}", "RN", "complete", "incomplete",
                                     "needs_review", reasons=reasons, bundle=f"{RN}{name}")

    note = "Pagina 1: scansione: letta dal modello e confermata da una seconda lettura."
    unread = "non lette, o lette senza conferma: il testo può mancare o essere sbagliato."
    report = batch.RunReport(
        "r1", Program.ej200, "2030-01-07T06:00:00+00:00", "2030-01-07T06:01:00+00:00", True,
        [bad("uno", note, f"Pagine 3–5: {unread}"), bad("due", f"Pagina 9: {unread}"),
         bad("tre", "numbering_gaps"), bad("quat|tro", note)])
    page = render_report(report)
    first = page.index("### Pagine non lette, o lette senza conferma")
    assert "sbagliato (2)" in page[first:] and "| a/uno |" not in page
    assert "| uno | pagine 3–5 |" in page and "| due | pagina 9 |" in page
    assert first < page.index("### La numerazione") and "seconda lettura" not in page
    assert "### Il risultato va controllato (1)" in page and "| quat\\|tro |" in page
    card = DocumentCard("RN", "RN-1", "02", "Revisione", "needs_review", 9, doubtful=(9,))
    listed = documents_page(report, {f"{RN}due": card})
    assert "| ⚠️ | RN-1 | 02 | 9 | due | da controllare: pagina 9 |" in listed


def test_dates_and_names_are_short():
    assert when("2030-01-07T06:05:00+00:00") == "07-01-2030 alle 06:05 (UTC)"
    assert when("r1") == "r1"
    assert short_names(["a/b/x.pdf"]) == {"a/b/x.pdf": "x.pdf"}
    assert short_names(["a/b/x.pdf", "a/c/x.pdf"]) == {"a/b/x.pdf": "b/x.pdf",
                                                      "a/c/x.pdf": "c/x.pdf"}
    assert short_names([]) == {}


def test_old_documents_get_the_new_shape_without_the_model():
    source, store = giro.Source(giro.repairs(3)), giro.Store()
    _run(source, store)
    good = {key: data for key, data in store.objects.items() if key.startswith("file_ingestion/")}
    for number in (0, 1):
        store.objects[f"{RN}RN_00{number}/RN_00{number}.md"] = b"# vecchio"
    source.files[f"{giro.RN_FOLDER}RN_002.pdf"] = giro.pdf("cambiato")
    model = giro.Model()
    env = {"INGESTION_SOURCE_PREFIXES": giro.RN_FOLDER, "INGESTION_MODEL_ID": giro.MODEL,
           "INGESTION_CROSS_MODEL_ID": giro.MODEL, "INGESTION_MODEL_REGION": "eu-south-1",
           "INGESTION_RUN_WORKERS": "2"}

    def command(*options: str) -> dict:
        out = io.StringIO()
        code = cli.main(["markdown", "--program", "ej200", *options], environ=env, stdout=out,
                        run_factory=lambda _env: giro.factory(source, store,
                                                              giro.model_backend(model)))
        return {"code": code, **json.loads(out.getvalue() or "{}")}

    written = len(store.puts)
    shown = command()
    assert (shown["ready"], shown["untouched"], shown["written"]) == (2, 1, 0)
    assert len(store.puts) == written  # senza --yes conta e basta
    shown = command("--yes")
    assert shown["code"] == 0 and shown["written"] == 2 and model.calls == 0
    assert {k: v for k, v in store.objects.items() if k.startswith("file_ingestion/")} == good
    assert command("--yes")["same"] == 2
