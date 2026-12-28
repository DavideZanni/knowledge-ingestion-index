"""Un documento → artefatti (src/ingestion/documents.py): byte sintetici, client modello finto."""

import pytest
from extractors.test_rdr import RDR_NO, two_page_rdr
from fixtures.sintetici.pdf.builder import Page, Run, make_pdf
from integrazione.test_local_model_handlers import FakeClient, sp_pdf

from ingestion import documents
from ingestion.documents import (
    DocumentArtifacts,
    DocumentInput,
    ModelBackend,
    RepairRecord,
    artifact_statuses,
    bedrock_backend,
    build_artifacts,
    model_tag,
)
from ingestion.llm import ModelClient, ModelSettings
from ingestion.models import DocType, Program, RdrExtraction
from ingestion.verify.cross_read import PROMPT_VERSION as CROSS_PROMPT_VERSION

SONNET = "eu.anthropic.claude-sonnet-5-5"
HAIKU = "eu.anthropic.claude-haiku-5-5"
LANDING = "Manufacturing AI/landing_area/"


def native_pdf() -> bytes:
    return make_pdf([Page(runs=[
        Run(72, 700, 10, "Keep every warning and instruction on this page."),
        Run(72, 670, 10, "Value 001: 3.50 mm. Do not repair or translate values."),
    ])])


def doc(key: str, kind: DocType, data: bytes, program: Program = Program.civil) -> DocumentInput:
    return DocumentInput(key=key, name=key.rsplit("/", 1)[-1], doc_type=kind, program=program,
                         data=data)


def backend(client, **kwargs) -> ModelBackend:
    return ModelBackend(client, ModelSettings(model_id=SONNET), **kwargs)


def test_offline_record_carries_the_real_source_key():
    key = LANDING + "SPM_ABC1_ch1.pdf"
    artifacts = build_artifacts(doc(key, DocType.SPM, native_pdf()))
    assert isinstance(artifacts, DocumentArtifacts)
    assert artifacts.record is not None and artifacts.record.document.source.key == key
    json_status, markdown_status, reasons = artifact_statuses(artifacts)
    assert (json_status, markdown_status) == ("complete", "complete")
    assert any("Native PDF text only" in reason for reason in reasons)


def test_model_type_without_backend_gives_markdown_only():
    artifacts = build_artifacts(doc(LANDING + "SP_1.pdf", DocType.SP, native_pdf()))
    assert artifacts.record is None and artifacts.unavailable == ("json",)
    json_status, markdown_status, reasons = artifact_statuses(artifacts)
    assert (json_status, markdown_status) == ("unavailable", "complete")
    assert "structured_extraction_unavailable_offline" in reasons


def test_sp_with_the_model_backend_keeps_the_real_key():
    key = LANDING + "SP_Tabella_Correlazione_Schede_FPI_ed1_20260101.pdf"
    client = FakeClient()
    artifacts = build_artifacts(doc(key, DocType.SP, sp_pdf()), backend(client))
    assert client.calls >= 1 and artifacts.unavailable == ()
    assert artifacts.record.document.source.key == key
    assert "offline-input" not in artifacts.record.model_dump_json()


def test_rdr_record_uses_the_real_key_and_program():
    key = "Manufacturing AI/raw/RDR - FONTE_1/item.pdf"
    artifacts = build_artifacts(doc(key, DocType.RDR, two_page_rdr(), Program.ej200),
                                backend(FakeClient()))
    assert isinstance(artifacts.record.extraction, RdrExtraction)
    assert artifacts.record.extraction.rdr_no == RDR_NO
    source = artifacts.record.document.source
    assert (source.key, source.program) == (key, Program.ej200)


@pytest.mark.parametrize("kind", [DocType.RN, DocType.RI])
def test_rn_and_ri_envelope_uses_the_real_key(kind):
    key = f"Manufacturing AI/raw/{'RN' if kind is DocType.RN else 'EF'}/item.pdf"
    client = FakeClient()
    artifacts = build_artifacts(doc(key, kind, sp_pdf(), Program.ej200), backend(client))
    assert client.calls == 1 and isinstance(artifacts.record, RepairRecord)
    assert artifacts.record.document.source.key == key
    assert artifact_statuses(artifacts)[0] == "complete"


def test_legacy_doc_without_text_asks_for_conversion(monkeypatch):
    monkeypatch.setattr(documents, "read_doc", lambda data: type("Doc", (), {"paragraphs": []})())
    artifacts = build_artifacts(doc(LANDING + "DR_1_Repair_Procedure_rev1.doc", DocType.DR_PROC,
                                    b"not a word file"))
    assert artifacts.markdown is None and "markdown" in artifacts.unavailable
    _, markdown_status, reasons = artifact_statuses(artifacts)
    assert markdown_status == "unavailable" and "conversion_required" in reasons


def test_unreadable_pdf_is_a_failed_markdown():
    artifacts = build_artifacts(doc(LANDING + "SP_1.pdf", DocType.SP, b"not a pdf"))
    json_status, markdown_status, reasons = artifact_statuses(artifacts)
    assert (json_status, markdown_status) == ("unavailable", "failed")
    assert any(reason.startswith("markdown_error:") for reason in reasons)


def test_document_input_repr_hides_the_bytes():
    assert "secret" not in repr(doc(LANDING + "SP_1.pdf", DocType.SP, b"secret"))


def test_only_sp_pages_are_read_with_the_table_rules_and_their_tag_changes():
    from readers.test_visual_pdf import scan_pdf

    from ingestion.readers.visual import PROMPT_VERSION, TABLE_PROMPT_VERSION

    used = {}
    for kind, name in ((DocType.SP, "SP_Tabella_Correlazione_Schede_FPI_ed1_20260101.pdf"),
                       (DocType.TM, "TM_TARGHE_MACCHINA_20260101.pdf")):
        client = FakeClient(visual_pages=[["S-001 T-alpha G-1 L-1"]])
        artifacts = build_artifacts(doc(LANDING + name, kind, scan_pdf(1)), backend(client))
        used[kind] = artifacts.record.extraction.pages[0].text.prompt_version
    assert used == {DocType.SP: TABLE_PROMPT_VERSION, DocType.TM: PROMPT_VERSION}
    assert TABLE_PROMPT_VERSION in model_tag(DocType.SP, backend(FakeClient()))
    assert TABLE_PROMPT_VERSION not in model_tag(DocType.TM, backend(FakeClient()))


def test_model_tag_with_and_without_the_second_reading():
    plain = backend(FakeClient())
    crossed = backend(FakeClient(), cross_client=FakeClient(),
                      cross_settings=ModelSettings(model_id=HAIKU))
    for kind in documents.MODEL_KINDS:
        assert model_tag(kind, plain).startswith(SONNET)
        assert model_tag(kind, crossed) == (
            f"{model_tag(kind, plain)}+{CROSS_PROMPT_VERSION}.{HAIKU}")


def test_bedrock_backend_shares_settings_and_defaults_to_rdr_text_only(monkeypatch, tmp_path):
    monkeypatch.setattr(ModelClient, "from_settings",
                        classmethod(lambda cls, settings: ("fake-client", settings)))
    ledger = str(tmp_path / "ledger.jsonl")
    plain = bedrock_backend(SONNET, ledger_path=ledger, run_id="r1")
    assert plain.rdr_text_only and not plain.repair_text_only and plain.cross is None
    assert plain.settings.region == ModelSettings(model_id=SONNET).region
    assert plain.settings.spend_cap_usd == ModelSettings(model_id=SONNET).spend_cap_usd

    full = bedrock_backend(SONNET, ledger_path=ledger, run_id="r1", spend_cap_usd=3.0,
                           rdr_text_only=False, cross_model_id=HAIKU, region="eu-south-1")
    assert not full.rdr_text_only and full.cross_client == ("fake-client", full.cross_settings)
    for settings in (full.settings, full.cross_settings):
        assert (settings.spend_ledger_path, settings.run_id, settings.spend_cap_usd,
                settings.region) == (ledger, "r1", 3.0, "eu-south-1")
    assert full.cross_settings.model_id == HAIKU


FPI_VISUAL_PROMPT_SHA256 = "275839121e363a764acd77d6d8ad1deb533f17b36a57dd0736ac144bdd5c4ace"


def test_cleaning_pages_keep_every_row_while_fpi_keeps_its_accepted_prompt():
    import hashlib

    from readers.test_visual_pdf import scan_pdf

    from ingestion.readers.visual import SYSTEM_PROMPTS, TABLE_ROWS_PROMPT_VERSION

    sent = {}
    for name in ("SP_Tabella_Correlazione_Schede_FPI_ed1_20260101.pdf",
                 "SP_Cleaning_Swab_Etch_Correlazione_Schede_Specifiche_Ed_1_20260101.pdf"):
        client = FakeClient(visual_pages=[["S-001 T-alpha G-1 L-1"]])
        build_artifacts(doc(LANDING + name, DocType.SP, scan_pdf(1)), backend(client))
        visual = next(r for r in client.requests if r.purpose == "visual_read")
        sent[name.split("_")[1]] = hashlib.sha256(visual.system.encode()).hexdigest()
    # FPI is accepted as read today: same prompt, byte for byte (the digest of visual_page.v3)
    assert sent["Tabella"] == FPI_VISUAL_PROMPT_SHA256
    assert sent["Cleaning"] == hashlib.sha256(
        SYSTEM_PROMPTS[TABLE_ROWS_PROMPT_VERSION].encode()).hexdigest()
    assert "Never skip" in SYSTEM_PROMPTS[TABLE_ROWS_PROMPT_VERSION]
    assert TABLE_ROWS_PROMPT_VERSION in model_tag(DocType.SP, backend(FakeClient()))
