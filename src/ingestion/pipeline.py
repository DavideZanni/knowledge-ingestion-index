"""Percorso di un file e di un giro (spec I01 §3). Ogni file e ogni pagina finiscono in uno stato
esplicito con motivo; il guasto di un file non ferma gli altri."""

import re
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime
from pathlib import PurePosixPath
from time import perf_counter

from ingestion.config import Settings
from ingestion.extractors.adapters import Extracted, extract_dr_procedure_bytes
from ingestion.extractors.dr import PROCEDURE_EXTRACTOR
from ingestion.extractors.manual import CHECKS, EXTRACTOR, check_manual, extract_manual
from ingestion.identify import dr_qualifiers_valid, identify
from ingestion.models import (
    CheckLevel,
    CheckResult,
    DocType,
    DocumentReader,
    DocumentRef,
    Evidence,
    Extraction,
    ExtractionRecord,
    FileOutcome,
    FileStatus,
    GlyphHealth,
    ManualExtraction,
    PageOutcome,
    PageReadError,
    PageResult,
    PipelineVersion,
    ReaderTemporaryError,
    ReasonCode,
    RecordStatus,
    Rejection,
    RunReport,
    SourceFile,
    StepVersion,
    StoreConflictError,
    StoreRecordInvalidError,
    UnreadableDocument,
    reason_view,
)
from ingestion.readers.doc import READER as DOC_READER
from ingestion.readers.docx import READER as DOCX_READER
from ingestion.report import build_run_report
from ingestion.store import ExtractionStore, record_key

# SPM/RM restituiscono l'estrazione; DR, SP e TM un `Extracted` (con controlli e prove propri).
Extractor = Callable[[DocumentRef, list[PageResult]], ManualExtraction | Extracted]
DEFAULT_EXTRACTORS: Mapping[DocType, Extractor] = {
    DocType.SPM: extract_manual,
    DocType.RM: extract_manual,
}


def run_batch(files: Iterable[SourceFile], *, settings: Settings, reader: DocumentReader,
              store: ExtractionStore, clock: Callable[[], datetime],
              extractors: Mapping[DocType, Extractor] | None = None) -> RunReport:
    """Elabora tutti i file ricevuti e restituisce il report del giro."""
    started_at = clock()
    files = list(files)
    base_pipeline = PipelineVersion(reader=StepVersion(name=reader.name, version=reader.version),
                                    extractor=EXTRACTOR, checks=CHECKS)
    report_pipeline = _report_pipeline_for_batch(files, settings, base_pipeline)
    outcomes = [process_file(f, settings=settings, reader=reader, store=store,
                             pipeline=base_pipeline, extractors=extractors or DEFAULT_EXTRACTORS)
                for f in files]
    return build_run_report(run_id=started_at.strftime("%Y%m%dT%H%M%S%fZ"),
                            program=settings.program, started_at=started_at,
                            finished_at=clock(), pipeline=report_pipeline,
                            inputs_total=len(files),
                            files=outcomes)


def _report_pipeline_for_batch(files: list[SourceFile], settings: Settings,
                               default: PipelineVersion) -> PipelineVersion | None:
    procedure_extensions: set[str] = set()
    has_other_pipeline = False
    for file in files:
        if not file.key.startswith(settings.source_prefix):
            continue
        name = file.key[len(settings.source_prefix):]
        extension = PurePosixPath(name).suffix.lower()
        stem = name[:-len(extension)] if extension else ""
        segments = stem.split("_") if stem else []
        middle = segments[1:-1] if len(segments) >= 3 else []
        is_dr_procedure = (
            "/" not in name
            and DocType.DR in settings.supported_types
            and extension in {".doc", ".docx"}
            and extension in settings.allowed_extensions
            and len(segments) >= 3
            and segments[0].upper() == "DR"
            and bool(segments[1])
            and dr_qualifiers_valid(middle[1:], extension)
            and re.fullmatch(r"(?i)rev\d+", segments[-1]) is not None
        )
        if is_dr_procedure:
            procedure_extensions.add(extension)
        else:
            has_other_pipeline = True
    if not procedure_extensions:
        return default
    if has_other_pipeline or len(procedure_extensions) != 1:
        return None
    return _procedure_pipeline(default, procedure_extensions.pop())


def _procedure_pipeline(pipeline: PipelineVersion, extension: str) -> PipelineVersion:
    reader_step = DOCX_READER if extension == ".docx" else DOC_READER
    return pipeline.model_copy(update={
        "reader": reader_step,
        "extractor": PROCEDURE_EXTRACTOR,
        "checks": StepVersion(name="procedure_checks", version=PROCEDURE_EXTRACTOR.version),
        "model": None,
        "prompt_version": None,
    })


def process_file(file: SourceFile, *, settings: Settings, reader: DocumentReader,
                 store: ExtractionStore, pipeline: PipelineVersion,
                 extractors: Mapping[DocType, Extractor]) -> FileOutcome:
    """Elabora un file e restituisce il suo esito, con il tempo impiegato."""
    started = perf_counter()
    try:
        done = _process(file, settings, reader, store, pipeline, extractors)
        return done.model_copy(update={"elapsed_ms": int((perf_counter() - started) * 1000)})
    except Exception as exc:  # qualunque guasto imprevisto resta confinato al file
        # Solo il tipo dell'eccezione: il messaggio può contenere testo dei documenti (DI01-10e).
        return FileOutcome(key=file.key, status=FileStatus.failed_bug,
                           reasons=[reason_view(ReasonCode.unexpected_error)],
                           error_type=type(exc).__name__)


def _process(file: SourceFile, settings: Settings, reader: DocumentReader,
             store: ExtractionStore, pipeline: PipelineVersion,
             extractors: Mapping[DocType, Extractor]) -> FileOutcome:
    ref = identify(file.key, file.data, settings, source_version_id=file.source_version_id,
                   source_etag=file.source_etag)
    if isinstance(ref, Rejection):
        return FileOutcome(key=file.key, status=FileStatus.rejected,
                           reasons=[reason_view(ref.reason)])

    def outcome(status: FileStatus, reasons: list[ReasonCode], **fields) -> FileOutcome:
        return FileOutcome(key=file.key, sha256=ref.source.sha256, document_key=ref.document_key,
                           version=ref.version, status=status,
                           reasons=[reason_view(r) for r in reasons], **fields)

    extension = PurePosixPath(file.key).suffix.lower()
    offline_procedure = ref.doc_type is DocType.DR and extension in {".doc", ".docx"}
    extractor = extractors.get(ref.doc_type)
    if offline_procedure:
        pipeline = _procedure_pipeline(pipeline, extension)
    else:
        # Estrattore, controlli, modello e prompt del tipo entrano nell'impronta (chiave).
        pipeline = pipeline.model_copy(update=getattr(extractor, "pipeline_fields", {}))
    key = record_key(settings.program, ref.doc_type, ref.source.sha256, pipeline.fingerprint)
    try:
        existing = store.get(key)
    except StoreRecordInvalidError:
        # Il record esistente non si tocca: lo controlla una persona.
        return outcome(FileStatus.failed_technical, [ReasonCode.store_record_invalid])
    if existing is not None:
        # Stessi byte e stessa pipeline: nessuna lettura e nessuna scrittura (DI01-5, -7).
        first_key = existing.document.source.key
        duplicate_of = first_key if first_key != file.key else None
        extra = [ReasonCode.duplicate_content] if duplicate_of else []
        return outcome(FileStatus(existing.status), existing.reasons + extra, record_key=key,
                       reused=True, duplicate_of=duplicate_of,
                       pages_failed=_pages_with(existing.extraction, PageOutcome.failed),
                       pages_needs_review=_pages_with(existing.extraction,
                                                      PageOutcome.needs_review))

    if offline_procedure:
        extracted = extract_dr_procedure_bytes(ref, file.data, extension)
        if extracted.extraction is None:
            return outcome(extracted.file_status or FileStatus.failed_technical,
                           extracted.reasons)
        pages = extracted.extraction.pages
    else:
        try:
            pages = read_pages(reader, file.data)
        except UnreadableDocument:
            return outcome(FileStatus.rejected, [ReasonCode.unreadable_pdf])
        except ReaderTemporaryError:
            return outcome(FileStatus.failed_technical, [ReasonCode.reader_unavailable])
        if not pages:
            return outcome(FileStatus.rejected, [ReasonCode.no_pages])

        result = extractors[ref.doc_type](ref, pages)
        extracted = result if isinstance(result, Extracted) else Extracted(
            result, check_manual(ref, result))
    extraction = extracted.extraction
    if extraction is None:
        # L'estrattore non produce record (per esempio documento senza testo): esito del file.
        return outcome(extracted.file_status or FileStatus.failed_technical, extracted.reasons)
    checks = extracted.checks + check_completeness(len(pages), extraction.pages)
    record = _record(key, ref, pipeline, extraction, checks, extracted.evidence)
    try:
        store.put(key, record)
    except StoreConflictError:
        return outcome(FileStatus.failed_bug, [ReasonCode.store_conflict])
    except OSError:
        return outcome(FileStatus.failed_technical, [ReasonCode.store_write_failed])
    # Il nome del modello c'è solo se il record è stato appena prodotto; i token non arrivano
    # ancora dagli estrattori (DI12-7 b): restano None.
    return outcome(FileStatus(record.status), record.reasons, record_key=key,
                   model=pipeline.model,
                   pages_failed=_pages_with(extraction, PageOutcome.failed),
                   pages_needs_review=_pages_with(extraction, PageOutcome.needs_review))


def read_pages(reader: DocumentReader, data: bytes) -> list[PageResult]:
    """Una PageResult per ogni pagina da 1 a page_count; [] se il lettore dice 0 pagine.
    Il lettore non è fidato: una pagina senza profilo è failed (page_missing)."""
    with reader.open(data) as session:
        profiles = {p.page_number: p for p in session.analyze_pages()}
        # Lettura visiva (I05): la offre solo una sessione che la espone.
        read_visual = getattr(session, "read_visual", None)
        results = []
        for n in range(1, session.page_count + 1):
            profile = profiles.get(n)
            if profile is None:
                results.append(_failed(n, ReasonCode.page_missing))
            elif (profile.has_text and profile.glyph_health is GlyphHealth.ok
                  and not profile.vector_text):
                try:
                    text = session.read_native(n)
                except PageReadError:
                    # Spec I05 §2: la pagina con lettura nativa fallita va alla lettura visiva.
                    if read_visual is None:
                        results.append(_failed(n, ReasonCode.native_failed,
                                               ReasonCode.visual_reading_unavailable))
                    else:
                        page = read_visual(n, profile)
                        if ReasonCode.native_failed not in page.reasons:
                            page = page.model_copy(update={
                                "reasons": [ReasonCode.native_failed, *page.reasons]})
                        results.append(page)
                else:
                    results.append(PageResult(page_number=n, outcome=PageOutcome.native,
                                              text=text))
            else:
                results.append(_failed(n, ReasonCode.visual_reading_unavailable)
                               if read_visual is None else read_visual(n, profile))
        return results


def check_completeness(page_count: int, pages: list[PageResult]) -> list[CheckResult]:
    """Controlla che le pagine siano tutte lette e numerate; restituisce i controlli falliti."""
    failed = [p.page_number for p in pages if p.outcome is PageOutcome.failed]
    numbered = [p.page_number for p in pages] == list(range(1, page_count + 1))
    if failed or not numbered:
        return [CheckResult(name="completeness", level=CheckLevel.block,
                            reason=ReasonCode.pages_failed, pages=failed)]
    return [CheckResult(name="completeness", level=CheckLevel.ok, reason=None)]


def _record(key: str, ref: DocumentRef, pipeline: PipelineVersion,
            extraction: Extraction, checks: list[CheckResult],
            evidence: list[Evidence]) -> ExtractionRecord:
    levels = {c.level for c in checks}
    page_outcomes = {p.outcome for p in extraction.pages}
    if CheckLevel.block in levels or PageOutcome.failed in page_outcomes:
        status = RecordStatus.blocked
    elif CheckLevel.needs_review in levels or PageOutcome.needs_review in page_outcomes:
        status = RecordStatus.needs_review
    else:
        status = RecordStatus.ok
    reasons = list(dict.fromkeys(
        c.reason for c in checks if c.reason is not None and c.level is not CheckLevel.ok))
    return ExtractionRecord(record_key=key, document=ref, pipeline=pipeline, extraction=extraction,
                            evidence=evidence, checks=checks, status=status,
                            complete=(PageOutcome.failed not in page_outcomes
                                      and not getattr(extraction, "legacy_incomplete", False)),
                            reasons=reasons)


def _failed(page_number: int, *reasons: ReasonCode) -> PageResult:
    return PageResult(page_number=page_number, outcome=PageOutcome.failed, reasons=list(reasons),
                      text=None)


def _pages_with(extraction: Extraction, outcome: PageOutcome) -> list[int]:
    return [p.page_number for p in extraction.pages if p.outcome is outcome]
