"""SP, TM, DR, RDR, RN and RI JSON through the model backend (fake client, no network)."""

import json

import pytest
from esperimenti.fixtures.pdf_builder import make_pdf
from extractors.test_rdr import (
    PAGE1,
    PAGE2,
    RDR_NO,
    START,
    good_output,
    plain_page,
    scan_page,
    two_page_rdr,
)
from integrazione import local_folder_ingestion as local
from integrazione.test_file_ingestion_store import put, setup

from ingestion.extractors.dr import _ModelDr, _ModelHeader, _ModelRow
from ingestion.extractors.sp import SpPageOutput, SpRowOutput
from ingestion.extractors.tm import TmPageOutput, TmPlateOutput
from ingestion.llm import ModelImage, ModelResult, ModelSettings, ModelText, ModelUsage
from ingestion.models import DocType, DrDoc, RdrExtraction, SpExtraction, TmExtraction

SP_NAME = "schede processo/SP_Tabella_Correlazione_Schede_FPI_ed1_20260101.pdf"


class FakeClient:
    def __init__(self, visual_pages=None) -> None:
        self.calls = 0
        self.visual_pages = list(visual_pages or [])
        self.requests = []

    def call_json(self, request, schema):
        self.calls += 1
        self.requests.append(request)
        if "lines" in schema.model_fields:  # visual page reading, scripted page by page
            if not self.visual_pages:
                raise AssertionError("unexpected visual reading")
            value = schema(lines=self.visual_pages.pop(0), tables=[], header_footer=[],
                           deleted_text=[])
            return ModelResult(value=value,
                               usage=ModelUsage(input_tokens=1, output_tokens=1, calls=1))
        if "plates" in schema.model_fields:
            value = TmPageOutput(plates=[TmPlateOutput(
                plate="P-1", functions=["f1"], cancelled=False, table_index=None, row=None)])
        elif "rdr_no" in schema.model_fields:
            value = schema(**good_output())
        elif "page_role" in schema.model_fields:  # RN/RI page reading
            value = schema(page_role="content", document_code=None, document_type=None,
                           issue=None, title=None, issuer=None, part_numbers=[],
                           handwriting_present=False, illegible_count=0,
                           markdown="Keep this note on the page.")
        elif "header" in schema.model_fields:
            value = _ModelDr(header=_ModelHeader(part="P-1"), rows=[_ModelRow(
                condition_quote="Keep this note on the page.", decision="repair",
                decision_quote="Keep this note on the page.", page_number=1)])
        elif "rows" in schema.model_fields:
            value = SpPageOutput(rows=[SpRowOutput(
                scheda="S-001", trattamento="T-alpha", genx="G-1", leap="L-1", cancelled=False,
                table_index=None, row=None)], edition=None)
        else:  # visual page reading: never expected here
            raise AssertionError("unexpected visual reading")
        return ModelResult(value=value,
                           usage=ModelUsage(input_tokens=1, output_tokens=1, calls=1))


def _pdf(first_line: str) -> bytes:
    from fixtures.sintetici.pdf.builder import Page, Run, make_pdf

    filler = ("Keep this note on the page. " * 3).strip()
    return make_pdf([Page(runs=[
        Run(72, 700, 10, first_line),
        *(Run(72, 680 - 20 * i, 10, f"{filler} {i}") for i in range(12))])])


def sp_pdf() -> bytes:
    return _pdf("S-001 T-alpha G-1 L-1")


def tm_pdf() -> bytes:
    return _pdf("P-1 f1")


def backend(client):
    return local.ModelBackend(client, ModelSettings(model_id="eu.anthropic.claude-sonnet-5-5"))


def test_sp_gets_json_and_markdown_with_the_model_backend(tmp_path, monkeypatch):
    corpus, store = setup(tmp_path, monkeypatch)
    put(corpus, SP_NAME, sp_pdf())
    client = FakeClient()
    document = local.discover_documents(corpus)[0]
    artifacts = local.process_document(document, local.model_handlers(backend(client)))
    assert client.calls >= 1
    assert isinstance(artifacts.record.extraction, SpExtraction)
    assert artifacts.record.extraction.rows_total == 1
    assert artifacts.unavailable == ()
    assert "Keep this note on the page" in local.render_document_markdown(artifacts.markdown)


def test_offline_handlers_never_call_the_model_for_sp(tmp_path, monkeypatch):
    corpus, store = setup(tmp_path, monkeypatch)
    put(corpus, SP_NAME, sp_pdf())
    document = local.discover_documents(corpus)[0]
    artifacts = local.process_document(document, local.offline_handlers())
    assert artifacts.record is None and artifacts.unavailable == ("json",)


def test_cli_dry_run_estimates_the_cost_and_writes_nothing(tmp_path, monkeypatch, capsys):
    from integrazione import ingest_folder

    corpus, store = setup(tmp_path, monkeypatch)
    put(corpus, SP_NAME, sp_pdf())
    code = ingest_folder.main([str(corpus), "--model", "dry-run", "--store", str(store)])
    out = capsys.readouterr().out
    assert code == 0 and "max_cost_usd=" in out and "nothing written" in out
    assert not store.exists() and not (tmp_path / "results").exists()


def test_offline_result_is_redone_once_with_the_model_then_skipped(tmp_path, monkeypatch):
    corpus, store = setup(tmp_path, monkeypatch)
    put(corpus, SP_NAME, sp_pdf())
    models = {DocType.SP: "eu.anthropic.claude-sonnet-5-5"}
    folder = store / "sp" / "SP_Tabella_Correlazione_Schede_FPI_ed1_20260101"
    local.run_local_folder(corpus, local.offline_handlers(), store_dir=store)
    assert not list(folder.glob("*.json.*")) and not (folder / (folder.name + ".json")).exists()

    client = FakeClient()
    handlers = local.model_handlers(backend(client))
    report = local.run_local_folder(corpus, handlers, store_dir=store, model_ids=models)
    assert report.outcomes[0].skipped is None and client.calls >= 1
    assert (folder / (folder.name + ".json")).is_file()

    calls = client.calls
    report = local.run_local_folder(corpus, handlers, store_dir=store, model_ids=models)
    assert report.outcomes[0].skipped == "unchanged" and client.calls == calls

    # An offline run never discards the JSON obtained with the model.
    report = local.run_local_folder(corpus, local.offline_handlers(), store_dir=store)
    assert report.outcomes[0].skipped == "unchanged"
    assert (folder / (folder.name + ".json")).is_file()


def test_tm_gets_json_and_markdown_with_the_model_backend(tmp_path, monkeypatch):
    corpus, store = setup(tmp_path, monkeypatch)
    put(corpus, "targhe macchina/TM_TARGHE_MACCHINA_20260101.pdf", tm_pdf())
    client = FakeClient()
    document = local.discover_documents(corpus)[0]
    artifacts = local.process_document(document, local.model_handlers(backend(client)))
    assert client.calls == 1
    assert isinstance(artifacts.record.extraction, TmExtraction)
    assert artifacts.record.extraction.rows_total == 1
    assert "Keep this note on the page" in local.render_document_markdown(artifacts.markdown)


def test_dr_pdf_gets_json_and_markdown_but_the_procedure_stays_offline(tmp_path, monkeypatch):
    corpus, store = setup(tmp_path, monkeypatch)
    put(corpus, "DR/DR_99001_rev1.pdf", _pdf("DR 99001"))
    client = FakeClient()
    document = local.discover_documents(corpus)[0]
    artifacts = local.process_document(document, local.model_handlers(backend(client)))
    assert client.calls == 1
    assert isinstance(artifacts.record.extraction, DrDoc)
    assert len(artifacts.record.extraction.recommendations) == 1
    assert "Keep this note on the page" in local.render_document_markdown(artifacts.markdown)
    assert DocType.DR_PROC not in local.MODEL_EXTRACTORS


def test_rdr_gets_json_and_markdown_with_the_model_backend(tmp_path, monkeypatch):
    corpus, store = setup(tmp_path, monkeypatch)
    put(corpus, "EJ200/RDR - X/item.pdf", two_page_rdr())
    client = FakeClient()
    document = local.discover_documents(corpus)[0]
    artifacts = local.process_document(document, local.model_handlers(backend(client)))
    assert client.calls == 1
    assert isinstance(artifacts.record.extraction, RdrExtraction)
    assert artifacts.record.extraction.rdr_no == RDR_NO
    assert artifacts.unavailable == ()
    assert "Zeta kappa lambda mu nu xi omicron pi" in local.render_document_markdown(
        artifacts.markdown)


def test_rdr_without_decision_pages_is_kept_without_calling_the_model(tmp_path, monkeypatch):
    corpus, store = setup(tmp_path, monkeypatch)
    put(corpus, "EJ200/RDR - X/item.pdf", make_pdf([plain_page()]))
    client = FakeClient()
    document = local.discover_documents(corpus)[0]
    artifacts = local.process_document(document, local.model_handlers(backend(client)))
    assert client.calls == 0 and artifacts.markdown is not None
    assert artifacts.record.extraction.decision_text is None


def test_scanned_rdr_is_read_visually_and_stays_in_review(tmp_path, monkeypatch):
    corpus, store = setup(tmp_path, monkeypatch)
    put(corpus, "EJ200/RDR - X/scan.pdf", make_pdf([scan_page(), scan_page()]))
    client = FakeClient(visual_pages=[
        ["Description of deviation", "Plain description line one two"],
        ["Decision of approval nominee", *PAGE1, *PAGE2]])
    document = local.discover_documents(corpus)[0]
    artifacts = local.process_document(document, local.model_handlers(backend(client)))
    extraction = artifacts.record.extraction
    assert client.calls == 3  # two pages read visually, one extraction call
    assert extraction.decision_pages == [2] and extraction.rdr_no == RDR_NO
    assert extraction.decision_text and extraction.decision_text.startswith(START)
    assert artifacts.record.status == "needs_review"
    assert "scan_reading" in {c.name for c in artifacts.record.checks}
    assert artifacts.unavailable == ()


def test_scanned_rdr_without_a_decision_title_makes_no_extraction_call(tmp_path, monkeypatch):
    corpus, store = setup(tmp_path, monkeypatch)
    put(corpus, "EJ200/RDR - X/scan.pdf", make_pdf([scan_page()]))
    client = FakeClient(visual_pages=[["Some other page", "without the section title"]])
    document = local.discover_documents(corpus)[0]
    artifacts = local.process_document(document, local.model_handlers(backend(client)))
    assert client.calls == 1
    assert artifacts.record.extraction.decision_text is None
    assert artifacts.record.status == "needs_review"


@pytest.mark.parametrize(("relative", "kind"), [("EJ200/RN/item.pdf", DocType.RN),
                                                 ("EJ200/EF/item.pdf", DocType.RI)])
def test_rn_and_ri_get_a_local_json_envelope_and_markdown(tmp_path, monkeypatch, relative, kind):
    corpus, store = setup(tmp_path, monkeypatch)
    put(corpus, relative, sp_pdf())
    client = FakeClient()
    models = {kind: backend(client).settings.model_id}
    report = local.run_local_folder(corpus, local.model_handlers(backend(client)),
                                    store_dir=store, model_ids=models)
    folder = store / kind.value.lower() / "item"
    assert client.calls == 1 and report.outcomes[0].json == "complete"
    envelope = json.loads((folder / "item.json").read_text(encoding="utf-8"))
    assert envelope["extraction"]["doc_type"] == kind.value
    assert envelope["status"] in {"ok", "needs_review", "blocked"}
    assert "Keep this note on the page" in (folder / "item.md").read_text(encoding="utf-8")


def test_tm_sends_the_page_image_with_the_text(tmp_path, monkeypatch):
    corpus, store = setup(tmp_path, monkeypatch)
    put(corpus, "targhe macchina/TM_TARGHE_MACCHINA_20260101.pdf", tm_pdf())
    client = FakeClient()
    document = local.discover_documents(corpus)[0]
    local.process_document(document, local.model_handlers(backend(client)))
    blocks = client.requests[0].messages[0].blocks
    assert any(isinstance(b, ModelImage) for b in blocks)
    assert any(isinstance(b, ModelText) for b in blocks)


def test_model_tag_changes_only_for_types_whose_prompt_changed():
    b = backend(FakeClient())
    model = b.settings.model_id
    assert local.model_tag(DocType.RDR, b) == local.model_tag(DocType.RN, b) == model
    for kind in (DocType.SP, DocType.TM, DocType.DR):
        assert local.model_tag(kind, b).startswith(model + "+")
    assert "+img" in local.model_tag(DocType.TM, b)


def test_documents_stored_with_an_older_prompt_are_redone_once(tmp_path, monkeypatch):
    corpus, store = setup(tmp_path, monkeypatch)
    put(corpus, SP_NAME, sp_pdf())
    client = FakeClient()
    handlers = local.model_handlers(backend(client))
    old = {DocType.SP: backend(client).settings.model_id}  # a note written by an older prompt
    local.run_local_folder(corpus, handlers, store_dir=store, model_ids=old)
    calls = client.calls
    new = {DocType.SP: local.model_tag(DocType.SP, backend(client))}
    redone = local.run_local_folder(corpus, handlers, store_dir=store, model_ids=new)
    assert redone.outcomes[0].skipped is None and client.calls > calls
    calls = client.calls
    skipped = local.run_local_folder(corpus, handlers, store_dir=store, model_ids=new)
    assert skipped.outcomes[0].skipped == "unchanged" and client.calls == calls


def test_offline_run_never_retries_a_blocked_model_record_but_a_model_run_does(
        tmp_path, monkeypatch):
    corpus, store = setup(tmp_path, monkeypatch)
    put(corpus, SP_NAME, sp_pdf())
    client = FakeClient()
    handlers = local.model_handlers(backend(client))
    tag = {DocType.SP: local.model_tag(DocType.SP, backend(client))}
    local.run_local_folder(corpus, handlers, store_dir=store, model_ids=tag)
    folder = store / "sp" / "SP_Tabella_Correlazione_Schede_FPI_ed1_20260101"
    record_path = folder / (folder.name + ".json")
    record = json.loads(record_path.read_text(encoding="utf-8"))
    record["status"] = "blocked"  # pages the model could not read
    record_path.write_text(json.dumps(record), encoding="utf-8")
    note_path = folder / (folder.name + ".source.json")
    note = json.loads(note_path.read_text(encoding="utf-8"))
    note["status"] = "blocked"
    note_path.write_text(json.dumps(note), encoding="utf-8")

    offline = local.run_local_folder(corpus, local.offline_handlers(), store_dir=store)
    assert offline.outcomes[0].skipped == "unchanged" and record_path.is_file()

    calls = client.calls
    again = local.run_local_folder(corpus, handlers, store_dir=store, model_ids=tag)
    assert again.outcomes[0].skipped is None and client.calls > calls


def test_unwired_types_stay_offline_with_the_model_backend(tmp_path, monkeypatch):
    corpus, store = setup(tmp_path, monkeypatch)
    put(corpus, "EJ200/RN/item.pdf", sp_pdf())
    client = FakeClient()
    document = local.discover_documents(corpus)[0]
    artifacts = local.process_document(document, local.offline_handlers())
    assert client.calls == 0 and artifacts.record is None
