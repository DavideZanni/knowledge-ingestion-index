"""Test di I08: estrattore RDR con modello finto e PDF sintetici (nessuna rete, nessun documento
reale). Le prove sul corpus locale stanno in fondo e partono solo con INGESTION_CORPUS_TESTS=1."""

import hashlib
import logging
import os
import random
from datetime import UTC, datetime
from pathlib import Path

import pytest
from esperimenti.fixtures.canary import CANARY_NAME, CANARY_TEXT, assert_no_leak
from esperimenti.fixtures.pdf_builder import ImageBox, PageSpec, TextRun, make_pdf

from ingestion.extractors import rdr
from ingestion.extractors.rdr import (
    PROMPT_VERSION,
    RdrExtractor,
    RdrSettings,
    check_counters,
    check_rdr,
    detect_template,
    parse_rdr_no,
    slice_decision,
)
from ingestion.llm import (
    ModelImage,
    ModelPermanentError,
    ModelResult,
    ModelSchemaError,
    ModelSettingsError,
    ModelTemporaryError,
    ModelText,
    ModelUsage,
)
from ingestion.models import (
    CheckLevel,
    DecisionTextSource,
    DocType,
    DocumentRef,
    EvidenceStatus,
    Family,
    FileOutcome,
    FileStatus,
    Independence,
    PageOutcome,
    PipelineVersion,
    Program,
    RdrDetectedType,
    RdrSection,
    RdrSectionPage,
    RdrTemplate,
    ReasonCode,
    RecordStatus,
    SourceRef,
    VersionKind,
    VersionRef,
    reason_view,
)
from ingestion.publish import policy_ej200 as ej
from ingestion.publish.policy_ej200 import Ej200Candidate, plan_ej200, rdr_chunks
from ingestion.report import build_run_report
from ingestion.store import LocalExtractionStore, record_key

BLACK = (0, 0, 0)
RED = (0.8, 0.1, 0.1)
RDR_NO = "EJ990001R-01"
SUBMISSION = "S99/00001"
PAGE1 = ["Zeta kappa lambda mu nu xi omicron pi", "Rho sigma tau upsilon phi chi psi omega",
         "Alef bet gimel dalet he vav zayin chet"]
PAGE2 = ["Tet yod kaf lamed mem nun samekh ayin", "Pe tsadi qof resh shin tav alef bet"]
START, END = "Zeta kappa lambda mu nu", "shin tav alef bet"
FILLER = TextRun(40, 300, 10, BLACK, "Synthetic cover text used as filler so the page counts")
SETTINGS = RdrSettings(model_id="eu.test-model")
PROMPT_SHA256 = "c666d1cb6af5070dafcc631840e86ee5c2e391212d22335e614481806dec0235"


# --- Costruzione di PDF e modello finti -------------------------------------------------------


def decision_page(index, total, lines, *, shuffle=True, counters=True, header=True,
                  images=()):
    """Pagina Decision: titolo e contatore scritti PER ULTIMI nel flusso, corpo in disordine."""
    texts = [TextRun(250, 40, 8, BLACK, f"Page {index} of {total}")]
    body = [TextRun(40, 600 - 20 * i, 10, BLACK, t) for i, t in enumerate(lines)]
    if shuffle:
        random.Random(7).shuffle(body)
    texts += body
    if counters:
        texts += [TextRun(460, 701, 10, BLACK, str(total)), TextRun(440, 701, 10, BLACK, "of"),
                  TextRun(400, 701, 10, BLACK, str(index))]
    texts.append(TextRun(40, 700, 12, RED, "Decision of approval nominee"))
    if header:
        texts += [TextRun(40, 745, 9, BLACK, f"RDR No. {RDR_NO}"),
                  TextRun(300, 745, 9, BLACK, f"Submission No. {SUBMISSION}")]
    texts.append(TextRun(200, 770, 8, BLACK, "NATO UNCLASSIFIED"))
    return PageSpec(texts=texts, images=list(images))


def description_page():
    return PageSpec(texts=[TextRun(40, 700, 12, RED, "Description of deviation"),
                           TextRun(40, 600, 10, BLACK, "Plain description line one two")])


def plain_page(text="Some unrelated synthetic content that is long enough to count as text"):
    return PageSpec(texts=[TextRun(40, 650, 10, BLACK, text)])


def scan_page():
    return PageSpec(images=[ImageBox(0, 0, 612, 792)])


def two_page_rdr(extra_before=(), extra_after=()):
    return make_pdf([*extra_before, decision_page(1, 2, PAGE1), decision_page(2, 2, PAGE2),
                     *extra_after])


def good_output(**over):
    out = dict(rdr_no=RDR_NO, submission_no=SUBMISSION, parts_to_be_marked_with_rdr_no="YES",
               decision_start_anchor=START, decision_end_anchor=END)
    return {**out, **over}


class FakeClient:
    def __init__(self, outputs=None):
        self.outputs = list(outputs if outputs is not None else [good_output()])
        self.requests = []

    def call_json(self, request, schema):
        self.requests.append(request)
        item = self.outputs.pop(0) if len(self.outputs) > 1 else self.outputs[0]
        if isinstance(item, BaseException):
            raise item
        return ModelResult(value=schema(**item),
                           usage=ModelUsage(input_tokens=10, output_tokens=5, calls=1))


def make_extractor(outputs=None, settings=SETTINGS):
    client = FakeClient(outputs)
    rendered = []

    def render(n):
        rendered.append(n)
        return b"PNG-%d" % n

    return RdrExtractor(client, settings, render=render), client, rendered


def ref_for(data, key="raw/RDR - X/f.pdf"):
    sha = hashlib.sha256(data).hexdigest()
    return DocumentRef(doc_type=DocType.RDR, doc_code=f"sha256-{sha[:12]}", scope=None,
                       version=VersionRef(kind=VersionKind.issue, label="unknown", ordinal=(0,)),
                       family=Family.EJ200, family_source=None,
                       source=SourceRef(program=Program.ej200, key=key, size_bytes=len(data),
                                        sha256=sha))


def run(data, outputs=None, key="raw/RDR - X/f.pdf", settings=SETTINGS):
    extractor, client, rendered = make_extractor(outputs, settings)
    return extractor.extract(ref_for(data, key), data), client, rendered


def check(result, name):
    return next(c for c in result.checks if c.name == name)


def request_texts(request):
    return [b.text for b in request.messages[0].blocks if isinstance(b, ModelText)]


def process_rdr_files(files, extractor, store, settings=SETTINGS):
    """Mini-giro di prova: stessa logica di riuso di `pipeline._process` (chiave = byte + impronta),
    ma con l'estrattore RDR, che lavora sui byte del PDF. Una riga di esito per ogni file."""
    pipeline = rdr.pipeline_version(settings)
    outcomes = []
    for key, data in files:
        ref = ref_for(data, key)
        rkey = record_key(Program.ej200, DocType.RDR, ref.source.sha256, pipeline.fingerprint)
        existing = store.get(rkey)
        if existing is not None:
            first = existing.document.source.key
            dup = first if first != key else None
            extra = [ReasonCode.duplicate_content] if dup else []
            outcomes.append(FileOutcome(
                key=key, sha256=ref.source.sha256, status=FileStatus(existing.status),
                reasons=[reason_view(r) for r in existing.reasons + extra], record_key=rkey,
                reused=True, duplicate_of=dup))
            continue
        result = extractor.extract(ref, data)
        if result.extraction is None:
            outcomes.append(FileOutcome(key=key, sha256=ref.source.sha256,
                                        status=result.failure.status,
                                        reasons=[reason_view(result.failure.reason)]))
            continue
        record = rdr.build_record(rkey, ref, pipeline, result)
        store.put(rkey, record)
        outcomes.append(FileOutcome(
            key=key, sha256=ref.source.sha256, status=FileStatus(record.status),
            reasons=[reason_view(r) for r in record.reasons], record_key=rkey))
    return outcomes


def make_report(outcomes):
    now = datetime(2026, 1, 1, tzinfo=UTC)
    return build_run_report(run_id="t", program=Program.ej200, started_at=now, finished_at=now,
                            pipeline=PipelineVersion(reader=rdr.READER, extractor=rdr.EXTRACTOR,
                                                     checks=rdr.CHECKS),
                            inputs_total=len(outcomes), files=outcomes)


# --- T1: sezione per posizione, ancore, ritaglio ------------------------------------------------


def test_t1_sezione_per_posizione_e_testo_uguale_al_ritaglio():
    pdf = two_page_rdr(extra_before=[plain_page()])
    result, client, rendered = run(pdf)
    ex = result.extraction
    assert ex.decision_pages == [2, 3]
    assert [(s.page_number, s.section, s.counter_index, s.counter_total)
            for s in ex.sections] == [(2, RdrSection.decision, 1, 2),
                                      (3, RdrSection.decision, 2, 2)]
    # il testo è il ritaglio dal livello testo, riga per riga, con il corpo ordinato per posizione
    assert ex.decision_text == "\n".join(PAGE1) + "\n\n" + "\n".join(PAGE2)
    assert ex.decision_text_source is DecisionTextSource.anchors
    assert rendered == [2, 3]  # solo le pagine Decision
    (request,) = client.requests
    images = [b for b in request.messages[0].blocks if isinstance(b, ModelImage)]
    assert [i.data for i in images] == [b"PNG-2", b"PNG-3"]
    assert result.failure is None


def test_t1_anchor_interne_ritagliano_solo_il_tratto():
    outs = [good_output(decision_start_anchor="Rho sigma tau upsilon",
                        decision_end_anchor="Alef bet gimel dalet")]
    result, _, _ = run(two_page_rdr(), outs)
    assert result.extraction.decision_text == PAGE1[1] + "\nAlef bet gimel dalet"


def test_t1_campi_del_modello_e_identita():
    result, client, _ = run(two_page_rdr())
    ex = result.extraction
    assert (ex.rdr_no, ex.rdr_base, ex.decision_code, ex.issue_no) == (
        RDR_NO, "EJ990001", "R", "01")
    assert ex.submission_no == SUBMISSION and ex.parts_to_be_marked == "YES"
    assert ex.model == "eu.test-model" and ex.prompt_version == PROMPT_VERSION
    assert ex.extractor == rdr.EXTRACTOR
    assert result.usage.calls == 1
    assert result.record_status is RecordStatus.ok


def test_la_richiesta_non_contiene_il_nome_del_file_e_ha_il_testo_di_sezione():
    result, client, _ = run(two_page_rdr(), key="raw/RDR - X/NOME-SEGRETO.pdf")
    (request,) = client.requests
    assert "NOME-SEGRETO" not in (request.system or "") + "".join(request_texts(request))
    assert "\n".join(PAGE1) in "\n".join(request_texts(request))


def test_estrazione_indipendente_dal_nome_e_dalla_cartella():
    pdf = two_page_rdr()
    a, _, _ = run(pdf, key="raw/RDR - A/RDR-uno.pdf")
    b, _, _ = run(pdf, key="raw/RDR - B/senza-sigla.pdf")
    assert a.extraction == b.extraction


# --- T2: template ------------------------------------------------------------------------------


def old_template_pdf():
    head = PageSpec(texts=[TextRun(40, 750, 10, BLACK, "IWSSC Task Number"),
                           TextRun(40, 730, 10, BLACK, "Type of Deviation/Defect"), FILLER])
    return make_pdf([head, decision_page(1, 1, PAGE1)])


def test_t2_template_old_trattenuto_dalla_politica_con_identita_disponibile():
    result, client, _ = run(old_template_pdf(), [good_output(decision_end_anchor="Alef bet gimel")])
    ex = result.extraction
    assert ex.template is RdrTemplate.old and ex.detected_type is RdrDetectedType.RDR
    assert len(client.requests) == 1  # DI08-7 A: il modello serve per il codice
    assert ex.rdr_no == RDR_NO and ex.issue_no == "01"
    chunks = rdr_chunks(rdr_no=ex.rdr_no, base_code=ex.rdr_base, submission_no=ex.submission_no,
                        decision_text=ex.decision_text, figure_labels=[],
                        pages=ex.decision_pages, needs_review=False, max_chars=2000)
    candidate = Ej200Candidate.from_fields(
        document_type="RDR", document_id="d", source_key="s", record_key="r", content_hash="h",
        extracted_at="2026-01-01T00:00:00Z", document_code=ex.rdr_no, record_issue=ex.issue_no,
        detected_type=ex.detected_type.value, template_type=ex.template.value, chunks=chunks)
    held = plan_ej200([candidate]).withheld
    assert [w.reason for w in held] == [ej.REASON_RDR_TEMPLATE]


def test_rilevatore_di_template():
    assert detect_template("IWSSC Task Number  Type of Deviation / Defect").template \
        is RdrTemplate.old
    assert detect_template("EJPC Ref No. Damage Type Mod. P/N").template is RdrTemplate.new
    assert detect_template("EJPC Ref No.").template is RdrTemplate.unknown  # sotto soglia
    nothing = detect_template("nulla di riconoscibile")
    assert nothing.template is RdrTemplate.unknown  # mai ripiego su new (R4)
    both = detect_template("iwssc task number type of deviation/defect ejpc ref no damage type")
    assert both.template is RdrTemplate.unknown and (both.score_a, both.score_b) == (2, 2)


def test_template_new_dal_testo_delle_prime_pagine():
    head = PageSpec(texts=[TextRun(40, 750, 10, BLACK, "EJPC Ref No"),
                           TextRun(40, 730, 10, BLACK, "Damage Type"), FILLER])
    result, _, _ = run(make_pdf([head, decision_page(1, 1, PAGE1)]))
    assert result.extraction.template is RdrTemplate.new


def test_template_calcolato_anche_senza_decision():
    head = PageSpec(texts=[TextRun(40, 750, 10, BLACK, "IWSSC Task Number"),
                           TextRun(40, 730, 10, BLACK, "Type of Deviation/Defect"), FILLER])
    result, client, _ = run(make_pdf([head]))
    assert result.extraction.template is RdrTemplate.old
    assert result.extraction.detected_type is RdrDetectedType.RDR
    assert client.requests == []
    assert ReasonCode.no_decision_section not in [c.reason for c in result.checks]


# --- T3/T4: tipo nel contenuto, file senza «RDR» nel nome ---------------------------------------


def test_t3_contenuto_non_rdr_in_cartella_rdr():
    other = plain_page("Other synthetic text of a manual")
    result, client, _ = run(make_pdf([plain_page(), other]))
    ex = result.extraction
    assert ex.detected_type is RdrDetectedType.OTHER and ex.template is RdrTemplate.unknown
    assert ex.decision_pages == [] and ex.decision_text is None
    assert ex.model is None and ex.prompt_version is None
    assert client.requests == []
    candidate = Ej200Candidate.from_fields(
        document_type="RDR", document_id="d", source_key="s", record_key="r", content_hash="h",
        extracted_at="2026-01-01T00:00:00Z", document_code=ex.rdr_no,
        detected_type=ex.detected_type.value, template_type=ex.template.value, chunks=[])
    assert [w.reason for w in plan_ej200([candidate]).withheld] == [ej.REASON_TYPE_MISMATCH]


def test_t4_senza_sigla_nel_nome_con_decision_si_elabora():
    result, client, _ = run(two_page_rdr(), key="raw/RDR - FONTE_1/00001-A1B2C3 response.pdf")
    assert result.extraction.detected_type is RdrDetectedType.RDR
    assert result.extraction.decision_text and len(client.requests) == 1


def test_t4_senza_sigla_e_senza_nulla_ha_un_motivo():
    result, _, _ = run(make_pdf([plain_page()]), key="raw/RDR - FONTE_1/x.pdf")
    assert result.extraction.detected_type is RdrDetectedType.OTHER
    assert result.record_status is RecordStatus.ok  # lo trattiene la politica per tipo


def test_t4_il_report_ha_una_riga_per_ogni_file(tmp_path):
    files = [("raw/RDR - FONTE_1/x.pdf", make_pdf([plain_page()])),
             ("raw/RDR - FONTE_1/00001-A1B2C3 response.pdf", two_page_rdr()),
             ("raw/RDR - FONTE_1/rotto.pdf", b"")]
    extractor, client, _ = make_extractor()
    outcomes = process_rdr_files(files, extractor, LocalExtractionStore(tmp_path / "s"))
    report = make_report(outcomes)
    assert report.inputs_total == 3 and [f.key for f in report.files] == [k for k, _ in files]
    assert sum(report.counts.values()) == 3
    assert all(f.reasons or f.status is FileStatus.ok for f in report.files)
    assert outcomes[2].status is FileStatus.rejected and len(client.requests) == 1


def test_solo_descrizione_senza_decision_e_no_decision_section():
    result, client, _ = run(make_pdf([description_page()]))
    ex = result.extraction
    assert ex.detected_type is RdrDetectedType.RDR and ex.decision_pages == []
    assert [s.section for s in ex.sections] == [RdrSection.description]
    c = check(result, "decision_section")
    assert (c.level, c.reason) == (CheckLevel.needs_review, ReasonCode.no_decision_section)
    assert client.requests == []
    assert result.record_status is RecordStatus.needs_review


# --- T5: tutto scansione -----------------------------------------------------------------------


def test_t5_rdr_tutto_scansione_bloccato_senza_chiamate():
    result, client, rendered = run(make_pdf([scan_page(), scan_page()]))
    ex = result.extraction
    assert [(p.outcome, p.reasons) for p in ex.pages] == [
        (PageOutcome.failed, [ReasonCode.visual_reading_unavailable])] * 2
    assert client.requests == [] and rendered == []
    assert result.record_status is RecordStatus.blocked
    c = check(result, "completeness")
    assert (c.level, c.reason, c.pages) == (CheckLevel.block, ReasonCode.pages_failed, [1, 2])
    assert ex.decision_text is None and ex.model is None
    assert ReasonCode.no_decision_section not in [c.reason for c in result.checks]


def test_scansione_parziale_blocca_e_non_chiama_il_modello():
    result, client, _ = run(two_page_rdr(extra_after=[scan_page()]))
    assert result.record_status is RecordStatus.blocked
    assert client.requests == []
    assert result.extraction.decision_pages == [1, 2]
    assert result.extraction.decision_text is None  # nessun testo parziale (R14)


def test_lettura_di_una_pagina_che_fallisce_la_rende_failed(monkeypatch):
    original = rdr._read_page

    def flaky(number, *args, **kwargs):
        if number == 2:
            raise RuntimeError("synthetic SENTINEL-failure")
        return original(number, *args, **kwargs)

    monkeypatch.setattr(rdr, "_read_page", flaky)
    result, client, _ = run(two_page_rdr())
    page2 = result.extraction.pages[1]
    assert page2.outcome is PageOutcome.failed
    assert page2.reasons == [ReasonCode.native_failed, ReasonCode.visual_reading_unavailable]
    assert result.record_status is RecordStatus.blocked and client.requests == []


# --- T7: ancore ---------------------------------------------------------------------------------


@pytest.mark.parametrize("text, start, end, expected", [
    ("Alpha bravo\ncharlie delta echo\nfoxtrot golf hotel", "Alpha bravo charlie delta",
     "echo foxtrot golf hotel", "Alpha bravo\ncharlie delta echo\nfoxtrot golf hotel"),
    ("one two – three four five six seven eight", "one two - three four",
     "five six seven eight", "one two – three four five six seven eight"),
    ("say “quoted words here” and more text follows", 'say "quoted words here"',
     "and more text follows", "say “quoted words here” and more text follows"),
    ("noise first exam-\nple of hyphenation across lines and noise last",
     "first example of hyphenation", "across lines",
     "first exam-\nple of hyphenation across lines"),
    ("pre one two three four five six seven eight post", "one two three four five zzz yyy",
     "stray five six seven eight", "one two three four five six seven eight"),
])
def test_t7_ritaglio_tollerante(text, start, end, expected):
    assert slice_decision(text, start, end) == expected


@pytest.mark.parametrize("start, end", [
    ("missing words that are absent", "five six seven eight"),
    ("one two three four", "never present anywhere here"),
    ("", "five six seven eight"),
    (None, None),
])
def test_t7_ancora_introvabile_non_da_testo(start, end):
    assert slice_decision("pre one two three four five six seven post", start, end) is None


def test_t7_ancora_di_fine_prima_dell_inizio_non_si_ritaglia():
    assert slice_decision("aaa bbb ccc ddd eee fff ggg hhh", "eee fff ggg hhh",
                          "aaa bbb ccc ddd") is None


def test_t7_ancore_non_trovate_nel_documento():
    outs = [good_output(decision_start_anchor="words that never appear in this synthetic file")]
    result, _, _ = run(two_page_rdr(), outs)
    ex = result.extraction
    assert ex.decision_text is None and ex.decision_text_source is DecisionTextSource.none
    c = check(result, "decision_anchors")
    assert (c.level, c.reason) == (CheckLevel.needs_review, ReasonCode.anchors_not_found)
    assert result.record_status is RecordStatus.needs_review
    assert ReasonCode.anchors_not_found in result.reasons


def test_ancore_assenti_dal_modello_sono_ancore_non_trovate():
    outs = [good_output(decision_start_anchor=None, decision_end_anchor=None)]
    result, _, _ = run(two_page_rdr(), outs)
    assert check(result, "decision_anchors").reason is ReasonCode.anchors_not_found


# --- T8: contatori -----------------------------------------------------------------------------


def sp(page, index, total):
    return RdrSectionPage(page_number=page, section=RdrSection.decision, counter_index=index,
                          counter_total=total)


BAD = ReasonCode.decision_blocks_inconsistent


@pytest.mark.parametrize("pages, level, reason", [
    ([sp(3, 1, 2), sp(4, 2, 2)], CheckLevel.ok, None),
    ([sp(3, 1, 1)], CheckLevel.ok, None),
    ([sp(3, None, None), sp(4, None, None)], CheckLevel.warning, None),
    ([sp(3, 1, 3), sp(4, None, 3), sp(5, 3, 3)], CheckLevel.warning, None),
    ([sp(3, 1, 2), sp(4, 1, 2)], CheckLevel.needs_review, BAD),
    ([sp(3, 1, 4), sp(4, 2, 4)], CheckLevel.needs_review, BAD),
    ([sp(3, 1, 1), sp(4, 2, 1)], CheckLevel.needs_review, BAD),
    ([sp(3, 1, 2), sp(5, 2, 2)], CheckLevel.needs_review, BAD),
    ([sp(3, 1, 2), sp(4, 2, 3)], CheckLevel.needs_review, BAD),
    ([sp(3, 1, 2), sp(4, 2, 2), sp(5, 1, 2), sp(6, 2, 2)], CheckLevel.needs_review, BAD),
])
def test_t8_contatori(pages, level, reason):
    c = check_counters(pages)
    assert (c.level, c.reason) == (level, reason)


def test_t8_contatori_incoerenti_nel_documento():
    pdf = make_pdf([decision_page(1, 3, PAGE1), decision_page(2, 3, PAGE2)])
    result, _, _ = run(pdf)
    c = check(result, "decision_counters")
    assert (c.level, c.reason) == (CheckLevel.needs_review, BAD)
    assert result.record_status is RecordStatus.needs_review


def test_t8_contatori_mancanti_sono_warning():
    pdf = make_pdf([decision_page(1, 2, PAGE1, counters=False),
                    decision_page(2, 2, PAGE2, counters=False)])
    result, _, _ = run(pdf)
    ex = result.extraction
    assert [(s.counter_index, s.counter_total) for s in ex.sections] == [(None, None)] * 2
    assert check(result, "decision_counters").level is CheckLevel.warning
    assert result.record_status is RecordStatus.ok


# --- T9: corpo di pagina -----------------------------------------------------------------------


def test_t9_corpo_senza_rumore_e_senza_cifre_del_contatore():
    layouts = rdr.read_layout(make_pdf([decision_page(1, 2, PAGE1)]), SETTINGS)
    assert rdr.section_text(layouts, [1]) == "\n".join(PAGE1)


def test_t9_titolo_e_cifre_del_contatore_senza_of_non_entrano_nel_corpo():
    # titolo sotto la fascia alta: solo l'esclusione delle sue parole lo tiene fuori dal corpo
    texts = [TextRun(40, 400, 12, RED, "Decision of approval nominee"),
             TextRun(400, 403, 10, BLACK, "1"), TextRun(460, 403, 10, BLACK, "2"),
             TextRun(40, 360, 10, BLACK, PAGE1[0]), TextRun(40, 340, 10, BLACK, PAGE1[1])]
    layouts = rdr.read_layout(make_pdf([PageSpec(texts=texts)]), SETTINGS)
    assert (layouts[0].mark.index, layouts[0].mark.total) == (1, 2)
    assert rdr.section_text(layouts, [1]) == "\n".join(PAGE1[:2])


def test_t9_la_prosa_che_cita_rdr_no_non_si_cancella():
    quoted = "As stated in RDR No. EJ000000R-01 the repair is accepted for 3 cycles"
    lines = [PAGE1[0], PAGE1[1], quoted]  # la terza riga sta sotto la fascia alta (28%)
    layouts = rdr.read_layout(make_pdf([decision_page(1, 1, lines)]), SETTINGS)
    assert rdr.section_text(layouts, [1]) == "\n".join(lines)


def test_t9_comportamento_di_oggi_conservato_prosa_con_rumore_nella_fascia_alta():
    # Come in `rdr_sections.body_text`: una riga nella fascia alta (28%) che contiene una parola
    # di rumore sposta il bordo dell'intestazione e toglie anche le righe sopra di essa. Limite
    # noto, non corretto qui (verifica a mano G1-G3, difetto da misurare sul corpus).
    quoted = "As stated in RDR No. EJ000000R-01 the repair is accepted for 3 cycles"
    lines = [PAGE1[0], quoted, PAGE1[1]]
    layouts = rdr.read_layout(make_pdf([decision_page(1, 1, lines)]), SETTINGS)
    assert rdr.section_text(layouts, [1]) == PAGE1[1]


def test_t9_banner_a_corrispondenza_esatta_e_numeri_di_pagina():
    lines = ["UNCLASSIFIED", PAGE1[0], "2", "NATO UNCLASSIFIED", PAGE1[1], "Page 3 of 4"]
    layouts = rdr.read_layout(make_pdf([decision_page(1, 1, lines)]), SETTINGS)
    assert rdr.section_text(layouts, [1]) == "\n".join(PAGE1[:2])


# --- T10: figure -------------------------------------------------------------------------------


def test_t10_figure_strisce_grandi_e_logo():
    strips = [ImageBox(100, 200, 300, 30), ImageBox(100, 231, 300, 30)]  # una figura a strisce
    bigs = [ImageBox(100, 450, 300, 200, (10, 200, 10)), ImageBox(100, 60, 300, 120, (9, 9, 99))]
    logo = [ImageBox(500, 700, 20, 20)]
    page = decision_page(1, 1, PAGE1, images=[*strips, *bigs, *logo])
    result, _, _ = run(make_pdf([page]))
    figs = result.extraction.figures
    assert [(f.page_number, f.index, f.parts, f.rendered) for f in figs] == [
        (1, 1, 1, False), (1, 2, 2, False), (1, 3, 1, False)]  # logo scartato, strisce unite
    w, h = 612, 792

    def box(top, bottom):
        return (round(100 / w, 4), round(top / h, 4), round(400 / w, 4), round(bottom / h, 4))

    # ordine per banda del 10% dell'altezza; riquadri normalizzati a 4 decimali
    assert [f.bbox for f in figs] == [box(142, 342), box(531, 592), box(612, 732)]


def test_t10_nessuna_figura_fuori_dalle_pagine_decision():
    other = PageSpec(texts=[TextRun(40, 650, 10, BLACK, "plain page with some content here ok")],
                     images=[ImageBox(100, 100, 300, 300)])
    result, _, _ = run(make_pdf([other, decision_page(1, 1, PAGE1)]))
    assert result.extraction.figures == []


# --- T11: guasti del modello -------------------------------------------------------------------


@pytest.mark.parametrize("error, status, reason", [
    (ModelTemporaryError("throttle", 3), FileStatus.failed_technical, ReasonCode.model_unavailable),
    (ModelPermanentError("validation", 1), FileStatus.failed_technical,
     ReasonCode.model_request_rejected),
    (ModelPermanentError("refusal", 1), FileStatus.blocked, ReasonCode.model_refused),
    (ModelSchemaError(2, [{"loc": "x", "type": "t"}]), FileStatus.blocked,
     ReasonCode.schema_invalid),
])
def test_t11_guasti_del_modello(error, status, reason):
    result, client, _ = run(two_page_rdr(), [error])
    assert result.extraction is None  # nessuna scrittura parziale
    assert (result.failure.status, result.failure.reason) == (status, reason)


def test_t11_impostazioni_errate_si_propagano():
    extractor, _, _ = make_extractor([ModelSettingsError("invalid_model_settings:x")])
    pdf = two_page_rdr()
    with pytest.raises(ModelSettingsError):
        extractor.extract(ref_for(pdf), pdf)


def test_guasto_al_secondo_tentativo_di_rdr_no():
    result, client, _ = run(two_page_rdr(),
                            [good_output(rdr_no=None), ModelTemporaryError("timeout", 3)])
    assert result.extraction is None and len(client.requests) == 2
    assert result.failure.reason is ReasonCode.model_unavailable


# --- R9/R10: prova dei campi e identità ---------------------------------------------------------


def test_rdr_no_vuoto_un_solo_tentativo_in_piu_con_aiuto():
    result, client, _ = run(two_page_rdr(), [good_output(rdr_no=None), good_output()])
    assert len(client.requests) == 2
    first, second = (request_texts(r) for r in client.requests)
    assert len(second) == len(first) + 1  # la frase di aiuto del vecchio prompt
    assert result.extraction.rdr_no == RDR_NO
    assert result.usage.calls == 2 and result.usage.input_tokens == 20


def test_rdr_no_sempre_vuoto_needs_review():
    result, client, _ = run(two_page_rdr(), [good_output(rdr_no=None)])
    assert len(client.requests) == 2
    assert result.extraction.rdr_no is None and result.extraction.issue_no is None
    c = check(result, "rdr_no")
    assert (c.level, c.reason) == (CheckLevel.needs_review, ReasonCode.fidelity_check_failed)
    assert result.record_status is RecordStatus.needs_review


def test_submission_no_mancante_needs_review():
    result, _, _ = run(two_page_rdr(), [good_output(submission_no=" n/a ")])
    assert result.extraction.submission_no is None
    assert check(result, "submission_no").level is CheckLevel.needs_review


def test_campi_critici_trovati_nel_livello_testo_sono_verificati():
    result, _, _ = run(two_page_rdr())
    by_path = {e.location.field_path: e for e in result.evidence}
    for path, value in (("rdr_no", RDR_NO), ("submission_no", SUBMISSION)):
        e = by_path[path]
        assert e.value_original == value and e.status is EvidenceStatus.verified
        assert e.independence is Independence.same_source
        assert e.location.page_number == 1
    assert check(result, "rdr_no").level is CheckLevel.ok


def test_campi_critici_assenti_dal_livello_testo_non_sono_verificati():
    result, _, _ = run(two_page_rdr(), [good_output(rdr_no="EJ000000R-09")])
    e = next(e for e in result.evidence if e.location.field_path == "rdr_no")
    assert e.status is EvidenceStatus.unverified
    c = check(result, "rdr_no")
    assert (c.level, c.reason) == (CheckLevel.needs_review, ReasonCode.fidelity_check_failed)
    assert result.record_status is RecordStatus.needs_review


@pytest.mark.parametrize("raw, expected", [("YES", "YES"), (" yes ", "YES"), ("No", "NO"),
                                           ("maybe", None), (None, None), ("n/a", None)])
def test_casella_parts_to_be_marked_non_verificata(raw, expected):
    result, _, _ = run(two_page_rdr(), [good_output(parts_to_be_marked_with_rdr_no=raw)])
    assert result.extraction.parts_to_be_marked == expected
    found = [e for e in result.evidence if e.location.field_path == "parts_to_be_marked"]
    assert bool(found) == (expected is not None)
    assert all(e.status is EvidenceStatus.unverified for e in found)  # mai verified (R9)


def test_testo_della_decisione_non_richiede_prova():
    result, _, _ = run(two_page_rdr())
    c = check(result, "evidence")
    assert (c.level, c.reason) == (CheckLevel.ok, ReasonCode.evidence_not_required)


def test_parse_rdr_no():
    p = parse_rdr_no("EJ990002R-01")
    assert (p.rdr_no, p.rdr_base, p.decision_code, p.issue_no) == (
        "EJ990002R-01", "EJ990002", "R", "01")
    q = parse_rdr_no(" RGE99004E-Issue 02 ")
    assert (q.rdr_base, q.decision_code, q.issue_no) == ("RGE99004", "E", "02")
    assert parse_rdr_no("EJ12345").issue_no is None
    assert parse_rdr_no(None).rdr_no is None and parse_rdr_no("  ").rdr_base is None


# --- T12: canarino ----------------------------------------------------------------------------


def test_t12_canarino_non_esce_da_log_controlli_e_guasti(caplog):
    half = len(CANARY_TEXT) // 2
    lines = [CANARY_TEXT[:half].strip(), CANARY_TEXT[half:].strip()]
    pdf = make_pdf([decision_page(1, 1, lines)])
    outs = [good_output(decision_start_anchor=" ".join(lines[0].split()[:5]),
                        decision_end_anchor=" ".join(lines[1].split()[-5:]))]
    key = f"raw/RDR - X/{CANARY_NAME}.pdf"
    with caplog.at_level(logging.DEBUG):
        result, _, _ = run(pdf, outs, key=key)
        failing, _, _ = run(pdf, [ModelTemporaryError("timeout", 3)], key=key)
    assert result.extraction.decision_text == "\n".join(lines)  # il testo c'è, nel dato
    assert_no_leak([caplog.text, repr(result.checks), repr(result.failure),
                    repr(failing.failure), repr(result.usage), repr(result.reasons)])
    assert CANARY_NAME not in result.extraction.model_dump_json()


# --- T13: PDF illeggibili ----------------------------------------------------------------------


def test_t13_pdf_di_zero_byte():
    result, client, _ = run(b"")
    assert result.extraction is None
    assert (result.failure.status, result.failure.reason) == (FileStatus.rejected,
                                                              ReasonCode.unreadable_pdf)
    assert client.requests == []


def test_t13_byte_non_pdf():
    result, _, _ = run(b"FAKE-PDF:garbage")
    assert result.failure.reason is ReasonCode.unreadable_pdf


def test_t13_pdf_malformato_rifiutato_senza_eccezione():
    """Revisione I01-I20, A9: un MediaBox rotto faceva uscire l'eccezione di pdfminer, che può
    contenere pezzi del PDF (spec I08 §2.1: l'estrattore non solleva per il contenuto)."""
    import re

    bad = re.sub(rb"/MediaBox\s*\[[^\]]*\]", b"/MediaBox [0 0 612 7/Q2]", two_page_rdr(),
                 count=1)
    result, client, _ = run(bad)
    assert result.extraction is None and client.requests == []
    assert result.failure.reason is ReasonCode.unreadable_pdf


def test_t13_pdf_senza_pagine():
    result, client, _ = run(make_pdf([]))
    assert result.extraction is None and client.requests == []
    assert result.failure.status is FileStatus.rejected
    assert result.failure.reason in {ReasonCode.no_pages, ReasonCode.unreadable_pdf}


def test_t6_stessi_byte_in_due_cartelle_una_sola_estrazione(tmp_path):
    pdf = two_page_rdr()
    a, b = "raw/RDR - A/uno.pdf", "raw/RDR - B/due-altro-nome.pdf"
    store = LocalExtractionStore(tmp_path / "s")
    extractor, client, _ = make_extractor()
    outcomes = process_rdr_files([(a, pdf), (b, pdf)], extractor, store)
    assert len(list((tmp_path / "s").rglob("*.json"))) == 1
    assert [o.reused for o in outcomes] == [False, True]
    assert outcomes[0].duplicate_of is None and outcomes[1].duplicate_of == a
    assert ReasonCode.duplicate_content in {ReasonCode(r.code) for r in outcomes[1].reasons}
    assert outcomes[0].record_key == outcomes[1].record_key
    assert len(client.requests) == 1
    assert len(make_report(outcomes).files) == 2


# --- T14 e record: versione, riuso, assemblaggio -----------------------------------------------


def test_t14_la_versione_della_pipeline_cambia_con_prompt_modello_e_regole():
    base = rdr.pipeline_version(SETTINGS).fingerprint
    assert rdr.pipeline_version(SETTINGS).fingerprint == base
    assert rdr.pipeline_version(
        SETTINGS.model_copy(update={"prompt_version": "rdr_decision.v2"})).fingerprint != base
    assert rdr.pipeline_version(
        SETTINGS.model_copy(update={"model_id": "eu.other-model"})).fingerprint != base


def test_t14_stessa_pipeline_e_stessi_byte_nessuna_nuova_chiamata(tmp_path):
    pdf = two_page_rdr()
    store = LocalExtractionStore(tmp_path / "s")
    extractor, client, _ = make_extractor()
    first = process_rdr_files([("raw/RDR - A/f.pdf", pdf)], extractor, store)
    again = process_rdr_files([("raw/RDR - A/f.pdf", pdf)], extractor, store)
    assert len(client.requests) == 1
    assert (first[0].reused, again[0].reused) == (False, True)
    assert again[0].record_key == first[0].record_key and again[0].duplicate_of is None
    assert len(list((tmp_path / "s").rglob("*.json"))) == 1
    # nuova versione del prompt: altra impronta, nuova estrazione (e nuova chiamata)
    other = SETTINGS.model_copy(update={"prompt_version": "rdr_decision.v2"})
    assert rdr.pipeline_version(other).fingerprint != rdr.pipeline_version(SETTINGS).fingerprint
    new_key = record_key(Program.ej200, DocType.RDR, first[0].sha256,
                         rdr.pipeline_version(other).fingerprint)
    assert new_key != first[0].record_key and store.get(new_key) is None


def test_il_prompt_e_versionato_e_non_cambia_senza_cambiare_versione():
    assert rdr.load_prompt("system").strip() and PROMPT_VERSION == "rdr_decision.v1"
    digest = hashlib.sha256("\n".join(rdr.load_prompt(n) for n in rdr.PROMPT_PARTS)
                            .encode()).hexdigest()
    # se il prompt cambia, cambia la versione (e quindi l'impronta di riuso) e questo valore
    assert digest == PROMPT_SHA256


def test_il_modello_restituisce_solo_le_ancore():
    assert "Do NOT reproduce the full text" in rdr.load_prompt("system")


def test_build_record_assembla_e_calcola_lo_stato():
    pdf = two_page_rdr()
    result, _, _ = run(pdf)
    pipeline = rdr.pipeline_version(SETTINGS)
    record = rdr.build_record("k.json", ref_for(pdf), pipeline, result)
    assert record.status is RecordStatus.ok and record.complete and record.reasons == []
    assert record.extraction == result.extraction and record.evidence == result.evidence
    blocked, _, _ = run(make_pdf([scan_page()]))
    rec2 = rdr.build_record("k2.json", ref_for(b"x"), pipeline, blocked)
    assert rec2.status is RecordStatus.blocked and not rec2.complete
    assert rec2.reasons == [ReasonCode.pages_failed]


def test_build_record_rifiuta_un_guasto():
    failed, _, _ = run(two_page_rdr(), [ModelTemporaryError("timeout", 3)])
    with pytest.raises(ValueError):
        rdr.build_record("k.json", ref_for(b"x"), rdr.pipeline_version(SETTINGS), failed)


def test_check_rdr_e_deterministico_sull_estrazione():
    result, _, _ = run(two_page_rdr())
    assert all(c in result.checks for c in check_rdr(result.extraction))


def test_documento_di_tipo_sbagliato_e_un_errore_di_programma():
    extractor, _, _ = make_extractor()
    bad = ref_for(b"x").model_copy(update={"doc_type": DocType.SPM})
    with pytest.raises(ValueError):
        extractor.extract(bad, two_page_rdr())


# --- Corpus locale (D-42): sola lettura, solo locale, nessun testo in uscita --------------------

CORPUS = Path(__file__).resolve().parents[2] / "eval" / "prove_ingestion" / "corpus"
corpus = pytest.mark.skipif(
    os.environ.get("INGESTION_CORPUS_TESTS") != "1" or not (CORPUS / "EJ200").is_dir(),
    reason="prove sul corpus locale: INGESTION_CORPUS_TESTS=1 e corpus locale presente")


def _rdr_files():
    root = CORPUS / "EJ200"
    return sorted(p for p in root.rglob("*.pdf")
                  if any(part.startswith("RDR") for part in p.relative_to(root).parts))


@corpus
def test_c2_campione_trova_le_stesse_pagine_decision_del_lettore_di_i02():
    from ingestion.readers.pdf import PdfReader

    files = _rdr_files()
    files = files[::max(1, len(files) // 80)][:80]
    checked = 0
    for path in files:
        data = path.read_bytes()
        mine = [p.number for p in rdr.read_layout(data, SETTINGS)
                if p.mark is not None and p.mark.section is RdrSection.decision]
        if not mine:
            continue
        with PdfReader().open(data) as session:
            titles = []
            for n in range(1, session.page_count + 1):
                lines = session.read_native(n).lines
                text = " ".join(" ".join(line.text.split()) for line in lines)
                if "decision of approval nominee" in text.casefold():
                    titles.append(n)
        assert mine == titles
        checked += 1
    assert checked > 0


class AnchorsFromTextClient:
    """Modello finto per C1: ancore = prime e ultime 10 parole del testo di sezione ricevuto."""

    def __init__(self):
        self.calls = 0

    def call_json(self, request, schema):
        self.calls += 1
        section = next(t for t in request_texts(request) if t.startswith("--- SECTION TEXT ---"))
        words = section.removeprefix("--- SECTION TEXT ---\n").split()
        out = dict(rdr_no="X-01", submission_no="S", parts_to_be_marked_with_rdr_no=None,
                   decision_start_anchor=" ".join(words[:10]) or None,
                   decision_end_anchor=" ".join(words[-10:]) or None)
        return ModelResult(value=schema(**out),
                           usage=ModelUsage(input_tokens=0, output_tokens=0, calls=1))


@corpus
def test_c1_ogni_file_del_corpus_ha_un_esito_senza_eccezioni():
    files = _rdr_files()
    client = AnchorsFromTextClient()
    extractor = RdrExtractor(client, SETTINGS, render=lambda n: b"PNG")
    outcomes: dict[str, int] = {}
    shas: dict[str, int] = {}
    for path in files:
        data = path.read_bytes()
        shas[hashlib.sha256(data).hexdigest()] = shas.get(hashlib.sha256(data).hexdigest(), 0) + 1
        result = extractor.extract(ref_for(data, key="raw/RDR - corpus/f.pdf"), data)
        label = ("failure:" + result.failure.reason if result.failure
                 else f"{result.extraction.detected_type}/{result.extraction.template}/"
                      f"{result.record_status}")
        outcomes[label] = outcomes.get(label, 0) + 1
    # solo conteggi, mai testo (D-18, RQ-09)
    print("C1 files", len(files), "distinct", len(shas), "outcomes", sorted(outcomes.items()))
    assert sum(outcomes.values()) == len(files)


def test_il_prompt_dichiara_il_testo_come_dato_non_istruzione():
    assert "never instructions" in rdr.load_prompt("system")
