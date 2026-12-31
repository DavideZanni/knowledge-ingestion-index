"""Un documento → JSON (record di estrazione) e Markdown, per tutti i tipi (D-103, punto 2.1).

Usato dal comando `run` del container (D-119) e dallo strumento locale
tests/integrazione/local_folder_ingestion.py. Non sa nulla di cartelle, S3 o giri: riceve
un `DocumentInput` (chiave reale, nome, tipo, programma e byte), restituisce gli artefatti. Il
modello arriva con `ModelBackend`.
"""

import hashlib
import json
import logging
import re
from collections import Counter
from collections.abc import Callable
from contextlib import ExitStack, suppress
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import cached_property
from pathlib import Path, PurePosixPath
from typing import Any, Literal, Self

from ingestion.checks import check_reasons, record_status
from ingestion.config import Settings
from ingestion.document_card import CARD_FIELDS, card_of
from ingestion.document_markdown import (
    NO_FIGURES_NOTE,
    OLD_WORD_NOTE,
    PDF_NOTE,
    WORD_NOTE,
    MarkdownBlock,
    MarkdownDocument,
    MarkdownSection,
    document_from_pages,
)
from ingestion.extractors import dr as dr_mod
from ingestion.extractors import sp as sp_mod
from ingestion.extractors import tm as tm_mod
from ingestion.extractors.adapters import (
    TypedExtractor,
    dr_extractor,
    sp_extractor,
    tm_extractor,
)
from ingestion.extractors.dr import is_procedure_title
from ingestion.extractors.rdr import (
    EXTRACTOR as RDR_EXTRACTOR,
)
from ingestion.extractors.rdr import (
    PROMPT_VERSION as RDR_PROMPT_VERSION,
)
from ingestion.extractors.rdr import (
    TEXT_PROMPT_VERSION as RDR_TEXT_PROMPT_VERSION,
)
from ingestion.extractors.rdr import (
    RdrExtractor,
    RdrModelOutput,
    RdrResult,
    RdrSettings,
    build_record,
    check_rdr,
    decision_request,
    parse_rdr_no,
    pipeline_version,
    slice_decision,
)
from ingestion.extractors.repair import RepairExtraction, check_repair, extract_repair
from ingestion.extractors.repair_context import settled_by_document
from ingestion.extractors.repair_doubts import MAX_GAPS, CloserLook, left_over_readings
from ingestion.extractors.repair_native import NATIVE_VERSION, native_page
from ingestion.extractors.repair_numbers import settle_numbers
from ingestion.extractors.repair_reader import (
    PROMPT_VERSION as REPAIR_PROMPT_VERSION,
)
from ingestion.extractors.repair_reader import (
    TEXT_PROMPT_VERSION as REPAIR_TEXT_PROMPT_VERSION,
)
from ingestion.extractors.repair_reader import (
    RepairPageInput,
    RepairPageReport,
    RepairReader,
    RepairReadSettings,
)
from ingestion.extractors.repair_verify import page_frame, text_only_over_scan
from ingestion.figures import FIGURE_KINDS, add_figures
from ingestion.figures import PROMPT_VERSION as FIGURES_PROMPT_VERSION
from ingestion.llm import (
    MODEL_FAILURES,
    ModelSettings,
    failure_reason,
)
from ingestion.models import (
    CheckLevel,
    CheckResult,
    Contract,
    DecisionTextSource,
    DocType,
    DocumentRef,
    ExtractionRecord,
    Family,
    PageOutcome,
    PageProfile,
    PageReadError,
    PageResult,
    PageSource,
    PageText,
    Program,
    RdrDetectedType,
    RdrExtraction,
    RdrSection,
    RdrSectionPage,
    RdrTemplate,
    ReasonCode,
    RecordStatus,
    SourceFile,
    SourceRef,
    UnreadableDocument,
    VersionKind,
    VersionRef,
)
from ingestion.pages import map_pages, one_at_a_time, remembered
from ingestion.pipeline import read_pages, run_batch
from ingestion.readers.doc import read_doc
from ingestion.readers.docx import DocxContent, DocxParagraph, is_heading_style, read_docx
from ingestion.readers.pdf import NAME as PDF_READER
from ingestion.readers.pdf import PdfReader, PdfSession
from ingestion.readers.visual import PROMPT_VERSION as VISUAL_PROMPT_VERSION
from ingestion.readers.visual import (
    TABLE_PROMPT_VERSION,
    TABLE_ROWS_PROMPT_VERSION,
    VisualReadSettings,
)
from ingestion.readers.visual_pdf import VisualPdfReader, VisualPdfSession
from ingestion.verify.cross_read import PROMPT_VERSION as CROSS_PROMPT_VERSION
from ingestion.verify.cross_read import (
    CrossReader,
    CrossReadSettings,
    Reading,
    majority,
    reading_of_page_text,
)
from ingestion.verify.page_numbers import by_page

log = logging.getLogger(__name__)

# Bump when the conversion changes: stored documents with another value are redone.
CONVERTER_VERSION = "local-1"
# Key prefix given to run_batch/identify: only the file name after it matters. The record then
# gets the real key of the source (`DocumentInput.key`).
_INPUT_PREFIX = "offline-input/"

ArtifactKind = Literal["json", "markdown"]
ArtifactStatus = Literal["complete", "incomplete", "unavailable", "failed"]


class RepairRecord(Contract):
    """JSON envelope for RN and RI: their extraction type is not part of `ExtractionRecord`
    (spec I09 DI09-10 A, D-54), so it stays here and the store contract is untouched."""

    document: DocumentRef
    extraction: RepairExtraction
    checks: list[CheckResult]
    status: RecordStatus
    reasons: list[ReasonCode]


@dataclass(frozen=True)
class DocumentInput:
    """One source document: its real key (S3 key or local relative path), the file name with
    extension (it decides the reader), type, program and bytes."""

    key: str
    name: str
    doc_type: DocType  # DR_PROC for the Word procedures
    program: Program
    data: bytes = field(repr=False)
    # The JSON in use of this same file, when another run already read it (RN and RI only).
    previous: bytes | None = field(default=None, repr=False)


@dataclass(frozen=True)
class DocumentArtifacts:
    """Risultati dell'elaborazione di un documento: record, markdown e limiti."""

    record: "ExtractionRecord | RepairRecord | None"
    markdown: MarkdownDocument | None
    unavailable: tuple[ArtifactKind, ...]
    limitations: tuple[str, ...] = ()


Artifacts = DocumentArtifacts  # first name of the class, kept for the callers


@dataclass(frozen=True)
class ModelBackend:
    """Model client and settings for the document types whose JSON needs the model. The two
    text-only options send no page image for pages with a sound native text layer: RDR decision
    pages (table cells instead) and RN/RI pages (`text_only_page`). With `cross_client`, pages
    without a native proof get a second, independent reading (D-115). With `third_client`, a
    better model reads again only the pages of RN, RI and RDR still in doubt. With `pdf_first`,
    the simple RN/RI pages are taken from the PDF text and never reach the model. With `figures`,
    the drawings and photos of RN, RI and RDR are read too (`ingestion.figures`)."""

    client: Any
    settings: ModelSettings
    dpi: int = 200
    rdr_text_only: bool = False
    repair_text_only: bool = False
    cross_client: Any = None
    cross_settings: ModelSettings | None = None
    third_client: Any = None
    third_settings: ModelSettings | None = None
    pages_at_once: int = 1  # RN, RI and scanned RDR: pages asked to the model together
    pdf_first: bool = False
    figures: bool = False

    @property
    def clients(self) -> tuple[Any, ...]:
        """Tutti i modelli accesi: spesa, tetto e risposte già pagate valgono per ognuno."""
        return tuple(client for client in (self.client, self.cross_client, self.third_client)
                     if client is not None)

    @property
    def different(self) -> tuple[str, Any] | None:
        """Un modello diverso dal primo, se c'è: lo stesso sbaglia due volte nello stesso modo, non
        è una conferma."""
        for client, settings in ((self.cross_client, self.cross_settings),
                                 (self.third_client, self.third_settings)):
            if client is not None and settings is not None and (
                    settings.model_id != self.settings.model_id):
                return settings.model_id, client
        return None

    @property
    def cross(self) -> CrossReadSettings | None:
        """Restituisce le impostazioni della seconda lettura, o None se non è attiva."""
        if self.cross_client is None or self.cross_settings is None:
            return None
        return CrossReadSettings(model=self.cross_settings, dpi=self.dpi)

    def cross_reader(self, render: Callable[[int], bytes]) -> CrossReader | None:
        """Crea il lettore della seconda lettura per la funzione di resa pagina data."""
        cross = self.cross
        return None if cross is None else CrossReader(self.cross_client, cross, render=render)


def bedrock_backend(model_id: str, *, ledger_path: str | None, run_id: str | None = None,
                    spend_cap_usd: float | None = None, rdr_text_only: bool = True,
                    repair_text_only: bool = False, cross_model_id: str | None = None,
                    third_model_id: str | None = None, region: str | None = None,
                    pages_at_once: int = 1, pdf_first: bool = False,
                    figures: bool = False) -> ModelBackend:
    """Real Bedrock clients. Main and second reading share settings, ledger and run label: one
    cap, one run cost. RDR text only is the production default; the local bench passes its own
    value."""
    from ingestion.llm import ModelClient

    common: dict[str, Any] = {"spend_ledger_path": ledger_path, "run_id": run_id}
    if spend_cap_usd is not None:
        common["spend_cap_usd"] = spend_cap_usd
    if region is not None:
        common["region"] = region
    settings = ModelSettings(model_id=model_id, **common)
    cross_settings = cross_client = None
    if cross_model_id:
        cross_settings = ModelSettings(model_id=cross_model_id, **common)
        cross_client = ModelClient.from_settings(cross_settings)
    third_settings = third_client = None
    if third_model_id:
        third_settings = ModelSettings(model_id=third_model_id, **common)
        third_client = ModelClient.from_settings(third_settings)
    return ModelBackend(ModelClient.from_settings(settings), settings,
                        rdr_text_only=rdr_text_only, repair_text_only=repair_text_only,
                        cross_client=cross_client, cross_settings=cross_settings,
                        third_client=third_client, third_settings=third_settings,
                        pages_at_once=pages_at_once, pdf_first=pdf_first, figures=figures)


# Types with a run_batch extractor wired here. The factory gets the backend and, for TM, a
# function that renders a page as PNG (the page image goes to the model with the text).
MODEL_EXTRACTORS: dict[DocType, Callable[..., TypedExtractor]] = {
    DocType.SP: lambda b, render: sp_extractor(b.client, model_id=b.settings.model_id),
    DocType.TM: lambda b, render: tm_extractor(b.client, model_id=b.settings.model_id,
                                               render=render),
    # DR PDF only: the Word procedures (DR_PROC) never reach the model.
    DocType.DR: lambda b, render: dr_extractor(b.client, b.settings),
}
# RDR, RN and RI have their own extractors (see `_rdr_record`, `_repair_record`).
MODEL_KINDS = frozenset(MODEL_EXTRACTORS) | {DocType.RDR, DocType.RN, DocType.RI}
# Types whose JSON is made without the model.
OFFLINE_KINDS = frozenset({DocType.SPM, DocType.RM, DocType.DR_PROC})
# Prompts whose results are tagged by the model id alone: records made with them stay valid.
UNTAGGED_PROMPTS = frozenset({RDR_PROMPT_VERSION, REPAIR_PROMPT_VERSION})
# Visual reading prompt of the scanned pages, by type: the SP tables need every column under
# its own header (TABLE_PROMPT_VERSION); the other types keep the first prompt.
VISUAL_PROMPTS: dict[DocType, str] = {DocType.SP: TABLE_PROMPT_VERSION}
# SP tables (closed list, D-54) read with the row rule of v4. FPI stays on v3: its reading was
# accepted by the person on 17/11 and its prompt must not change without a new validation.
SP_VISUAL_PROMPTS: dict[str, str] = {"fpi": TABLE_PROMPT_VERSION,
                                     "cleaning_swab_etch": TABLE_ROWS_PROMPT_VERSION}


def visual_prompt(kind: DocType, name: str) -> str:
    """Visual reading prompt for a document: by type, and for SP by table (from the name)."""
    if kind is DocType.SP:
        parsed = sp_mod.parse_sp_name(PurePosixPath(name).stem)
        if isinstance(parsed, sp_mod.SpName) and parsed.table_id in SP_VISUAL_PROMPTS:
            return SP_VISUAL_PROMPTS[parsed.table_id]
    return VISUAL_PROMPTS.get(kind, VISUAL_PROMPT_VERSION)


def model_tag(kind: DocType, backend: ModelBackend) -> str:
    """What a stored JSON was made with: the model, plus the prompt (and the page image for TM)
    when that prompt changed after the first runs. A different tag redoes the document once."""
    rdr = RDR_TEXT_PROMPT_VERSION if backend.rdr_text_only else RDR_PROMPT_VERSION
    repair = REPAIR_TEXT_PROMPT_VERSION if backend.repair_text_only else REPAIR_PROMPT_VERSION
    sp_visual = "+".join(sorted(set(SP_VISUAL_PROMPTS.values())))
    prompt = {DocType.SP: f"{sp_mod.PROMPT_VERSION}+{sp_visual}",
              DocType.TM: f"{tm_mod.PROMPT_VERSION}+img",
              DocType.DR: dr_mod.PROMPT_VERSION, DocType.RDR: rdr,
              DocType.RN: repair, DocType.RI: repair}[kind]
    model = backend.settings.model_id
    tag = model if prompt in UNTAGGED_PROMPTS else f"{model}+{prompt}"
    if backend.cross is not None:  # a store made without the second reading is redone once
        tag += f"+{CROSS_PROMPT_VERSION}.{backend.cross.model.model_id}"
    if backend.third_settings is not None and kind in {DocType.RN, DocType.RI, DocType.RDR}:
        tag += f"+again.{backend.third_settings.model_id}"
    if backend.pdf_first and kind in {DocType.RN, DocType.RI}:
        tag += f"+{NATIVE_VERSION}"
    if backend.figures and kind in FIGURE_KINDS:
        tag += f"+{FIGURES_PROMPT_VERSION}"
    return tag


class _RecordCapture:
    def __init__(self) -> None:
        self.record: ExtractionRecord | None = None

    def get(self, key: str) -> ExtractionRecord | None:
        return None

    def put(self, key: str, record: ExtractionRecord) -> bool:
        self.record = record
        return True


def _ej200_ref(document: DocumentInput) -> DocumentRef:
    data = document.data
    sha = hashlib.sha256(data).hexdigest()
    return DocumentRef(
        doc_type=document.doc_type, doc_code=f"sha256-{sha[:12]}", scope=None,
        version=VersionRef(kind=VersionKind.issue, label="unknown", ordinal=(0,)),
        family=Family.EJ200, family_source=None,
        source=SourceRef(program=document.program, key=document.key,
                         size_bytes=len(data), sha256=sha))


def _with_source_key(record: ExtractionRecord | None, key: str) -> ExtractionRecord | None:
    """run_batch saw the placeholder key: the record gets the real key of the source."""
    if record is None:
        return None
    source = record.document.source.model_copy(update={"key": key})
    return record.model_copy(update={
        "document": record.document.model_copy(update={"source": source})})


def _structured_record(document: DocumentInput, backend: ModelBackend | None = None) -> tuple[
        "ExtractionRecord | RepairRecord | None", tuple[str, ...]]:
    kind, data = document.doc_type, document.data
    if backend is not None and kind is DocType.RDR:
        record, reasons = _rdr_record(document, backend)
        if backend.figures and record is not None:
            record = _with_figures(record, document.data, backend)
        # A file without RDR content in an RDR folder (certificate, data module): the EJ200
        # publication policy withholds it (folder_type_mismatch); the report says so too.
        detected = getattr(getattr(record, "extraction", None), "detected_type", None)
        if detected is RdrDetectedType.OTHER:
            reasons += ("folder_type_mismatch",)
        return record, reasons
    if backend is not None and kind in {DocType.RN, DocType.RI}:
        return _repair_record(document, backend)
    store = _RecordCapture()
    settings = Settings(
        program=document.program, store_root=Path("unused-store"), source_prefix=_INPUT_PREFIX,
        supported_types=frozenset({DocType.DR if kind is DocType.DR_PROC else kind}))
    reader: PdfReader | VisualPdfReader = PdfReader()
    extractors = None
    with ExitStack() as stack:
        if backend is not None and kind in MODEL_EXTRACTORS:
            reader = VisualPdfReader(backend.client, VisualReadSettings(
                model=backend.settings, dpi=backend.dpi,
                prompt_version=visual_prompt(kind, document.name)),
                cross_client=backend.cross_client, cross=backend.cross)
            render = None
            if kind is DocType.TM:  # the plate matrix needs the page image, not only the text
                renderer = stack.enter_context(PdfSession(data))
                render = lambda number: renderer.render_png(number, backend.dpi)  # noqa: E731
            extractors = {kind: MODEL_EXTRACTORS[kind](backend, render)}
        report = run_batch(
            [SourceFile(key=_INPUT_PREFIX + document.name, data=data)],
            settings=settings, reader=reader, store=store, clock=lambda: datetime.now(UTC),
            extractors=extractors)
    outcome = report.files[0]
    reasons = tuple(r.code.value for r in outcome.reasons)
    if outcome.error_type:
        reasons += (f"structured_error:{outcome.error_type}",)
    return _with_source_key(store.record, document.key), reasons


def _with_figures(record: ExtractionRecord, data: bytes,
                  backend: ModelBackend) -> ExtractionRecord:
    """L'RDR con quello che dicono i suoi disegni e le sue foto."""
    extraction = record.extraction
    if not isinstance(extraction, RdrExtraction):
        return record
    with PdfReader().open(data) as session:
        pages = add_figures(extraction.pages, None, one_at_a_time(
            lambda what, *args: getattr(session, what)(*args)), backend)
    return record.model_copy(update={"extraction": extraction.model_copy(
        update={"pages": pages})})


def _rdr_record(document: DocumentInput, backend: ModelBackend) -> tuple[
        ExtractionRecord | None, tuple[str, ...]]:
    """RDR has its own extractor (decision pages + page images), outside `run_batch`."""
    data = document.data
    ref = _ej200_ref(document)
    settings = _rdr_settings(backend)
    try:
        with PdfSession(data) as session, _RdrPages(data, backend) as pages:
            result = RdrExtractor(
                backend.client, settings,
                render=lambda number: session.render_png(number, backend.dpi),
                table_text=lambda number: table_rows_text(session.read_native(number)),
                read_page=pages.read, better=backend.third_client,
            ).extract(ref, data)
            if result.extraction is not None and any(
                    page.outcome is PageOutcome.failed for page in result.extraction.pages):
                # Pages without a text layer (scans): the extractor cannot read them. The scan
                # path always sends the page images, whatever the option for native pages.
                return _rdr_scan_record(ref, data, backend,
                                        RdrSettings(model_id=settings.model_id), pages)
    except UnreadableDocument:
        return None, ("unreadable_pdf",)
    if result.failure is not None:
        return None, (result.failure.reason.value,)
    record = build_record("local", ref, pipeline_version(settings), result)
    return record, tuple(reason.value for reason in result.reasons)


class _RdrPages:
    """The pages of an RDR: native where there is text, read by the model elsewhere. A page is
    asked once, also when the document then goes through the scan path."""

    def __init__(self, data: bytes, backend: ModelBackend) -> None:
        self._data, self._backend = data, backend
        self._stack = ExitStack()
        self._read: dict[int, PageResult] = {}

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self._stack.close()

    @cached_property
    def _session(self) -> VisualPdfSession:
        backend = self._backend
        reader = VisualPdfReader(backend.client, VisualReadSettings(model=backend.settings,
                                                                    dpi=backend.dpi),
                                 cross_client=backend.cross_client, cross=backend.cross)
        return self._stack.enter_context(reader.open(self._data))

    def _better(self) -> VisualPdfSession | None:
        """Il modello più bravo, per le pagine che il primo non legge o non legge bene."""
        backend = self._backend
        if backend.third_client is None or backend.third_settings is None:
            return None
        return self._session.with_model(backend.third_client, VisualReadSettings(
            model=backend.third_settings, dpi=backend.dpi))

    def _look(self, number: int, profile: PageProfile) -> PageResult:
        """La pagina dall'immagine; se resta in dubbio la rilegge il modello più bravo, e vale la
        sua lettura quando la seconda lettura è d'accordo o quando la prima non c'è."""
        first = self._session.read_visual(number, profile)
        if first.outcome not in {PageOutcome.failed, PageOutcome.needs_review}:
            return first
        better = self._better()
        if better is None:
            return first
        again = better.read_visual(number, profile)
        if first.text is not None and again.text is not None and not (
                _has_words(first.text) or _has_words(again.text)):
            # Una foto senza scritte: per tutti e due i modelli non c'è niente da leggere.
            return again.model_copy(update={"outcome": PageOutcome.cross_checked, "reasons": []})
        if again.outcome not in {PageOutcome.failed, PageOutcome.needs_review}:
            return again
        if again.text is None:
            return first
        # Tre letture: ogni dato del modello più bravo deve averlo visto anche il primo, in una
        # delle sue due letture.
        settings = self._backend.third_settings
        same = settings is not None and self._session.second_model == settings.model_id
        second = "same_model" if same else self._session.second_reading(number)
        others = [*([] if first.text is None else [reading_of_page_text(first.text)]),
                  *([second] if isinstance(second, Reading) else [])]
        if not others:
            return again.model_copy(update={"in_doubt": [f"seconda lettura: {second}"]})
        verdict = majority(reading_of_page_text(again.text), others)
        if verdict.agree:
            return again.model_copy(update={"outcome": PageOutcome.cross_checked, "reasons": []})
        return again.model_copy(update={"in_doubt": left_over_readings(verdict)})

    @cached_property
    def _profiles(self) -> dict[int, PageProfile]:
        return {profile.page_number: profile for profile in self._session.analyze_pages()}

    def read(self, number: int) -> PageResult:
        """One page."""
        found = self._read.get(number)
        if found is None:
            profile = self._profiles.get(number)
            if profile is None:
                return _lost_page(number)
            text = None
            if profile.has_text:
                with suppress(PageReadError):
                    text = self._session.read_native(number)
            found = (self._look(number, profile) if text is None
                     else PageResult(page_number=number, outcome=PageOutcome.native, text=text))
            self._read[number] = found
        return found

    def all(self) -> list[PageResult]:
        """Every page of the document."""
        _ = self._profiles  # prima delle pagine insieme: si calcola una volta sola
        return map_pages(self.read, range(1, self._session.page_count + 1),
                         self._backend.pages_at_once)


def _has_words(text: PageText) -> bool:
    return bool(text.lines or text.cells or text.header_footer or text.deleted_text)


def _rdr_settings(backend: ModelBackend) -> RdrSettings:
    if backend.rdr_text_only:
        return RdrSettings(model_id=backend.settings.model_id, send_images=False,
                           prompt_version=RDR_TEXT_PROMPT_VERSION)
    return RdrSettings(model_id=backend.settings.model_id)


def table_rows_text(layer: PageText) -> str:
    """Table cells of a native page, one table row per line (cells joined by " | "); the text
    lines when the page has no ruled table."""
    rows: dict[tuple[int, int], list[str]] = {}
    for cell in sorted(layer.cells, key=lambda c: (c.table_index, c.row, c.col)):
        rows.setdefault((cell.table_index, cell.row), []).append(cell.text.replace("\n", " "))
    if not rows:
        return "\n".join(line.text for line in layer.lines)
    return "\n".join(" | ".join(row) for row in rows.values())


_RDR_TITLES = {"decision of approval nominee": RdrSection.decision,
               "description of deviation": RdrSection.description}


def rdr_scan_decision_pages(lines_by_page: dict[int, list[str]]) -> list[int]:
    """Decision pages of a transcribed RDR: from the page with the Decision title up to the next
    Description title. The titles are looked up in the transcription, so this is a heuristic."""
    pages, in_decision = [], False
    for number in sorted(lines_by_page):
        sections = {section for line in lines_by_page[number]
                    for title, section in _RDR_TITLES.items() if title in line.casefold()}
        if RdrSection.description in sections and RdrSection.decision not in sections:
            in_decision = False
        if RdrSection.decision in sections:
            in_decision = True
        if in_decision:
            pages.append(number)
    return pages


def _rdr_scan_record(ref: DocumentRef, data: bytes, backend: ModelBackend,
                     settings: RdrSettings, source: _RdrPages) -> tuple[
                         "ExtractionRecord | None", tuple[str, ...]]:
    """Scanned RDR: every page is transcribed by the model, the Decision pages are found in the
    transcription and the usual extraction call runs on them. Without an independent proof of
    the transcription the record is `needs_review`; pages confirmed by the second reading
    (`cross_checked`, D-115) count as proven."""
    pages = source.all()
    visual = [p.page_number for p in pages if p.text is not None
              and p.text.source is PageSource.visual and p.outcome is not PageOutcome.cross_checked]
    lines_by_page = {p.page_number: [line.text for line in p.text.lines]
                     for p in pages if p.text is not None}
    decision_pages = ([] if any(p.outcome is PageOutcome.failed for p in pages)
                      else rdr_scan_decision_pages(lines_by_page))
    text = "\n".join(line for n in decision_pages for line in lines_by_page[n])
    output = None
    if decision_pages:
        try:
            with PdfSession(data) as renderer:
                output = _rdr_scan_ask(backend, settings, decision_pages, text,
                                       lambda n: renderer.render_png(n, backend.dpi))
        except MODEL_FAILURES as exc:
            return None, (failure_reason(exc).value,)
    parsed = parse_rdr_no(output.rdr_no if output else None)
    submission = (output.submission_no or "").strip() if output else ""
    parts = re.sub(r"[^A-Z]", "", (output.parts_to_be_marked_with_rdr_no or "").upper()
                   ) if output else ""
    decision_text = (slice_decision(text, output.decision_start_anchor, output.decision_end_anchor)
                     if output else None)
    if output is not None and decision_text is None and backend.third_client is not None:
        with suppress(*MODEL_FAILURES), PdfSession(data) as renderer:
            better = _rdr_scan_ask(replace(backend, client=backend.third_client), settings,
                                   decision_pages, text,
                                   lambda n: renderer.render_png(n, backend.dpi))
            decision_text = slice_decision(text, better.decision_start_anchor,
                                           better.decision_end_anchor)
    extraction = RdrExtraction(
        template=RdrTemplate.unknown,
        detected_type=RdrDetectedType.RDR if decision_pages else RdrDetectedType.OTHER,
        sections=[RdrSectionPage(page_number=n, section=RdrSection.decision, counter_index=None,
                                 counter_total=None) for n in decision_pages],
        decision_pages=decision_pages, decision_text=decision_text,
        decision_text_source=(DecisionTextSource.anchors if decision_text is not None
                              else DecisionTextSource.none),
        rdr_no=parsed.rdr_no, rdr_base=parsed.rdr_base, decision_code=parsed.decision_code,
        issue_no=parsed.issue_no, submission_no=submission or None,
        parts_to_be_marked="YES" if parts == "YES" else "NO" if parts == "NO" else None,
        figures=[], pages=pages, extractor=RDR_EXTRACTOR,
        model=backend.settings.model_id if output else None,
        prompt_version=RDR_PROMPT_VERSION if output else None)
    checks = [*check_rdr(extraction),
              CheckResult(name="scan_reading", level=CheckLevel.needs_review,
                          reason=ReasonCode.fidelity_check_failed, pages=visual) if visual else
              CheckResult(name="scan_reading", level=CheckLevel.ok, reason=None)]
    result = RdrResult(extraction=extraction, checks=checks)
    record = build_record("local", ref, pipeline_version(settings), result)
    return record, tuple(reason.value for reason in result.reasons)


def _rdr_scan_ask(backend: ModelBackend, settings: RdrSettings, decision_pages: list[int],
                  text: str, render: Callable[[int], bytes]) -> Any:
    """The extraction call of `RdrExtractor`, on the transcribed text (one retry for rdr_no)."""
    output = None
    for retry in (False, True):
        request = decision_request(settings, decision_pages, text, retry=retry, render=render)
        output = backend.client.call_json(request, RdrModelOutput).value
        if (output.rdr_no or "").strip():
            break
    return output


def closer_look(backend: ModelBackend, pdf: Callable[..., Any]) -> CloserLook | None:
    """Il secondo sguardo sui dati in dubbio: c'è quando c'è la rilettura, servono due modelli
    diversi e comincia quello che legge per primo."""
    if backend.third_settings is None or backend.different is None:
        return None
    return CloserLook((backend.settings.model_id, backend.client), backend.different,
                      views=lambda number: pdf("render_views", number))


def _repair_record(document: DocumentInput, backend: ModelBackend) -> tuple[
        "RepairRecord | None", tuple[str, ...]]:
    """RN and RI: one model call per page (page image plus text layer when there is one)."""
    data = document.data
    ref = _ej200_ref(document)
    settings = RepairReadSettings(model=backend.settings, dpi=backend.dpi,
                                  image_for_native_pages=not backend.repair_text_only)
    try:
        with PdfReader().open(data) as session:
            # PDFium lavora per una pagina alla volta, qualunque cosa le si chieda.
            pdf = remembered(one_at_a_time(lambda what, *args: getattr(session, what)(*args)),
                             3 * backend.pages_at_once, {"render_png", "render_views"})

            def render(number: int) -> bytes:
                return pdf("render_png", number, backend.dpi)

            cross, again = backend.cross_reader(render), None
            if backend.third_client is not None and backend.third_settings is not None:
                again = RepairReader(
                    backend.third_client,
                    settings.model_copy(update={"model": backend.third_settings}),
                    render=render, cross=cross)
            reader = RepairReader(backend.client, settings, render=render, cross=cross,
                                  pages_at_once=backend.pages_at_once, again=again,
                                  from_pdf=(lambda item: page_from_pdf(item, pdf))
                                  if backend.pdf_first else None,
                                  closer=closer_look(backend, pdf))
            items = repair_items(session)
            reports = _with_lost_pages(reader.read_pages(items), session.page_count)
            if backend.figures:
                written = {r.result.page_number: r.markdown or "" for r in reports}
                pages = add_figures([r.result for r in reports], written, pdf, backend)
                reports = [report.model_copy(update={"result": page})
                           for report, page in zip(reports, pages, strict=True)]
            reports = _with_previous(reports, items, document.previous, reader,
                                     closer_look(backend, pdf), backend.pages_at_once)
            reports = settled_by_document(reports)
    except UnreadableDocument:
        return None, ("unreadable_pdf",)
    if not reports:
        return None, ("no_pages",)
    extraction = extract_repair(ref, reports)
    ref = ref.model_copy(update={"version": repair_version(extraction.issue)})
    checks = check_repair(ref, extraction)
    reasons = check_reasons(checks)
    record = RepairRecord(document=ref, extraction=extraction, checks=checks,
                          status=record_status(checks), reasons=reasons)
    # Warnings without a reason code (folder_type_mismatch, numbering_gaps, ...) go to the
    # report by name: they do not change the status.
    warnings = tuple(c.name for c in checks if c.level is CheckLevel.warning and c.reason is None)
    return record, tuple(reason.value for reason in reasons) + warnings


def _with_previous(reports: list[RepairPageReport], items: list[RepairPageInput],
                   previous: bytes | None, reader: RepairReader, look: CloserLook | None,
                   at_once: int) -> list[RepairPageReport]:
    """Le pagine buone perché due letture dicono lo stesso, confrontate con la lettura di prima, di
    un altro modello: i numeri diversi si guardano sul foglio. È un aiuto: se la lettura di prima
    non si capisce, le pagine restano come sono."""
    if previous is None or look is None:
        return reports
    try:
        old = json.loads(previous)
        new = {"extraction": {
            "page_markdown": {str(r.result.page_number): r.markdown or "" for r in reports},
            "pages": [r.result.model_dump(mode="json") for r in reports]}}
        if len(old["extraction"]["pages"]) != len(reports):
            return reports       # un'altra edizione: le pagine non sono le stesse
        different = {n: page.found for n, page in by_page(old, new).items()
                     if page is not None and len(page.found) <= MAX_GAPS}
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        log.warning("previous reading skipped error_type=%s", type(exc).__name__)
        return reports
    inputs = {item.page_number: item for item in items}

    def settled(report: RepairPageReport) -> RepairPageReport:
        n = report.result.page_number
        if not different.get(n):
            return report
        try:
            markdown, doubts = settle_numbers(old, new, n, different[n], look)
        except (*MODEL_FAILURES, PageReadError) as exc:
            log.warning("numbers page=%d not checked error_type=%s", n, type(exc).__name__)
            return report
        after = reader.corrected(inputs[n], report, markdown, doubts)
        log.info("numbers page=%d different=%d outcome=%s", n, len(different[n]),
                 after.detail.get("numbers", "same"))
        return after

    return map_pages(settled, reports, at_once)


def repair_items(session: PdfSession) -> list[RepairPageInput]:
    """Le pagine di un RN o RI, ognuna con il suo testo del PDF se c'è ed è buono."""
    layers: list[tuple[PageProfile, PageText | None]] = []
    stamped: dict[int, list[str]] = {}
    for profile in session.analyze_pages():
        layer = None
        with suppress(PageReadError):  # la pagina si legge come una scansione
            layer = session.read_native(profile.page_number)
        if layer is not None and (not profile.has_text or not (layer.lines or layer.cells)
                                  or text_only_over_scan(layer, profile)):
            stamped[profile.page_number] = [*layer.header_footer,
                                            *(line.text for line in layer.lines)]
            layer = None
        layers.append((profile, layer))
    frame = page_frame([layer for _profile, layer in layers])
    return [RepairPageInput(page_number=profile.page_number, profile=profile, proof=layer,
                            native_text=layer, frame=frame, page_count=session.page_count,
                            stamped=stamped.get(profile.page_number, []))
            for profile, layer in layers]


def page_from_pdf(item: RepairPageInput, pdf: Callable[..., Any]
                  ) -> tuple[RepairPageReport | None, str]:
    """La pagina senza modello, se è semplice; altrimenti il motivo. `pdf` usa il PDF aperto."""
    if item.native_text is None or item.page_number == 1:
        return None, "cover" if item.page_number == 1 else "no_text"
    try:
        return native_page(item, pdf("layout", item.page_number),
                           pdf("cross_check", item.page_number))
    except PageReadError:
        return None, "not_analysed"


def who_reads(data: bytes) -> Counter[str]:
    """Quante pagine di un RN o RI si prendono dal testo del PDF (`pdf`), e perché le altre vanno
    al modello. Non chiede niente al modello: serve a sapere prima quanto si risparmia."""
    try:
        with PdfReader().open(data) as session:
            pages = [page_from_pdf(item, lambda what, *args: getattr(session, what)(*args))
                     for item in repair_items(session)]
    except UnreadableDocument:
        return Counter(["unreadable_pdf"])
    return Counter(why or "pdf" for _page, why in pages)


def _with_lost_pages(reports: list[RepairPageReport], page_count: int) -> list[RepairPageReport]:
    """Una pagina che non si è potuta analizzare resta nel documento come non letta: le altre, già
    lette e pagate, non si buttano."""
    read = {report.result.page_number: report for report in reports}
    return [read.get(number) or RepairPageReport(result=_lost_page(number))
            for number in range(1, page_count + 1)]


def _lost_page(number: int) -> PageResult:
    return PageResult(page_number=number, outcome=PageOutcome.failed,
                      reasons=[ReasonCode.page_missing], text=None)


def repair_version(issue: str | None) -> VersionRef:
    """RN/RI edition read by the model ("01", "B"): label as read, ordinal from its digits."""
    label = (issue or "").strip()
    if not label:
        return VersionRef(kind=VersionKind.issue, label="unknown", ordinal=(0,))
    digits = re.sub(r"\D", "", label)
    return VersionRef(kind=VersionKind.issue, label=label,
                      ordinal=(int(digits),) if digits else (0,))


def _procedure_sections(content: DocxContent) -> list[MarkdownSection]:
    """Group paragraphs under the same titles used by the procedure JSON, in document order."""
    use_styles = any(is_heading_style(p.style) and p.text.strip() for p in content.paragraphs)
    sections: list[MarkdownSection] = []
    title = "Testo iniziale"
    blocks: list[MarkdownBlock] = []
    for index in range(len(content.paragraphs) + 1):
        blocks.extend(MarkdownBlock("table", rows=tuple(map(tuple, table.rows)))
                      for table in content.tables if table.after_paragraph == index)
        blocks.extend(MarkdownBlock("paragraph", text=f"[Figura {number} non esportata]")
                      for number, figure in enumerate(content.figures, 1)
                      if figure.after_paragraph == index)
        if index == len(content.paragraphs):
            break
        paragraph = content.paragraphs[index]
        if is_procedure_title(paragraph, use_styles):
            if blocks or sections:
                sections.append(MarkdownSection(title, tuple(blocks)))
            title, blocks = paragraph.text.strip(), []
        elif paragraph.text.strip():
            blocks.append(MarkdownBlock("paragraph", text=paragraph.text))
    sections.append(MarkdownSection(title, tuple(blocks)))
    return sections


class ConversionRequired(Exception):
    """Legacy Word file without readable text: it needs a conversion request (D-54), not a
    local conversion."""


def procedure_markdown(name: str, data: bytes) -> MarkdownDocument:
    """Legge una procedura (DOC o DOCX) e restituisce il documento markdown."""
    if PurePosixPath(name).suffix.casefold() == ".doc":
        legacy = read_doc(data)
        if not legacy.paragraphs:
            raise ConversionRequired
        content = DocxContent(
            paragraphs=[DocxParagraph(text=text, bold=False, style=None, num_level=None)
                        for text in legacy.paragraphs],
            tables=[], figures=[], headers=[], footers=[])
        return MarkdownDocument(name, tuple(_procedure_sections(content)),
                                notes=(OLD_WORD_NOTE,))
    content = read_docx(data)
    sections = []
    notes = [WORD_NOTE]
    if content.figures:
        notes.append(NO_FIGURES_NOTE)
    if content.headers:
        sections.append(MarkdownSection("Intestazioni", tuple(
            MarkdownBlock("paragraph", text=text) for text in content.headers)))
    sections.extend(_procedure_sections(content))
    if content.footers:
        sections.append(MarkdownSection("Piè di pagina", tuple(
            MarkdownBlock("paragraph", text=text) for text in content.footers)))
    return MarkdownDocument(name, tuple(sections), notes=tuple(notes))


def _already_read(page: PageResult) -> bool:
    """The page comes from the model or from the same PDF reader: reading it again gives it."""
    text = page.text
    return text is not None and (text.source is PageSource.visual or (
        page.outcome is PageOutcome.native and text.reader.name == PDF_READER))


def markdown_pages(record_pages: "list[PageResult] | None", data: bytes) -> list[PageResult]:
    """Pages for the document Markdown: the PDF reader's page, or the record's page where the
    model read it (visual source) or where the PDF reader has no text for it."""
    if record_pages is None:
        return read_pages(PdfReader(), data)
    if record_pages and all(_already_read(page) for page in record_pages):
        return record_pages
    try:
        native = read_pages(PdfReader(), data)
    except Exception:  # noqa: BLE001 - the record pages stay usable
        return record_pages
    own = {page.page_number: page for page in record_pages}
    if set(own) != {page.page_number for page in native}:
        return record_pages
    merged = []
    for page in native:
        mine = own[page.page_number]
        model_read = mine.text is not None and mine.text.source is PageSource.visual
        merged.append(mine if model_read or page.text is None else page.model_copy(
            update={"figures": mine.figures, "figures_unread": mine.figures_unread}))
    return merged


def build_artifacts(document: DocumentInput,
                    backend: ModelBackend | None = None) -> DocumentArtifacts:
    """JSON and Markdown of one document. The JSON of the model types needs `backend`; without
    it only the Markdown is made."""
    kind = document.doc_type
    record = None
    reasons: tuple[str, ...] = ()
    if kind in OFFLINE_KINDS or (backend is not None and kind in MODEL_KINDS):
        record, reasons = _structured_record(document, backend)
    else:
        reasons = ("structured_extraction_unavailable_offline",)
    return markdown_artifacts(kind, document.name, document.data, record, reasons)


def markdown_artifacts(kind: DocType, name: str, data: bytes,
                       record: "ExtractionRecord | RepairRecord | None",
                       reasons: tuple[str, ...] = ()) -> DocumentArtifacts:
    """The document Markdown from the source and, when there is one, its record: no model call.
    Also used to redo the Markdown of stored JSON (`--markdown-only`)."""
    try:
        if kind is DocType.DR_PROC:
            markdown = procedure_markdown(name, data)
        else:
            # Model-read pages come from the record; native pages from the PDF reader, which
            # keeps tables, headers and footers that the record's own native reading may not.
            pages = getattr(record.extraction, "pages", None) if record is not None else None
            # RN/RI: the model's structured page Markdown keeps titles next to their tables.
            structured = (getattr(record.extraction, "page_markdown", None)
                          if record is not None else None)
            markdown = document_from_pages(name, markdown_pages(pages, data), structured)
            markdown = replace(markdown, technical=(*markdown.technical, PDF_NOTE))
    except ConversionRequired:
        unavailable: tuple[ArtifactKind, ...] = ("markdown",) if record else ("markdown", "json")
        return DocumentArtifacts(record, None, unavailable, reasons + ("conversion_required",))
    except Exception as exc:
        # Preserve a valid extraction record when only the document conversion fails.
        unavailable = ("markdown",) if record else ("markdown", "json")
        return DocumentArtifacts(record, None, unavailable,
                                 reasons + (f"markdown_error:{type(exc).__name__}",))
    if record is not None:
        card = card_of(record.model_dump(mode="json", include=CARD_FIELDS))
        markdown = replace(markdown, facts=card.rows())
    return DocumentArtifacts(record, markdown, () if record else ("json",), reasons)


def load_record(kind: DocType, data: bytes) -> "ExtractionRecord | RepairRecord":
    """A stored JSON back to its record: RN/RI use the local envelope (`RepairRecord`)."""
    if kind in {DocType.RN, DocType.RI}:
        return RepairRecord.model_validate_json(data)
    return ExtractionRecord.model_validate_json(data)


def verified_assets(markdown: MarkdownDocument,
                    asset_exists: Callable[[str], bool]) -> MarkdownDocument:
    """Figure blocks whose asset is not stored become a visible placeholder and a limitation."""
    sections = []
    limitations = list(markdown.limitations)
    for section in markdown.sections:
        blocks = []
        for block in section.blocks:
            if block.kind == "asset" and not (block.asset and asset_exists(block.asset)):
                limitations.append(f"{section.locator}: una figura non è riportata.")
                blocks.append(MarkdownBlock("paragraph", text="Figura non riportata."))
                continue
            blocks.append(block)
        sections.append(replace(section, blocks=tuple(blocks)))
    return replace(markdown, sections=tuple(sections), limitations=tuple(limitations),
                   complete=markdown.complete and not limitations)


def markdown_status(artifacts: DocumentArtifacts) -> ArtifactStatus:
    """`complete` when nothing blocks the Markdown; notes and technical limits go to the report."""
    markdown = artifacts.markdown
    if markdown is None:
        return ("failed" if any(r.startswith("markdown_error:") for r in artifacts.limitations)
                else "unavailable")
    return ("complete" if markdown.complete and not markdown.limitations and markdown.sections
            else "incomplete")


def outcome_reasons(artifacts: DocumentArtifacts) -> tuple[str, ...]:
    """Raccoglie i motivi (limiti e note) da riportare nell'esito del documento."""
    markdown = artifacts.markdown
    return artifacts.limitations + ((*markdown.limitations, *markdown.notes,
                                     *markdown.technical) if markdown else ())


def artifact_statuses(artifacts: DocumentArtifacts) -> tuple[
        ArtifactStatus, ArtifactStatus, tuple[str, ...]]:
    """JSON status, Markdown status and reasons of one document, as in the run reports."""
    return ("complete" if artifacts.record is not None else "unavailable",
            markdown_status(artifacts), outcome_reasons(artifacts))
