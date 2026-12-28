"""Il rapporto dice subito com'è andata, in parole semplici."""

import json
from dataclasses import replace

from fakes import giro

from ingestion import batch
from ingestion.llm import ModelClient, ModelMessage, ModelRequest, ModelSettings, ModelText
from ingestion.models import Program

REPORTS = "reports/ej200"


class PaidModel(giro.Model):
    cost_usd = 0.0

    def call_json(self, request, schema):
        self.cost_usd += 0.5
        return super().call_json(request, schema)


def run(source, store, model, name, **config) -> tuple[batch.RunReport, str]:
    report = batch.run(giro.ej200_config(**config),
                       giro.factory(source, store, giro.model_backend(model)), run_id=name)
    page = store.objects[f"{REPORTS}/ultimo.md"].decode()
    assert page == store.objects[f"{REPORTS}/runs/{name}/report.md"].decode()
    return report, page


def test_new_done_again_ready_and_removed_documents():
    source, store, model = giro.Source(giro.repairs(5)), giro.Store(), PaidModel()
    report, page = run(source, store, model, "r1")
    row = next(line for line in page.splitlines() if line.startswith("| RN |"))
    assert row.startswith("| RN | 5 | 5 | 0 | 0 |") and row.endswith("| 2.50 |")
    assert not report.removed
    changed = giro.repairs(1, "seconda stesura")
    gone = f"{giro.RN_FOLDER}RN_004.pdf"
    source.files.update(changed)
    del source.files[gone]
    report, page = run(source, store, model, "r2")
    assert "| RN | 4 | 0 | 1 | 3 |" in page and report.removed == (gone,)
    assert "Non ci sono più nella cartella (1)" in page


def _report(**changes) -> batch.RunReport:
    base = batch.RunReport(
        run_id="r1", program=Program.civil, started_at="2030-01-07T06:00:00+00:00",
        finished_at="2030-01-07T08:05:00+00:00", listing_complete=True,
        outcomes=[batch.DocumentOutcome("a.pdf", "RM", "complete", "complete", "ok")],
        knowledge={"status": "published"})
    return replace(base, **changes)


def test_the_first_line_says_how_it_went():
    page = batch.render_report(_report())
    assert page.splitlines()[2] == "**Tutto a posto.**" and "| 2 h 5 min |" in page
    bad = batch.DocumentOutcome("b.pdf", "RM", "complete", "complete", "ok", kept=True,
                                reasons=("model_unavailable", "motivo_nuovo"))
    page = batch.render_report(_report(outcomes=[bad], knowledge={"status": "failed"}))
    assert page.splitlines()[2] == (
        "**Da guardare: l'indice non è stato aggiornato (il programma si è fermato mentre lo "
        "preparava); 1 documento, di cui 1 con "
        "ancora il risultato di prima.**")
    assert "### Il servizio di lettura non era disponibile (1)" in page
    assert "**Che cosa fare:** Nessuna azione" in page
    assert "| b.pdf | resta in uso il risultato di prima; motivo_nuovo |" in page
    assert "tetto di spesa" in batch.headline(_report(stopped="spend_cap"))


def test_a_stopped_run_writes_the_page_too():
    source, store, model = giro.Source(giro.repairs(3)), giro.Store(), giro.Model()
    model.cap_after = 1
    report, page = run(source, store, model, "r1")
    assert "Da guardare: è stato raggiunto il tetto di spesa" in page and not report.complete


def test_the_client_counts_what_it_spends(tmp_path):
    class Runtime:
        def converse(self, **_kwargs):
            return {"stopReason": "end_turn", "usage": {"inputTokens": 1000, "outputTokens": 100},
                    "output": {"message": {"content": [{"text": "sì"}]}}}

    client = ModelClient(Runtime(), ModelSettings(model_id=giro.MODEL))
    request = ModelRequest(system="", purpose="x", messages=[
        ModelMessage(role="user", blocks=[ModelText(text="ciao")])])
    client.call_text(request)
    once = client.cost_usd
    client.call_text(request)
    assert 0 < once and client.cost_usd == 2 * once


def test_the_list_of_documents_is_never_a_reason_to_stop():
    source, store = giro.Source(giro.repairs(2)), giro.Store()
    store.put("state/ej200/documents.json", b"rotto")
    report, _page = run(source, store, giro.Model(), "r1")
    assert report.removed == () and report.complete
    assert json.loads(store.objects["state/ej200/documents.json"]) == sorted(source.files)
