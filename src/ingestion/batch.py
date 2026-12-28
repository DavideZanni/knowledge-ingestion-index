"""Giro settimanale in un solo task (D-119): elenca la sorgente, salta i file già elaborati,
elabora gli altri in parallelo e scrive per ogni documento Markdown e JSON nella sua cartella,
`file_ingestion/<programma>/<tipo>/<documento>/` (D-103), più il report del giro.

Regole portate dal banco di prova locale (D-104…D-109): una nuova revisione sostituisce la
precedente, una revisione più vecchia è ignorata, due file diversi con lo stesso nome e la stessa
revisione sono un conflitto, gli stessi byte in più chiavi si leggono e si pagano una volta.
Nei log e nel report entrano chiavi, codici e conteggi, mai il testo dei documenti.
"""

import hashlib
import json
import logging
import os
import pickle
import re
import sys
import tempfile
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from contextlib import AbstractContextManager, nullcontext
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any, Protocol

from ingestion.answers import AnswerBook
from ingestion.document_markdown import render_document_markdown
from ingestion.documents import (
    CONVERTER_VERSION,
    MODEL_KINDS,
    Artifacts,
    ArtifactStatus,
    DocumentInput,
    ModelBackend,
    build_artifacts,
    markdown_status,
    model_tag,
    outcome_reasons,
    verified_assets,
)
from ingestion.knowledge.run import publish_run_index
from ingestion.llm import (
    SPEND_CAP_MAX_USD,
    ModelClient,
    ModelSettings,
    call_context,
    ledger_totals,
)
from ingestion.lock import RunLock
from ingestion.lock import RunLocked as RunLocked  # usato da chi lancia il giro
from ingestion.models import DocType, PageOutcome, Program, ReasonCode
from ingestion.night import (
    MAX_FAILED_SHARE,
    NightConfigError,
    NightSettings,
    Progress,
    estimate_document_usd,
    failed_share,
    install_stop_signals,
)
from ingestion.notify import Notification, Notifier
from ingestion.pool import WorkerPool
from ingestion.publish.snapshot import Listing, StoredObject
from ingestion.run_summary import SAME_NAME_PDF, headline, in_words, overview, to_look_at
from ingestion.source import ListingInterrupted, ObjectInfo, SourceBucket
from ingestion.store import serialize_record

log = logging.getLogger("ingestion.batch")

EXIT_OK, EXIT_INCOMPLETE, EXIT_CONFIG = 0, 1, 2
KNOWLEDGE_OK = frozenset({"published", "unchanged"})
MODEL_DOWN = ReasonCode.model_unavailable.value
STOP_SPEND_CAP, STOP_INTERRUPTED = "spend_cap", "interrupted"
# A document that fails this many times is left alone until its file, the model or the converter
# changes: otherwise it is paid again at every run. A model that does not answer does not count.
MAX_DOCUMENT_ATTEMPTS = 3
MAX_WORKERS = 32
NOTE_READERS = 10  # as many as the connections of one S3 client

# Origins of the two programs (02 §2, infra Rules): the listing never leaves them.
CIVIL_PREFIX = "Manufacturing AI/landing_area/"
EJ200_FOLDERS = {"Manufacturing AI/raw/RDR - ": DocType.RDR,
                 "Manufacturing AI/raw/RN/": DocType.RN,
                 "Manufacturing AI/raw/EF/": DocType.RI}
# QA sample: original-layout copies plus the separate RM/manuali/ input (D-140).
# Its output goes only to SAMPLE_OUTPUT_PREFIX.
ORIGIN_ROOT = "Manufacturing AI/"
SAMPLE_ROOT = "Manufacturing AI/ingestion-v2-test-qa/"
SAMPLE_OUTPUT_PREFIX = "Manufacturing AI/ingestion-v2-test-qa-output/"
CIVIL_SAMPLE_MANUALS = f"{SAMPLE_ROOT}RM/manuali/"
CIVIL_SAMPLE_PREFIXES = tuple(f"{SAMPLE_ROOT}{t}/landing_area/"
                              for t in ("DR", "RM", "SP", "SPM", "TM")) + (
                                  CIVIL_SAMPLE_MANUALS,)
EJ200_SAMPLE_PREFIXES = (f"{SAMPLE_ROOT}RDR/raw/RDR - ", f"{SAMPLE_ROOT}RN/raw/RN/",
                         f"{SAMPLE_ROOT}RI/raw/EF/")
_CIVIL_TYPES = {"SPM": DocType.SPM, "MANUAL": DocType.RM, "SP": DocType.SP, "TM": DocType.TM}
REVISION_RE = re.compile(r"(?i)(?P<name>.+)_rev(?P<number>\d+)")
# Same models and region as Cycle Validation v2: read from the environment, never written here.
REQUIRED_MODEL_ENV = ("INGESTION_MODEL_ID", "INGESTION_CROSS_MODEL_ID", "INGESTION_MODEL_REGION")


# --- Configurazione ------------------------------------------------------------------------------


class RunConfigError(ValueError):
    """Configurazione del giro non valida; il messaggio riporta solo il nome della variabile."""


@dataclass(frozen=True)
class RunConfig:
    """Impostazioni di un giro: programma e prefissi dei sorgenti da leggere."""

    program: Program
    source_prefixes: tuple[str, ...]
    workers: int = 1
    model_id: str | None = None
    cross_model_id: str | None = None
    # D-117 punto 2.1: RDR a solo testo come comportamento normale (stesse decisioni, metà costo).
    rdr_text_only: bool = True
    repair_text_only: bool = False
    spend_cap_usd: float = SPEND_CAP_MAX_USD  # per run (D-120): a new ledger at every run
    region: str | None = None  # required by from_env; None only in tests without a real client
    lock_stale: timedelta = timedelta(hours=24)
    in_flight_per_worker: int = 2
    pages_at_once: int = 1  # pages of one document asked to the model together
    # Real runs: also one worker is a separate process, so a broken file cannot stop the run.
    separate_process: bool = False
    # A document above this time is stopped (its process is closed) and counts as failed.
    document_timeout: timedelta = timedelta(hours=2)
    # Types to work in this run; None = all. The others keep the result they have, and the index
    # is always built with everything.
    only: frozenset[DocType] | None = None
    # Night run started by notte.py (D-146); None = the usual day run, unchanged.
    night: NightSettings | None = None

    def __post_init__(self) -> None:
        civil = self.program is Program.civil
        origins = {CIVIL_PREFIX} if civil else set(EJ200_FOLDERS)
        sample = set(CIVIL_SAMPLE_PREFIXES if civil else EJ200_SAMPLE_PREFIXES)
        prefixes = set(self.source_prefixes)
        # Either the origins or the QA sample of the program, never both.
        if not prefixes or not (prefixes <= origins or prefixes <= sample):
            raise RunConfigError("invalid INGESTION_SOURCE_PREFIXES")
        if not 1 <= self.workers <= MAX_WORKERS:
            raise RunConfigError("invalid INGESTION_RUN_WORKERS")
        if not 1 <= self.pages_at_once <= MAX_WORKERS:
            raise RunConfigError("invalid INGESTION_PAGE_WORKERS")
        for name, model in (("INGESTION_MODEL_ID", self.model_id),
                            ("INGESTION_CROSS_MODEL_ID", self.cross_model_id)):
            if model is not None and not model.startswith("eu."):
                raise RunConfigError(f"invalid {name}")
        if self.cross_model_id and not self.model_id:
            raise RunConfigError("invalid INGESTION_CROSS_MODEL_ID")
        # Cap and region are checked here, not in the worker processes at the first document.
        if not 0 < self.spend_cap_usd <= SPEND_CAP_MAX_USD:
            raise RunConfigError("invalid INGESTION_MODEL_SPEND_CAP_USD")
        if self.region is not None and not self.region.startswith("eu-"):
            raise RunConfigError("invalid INGESTION_MODEL_REGION")

    @classmethod
    def from_env(cls, program: Program, environ: Mapping[str, str]) -> "RunConfig":
        """The container's keys (infra template): source prefixes, models, region, cap and
        workers. Models and region are those of Cycle Validation v2 and have no default in the
        code: a missing one stops the start with its name. The second reading is always on
        (D-123). RDR text only, RN/RI with images and the lock timeout are fixed in the code."""
        for name in REQUIRED_MODEL_ENV:
            if not (environ.get(name) or "").strip():
                raise RunConfigError(f"missing {name}")
        try:
            night = NightSettings.from_env(environ)
        except NightConfigError as exc:
            raise RunConfigError(str(exc)) from None
        try:
            prefixes = tuple(p for p in environ.get("INGESTION_SOURCE_PREFIXES", "").split(",")
                             if p)
            cap = environ.get("INGESTION_MODEL_SPEND_CAP_USD")
            return cls(
                program=program, source_prefixes=prefixes,
                # Almost all the time is waiting for the model: four documents together, four
                # pages each. The night run keeps one of each when nothing is set.
                workers=int(environ.get("INGESTION_RUN_WORKERS") or ("1" if night else "4")),
                pages_at_once=int(environ.get("INGESTION_PAGE_WORKERS")
                                  or ("1" if night else "4")),
                model_id=environ["INGESTION_MODEL_ID"].strip(),
                cross_model_id=environ["INGESTION_CROSS_MODEL_ID"].strip(),
                region=environ["INGESTION_MODEL_REGION"].strip(),
                spend_cap_usd=float(cap) if cap else SPEND_CAP_MAX_USD, night=night,
                separate_process=True)
        except RunConfigError:
            raise
        except ValueError:
            raise RunConfigError("invalid run configuration") from None


def selected_types(program: Program, names: str) -> frozenset[DocType]:
    """«RDR» or «RN,RI» as written after `--only`; the folder DR has PDFs and Word procedures."""
    kinds = (set(EJ200_FOLDERS.values()) if program is Program.ej200
             else {*_CIVIL_TYPES.values(), DocType.DR})
    try:
        chosen = {DocType(name.strip().upper()) for name in names.split(",")}
    except ValueError:
        raise RunConfigError("invalid --only") from None
    if not chosen <= kinds:
        raise RunConfigError("invalid --only")
    return frozenset(chosen | ({DocType.DR_PROC} if DocType.DR in chosen else set()))


def model_tags(config: RunConfig) -> dict[DocType, str]:
    """What the JSON of each model type is made with in this run; empty without a model."""
    if config.model_id is None:
        return {}
    cross = ModelSettings(model_id=config.cross_model_id) if config.cross_model_id else None
    backend = ModelBackend(client=None, settings=ModelSettings(model_id=config.model_id),
                           rdr_text_only=config.rdr_text_only,
                           repair_text_only=config.repair_text_only,
                           cross_client=object() if cross else None, cross_settings=cross)
    return {kind: model_tag(kind, backend) for kind in MODEL_KINDS}


# --- Porte ---------------------------------------------------------------------------------------


class OutputStore(Protocol):
    """Archivio degli output (S3 sotto il prefisso del progetto)."""

    def get(self, key: str) -> StoredObject | None:
        """Legge l'oggetto con la chiave data; restituisce None se non esiste."""
        ...

    def put(self, key: str, data: bytes) -> str:
        """Scrive i byte alla chiave data e restituisce l'etag."""
        ...

    def put_if_absent(self, key: str, data: bytes) -> str | None:
        """Scrive solo se la chiave non esiste; restituisce l'etag o None se esiste già."""
        ...

    def put_if_match(self, key: str, data: bytes, etag: str) -> str | None:
        """Scrive solo se l'etag corrente coincide; restituisce il nuovo etag o None."""
        ...

    def list(self, prefix: str) -> Listing:
        """Elenca gli oggetti sotto il prefisso dato."""
        ...  # knowledge index: versions to check and prune


BackendFactory = Callable[[], ModelBackend | None]


@dataclass(frozen=True)
class RunServices:
    """Servizi esterni usati dal giro: sorgente, archivio di uscita, orologio e simili."""

    source: SourceBucket
    store: OutputStore
    # Called once per worker process: with more than one worker it must be picklable.
    backend_factory: BackendFactory
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))
    # D-120: the run report also goes out as a notification (SNS topic, e.g. an email); None = off.
    notifier: Notifier | None = None
    # Shown before the report key in the notification (e.g. "s3://<bucket>/<store prefix>").
    report_location: str = ""


RunFactory = Callable[[RunConfig, str, str], RunServices]  # config, run_id, ledger path


# --- Riconoscimento delle chiavi -----------------------------------------------------------------


@dataclass(frozen=True)
class SourceDocument:
    """Un documento trovato nel sorgente, con il suo tipo (se riconosciuto)."""

    info: ObjectInfo
    doc_type: DocType | None
    reason: str | None = None

    @property
    def name(self) -> str:
        """Nome del file, senza la cartella."""
        return PurePosixPath(self.info.key).name


def origin_key(key: str) -> str:
    """The original a QA sample copy stands for; any other key is returned unchanged."""
    if not key.startswith(SAMPLE_ROOT):
        return key
    return ORIGIN_ROOT + key[len(SAMPLE_ROOT):].partition("/")[2]


def classify_key(info: ObjectInfo, program: Program) -> SourceDocument:
    """Tipo dal layout reale del bucket: civile piatto in
    landing_area con il tipo nel prefisso del nome; EJ200 per cartella (RDR - <fonte>/…, RN/,
    EF/ = RI), dove la cartella è autorevole (D-81). Le copie QA seguono il layout originale,
    salvo RM/manuali/, riservato ai file MANUAL_."""
    key = origin_key(info.key)
    suffix = PurePosixPath(key).suffix.casefold()
    kind: DocType | None
    if program is Program.civil:
        is_qa_manual = info.key.startswith(CIVIL_SAMPLE_MANUALS)
        rest = (info.key[len(CIVIL_SAMPLE_MANUALS):] if is_qa_manual
                else key[len(CIVIL_PREFIX):] if key.startswith(CIVIL_PREFIX) else None)
        if rest is None:
            return SourceDocument(info, None, "unknown_folder")
        if "/" in rest:
            return SourceDocument(info, None, "in_subfolder")
        marker = rest.split("_", 1)[0].upper()
        if is_qa_manual and marker != "MANUAL":
            return SourceDocument(info, None, "unknown_document_type")
        if marker == "DR":
            kind = DocType.DR if suffix == ".pdf" else DocType.DR_PROC
        else:
            kind = _CIVIL_TYPES.get(marker)
        if kind is None:
            return SourceDocument(info, None, "unknown_document_type")
    else:
        kind = next((k for prefix, k in EJ200_FOLDERS.items() if key.startswith(prefix)), None)
        if kind is None:
            return SourceDocument(info, None, "unknown_folder")
    allowed = {".doc", ".docx"} if kind is DocType.DR_PROC else {".pdf"}
    if suffix not in allowed:
        return SourceDocument(info, None, "unsupported_extension")
    return SourceDocument(info, kind)


def document_identity(name: str) -> tuple[str, int | None]:
    """Folder/file name of a document: the file name without extension and `_revN`."""
    stem = PurePosixPath(name).stem
    match = REVISION_RE.fullmatch(stem)
    base, revision = (match["name"], int(match["number"])) if match else (stem, None)
    base = _safe_segment(base)
    if not base:
        raise ValueError("unnamed_document")
    return base, revision


def _safe_segment(text: str) -> str:
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", text).strip(" .")


def source_subpath(document: SourceDocument) -> str:
    """RDR keep their source and subfolders (`FONTE_1/RDR CODICE_1 - HS/`): the same RDR name
    can belong to different files of different sources or subfolders, so the name alone does
    not identify the document. Other types: flat, nothing to add."""
    if document.doc_type is not DocType.RDR:
        return ""
    prefix = next(p for p, kind in EJ200_FOLDERS.items() if kind is DocType.RDR)
    parts = [_safe_segment(part)
             for part in origin_key(document.info.key)[len(prefix):].split("/")[:-1]]
    return "".join(f"{part}/" for part in parts if part)


def type_folder(kind: DocType) -> str:
    """Restituisce il nome della cartella di uscita per il tipo di documento."""
    return "dr" if kind is DocType.DR_PROC else kind.value.lower()


# --- Esiti ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class DocumentOutcome:
    """Esito dell'elaborazione di un singolo documento."""

    source: str
    doc_type: str | None
    json: ArtifactStatus
    markdown: ArtifactStatus
    status: str | None = None  # stato del record (ok, needs_review, blocked)
    reasons: tuple[str, ...] = ()
    error_type: str | None = None
    bundle: str | None = None
    duplicate_of: str | None = None
    skipped: str | None = None
    # The new result was worse (nothing, or blocked): the previous JSON stays in use.
    kept: bool = False
    # The JSON in use was made from an older file: the index marks its entries.
    old_edition: bool = False
    new: bool = False  # never seen before this run
    cost_usd: float = 0.0


@dataclass(frozen=True)
class RunReport:
    """Rapporto finale di un giro: esiti dei documenti e stato complessivo."""

    run_id: str
    program: Program
    started_at: str
    finished_at: str
    listing_complete: bool
    outcomes: list[DocumentOutcome]
    cost_usd: float = 0.0
    model_calls: int = 0
    # Knowledge index published at the end of the run (codes and counts only); None = not built.
    knowledge: dict[str, Any] | None = None
    stopped: str | None = None  # reason code of a run that did not start every document
    removed: tuple[str, ...] = ()  # in the source at the previous run, not today

    @property
    def counts(self) -> dict[str, int]:
        """Conta gli esiti dei documenti per stato di JSON e markdown."""
        counts = Counter(f"{kind}_{getattr(o, kind)}" for o in self.outcomes
                         for kind in ("json", "markdown"))
        counts.update(f"status_{o.status}" for o in self.outcomes if o.status)
        counts["inputs"] = len(self.outcomes)
        counts["duplicates"] = sum(o.duplicate_of is not None for o in self.outcomes)
        counts["skipped"] = sum(o.skipped is not None for o in self.outcomes)
        counts["failed"] = sum("failed" in (o.json, o.markdown) for o in self.outcomes)
        if kept := sum(o.kept for o in self.outcomes):
            counts["kept"] = kept
        return dict(sorted(counts.items()))

    @property
    def complete(self) -> bool:
        """Dice se il giro è completo: elenco intero, ogni documento lavorato, il modello ha
        sempre risposto e l'indice è in uno stato valido."""
        knowledge_ok = (self.knowledge is None
                        or self.knowledge.get("status") in KNOWLEDGE_OK)
        undone = any(o.kept or (o.skipped is None and MODEL_DOWN in o.reasons)
                     for o in self.outcomes)
        return (self.listing_complete and self.counts["failed"] == 0 and knowledge_ok
                and self.stopped is None and not undone)


# --- Lavoro di un processo -----------------------------------------------------------------------


@dataclass(frozen=True)
class Job:
    """Lavoro da eseguire su un documento (anche in un altro processo)."""

    key: str
    doc_type: DocType
    name: str
    data: bytes
    program: Program = Program.civil
    answers: bytes | None = None  # paid answers of a previous run that did not finish it


@dataclass(frozen=True)
class JobResult:
    """Risultato di un lavoro: JSON e markdown prodotti, con stati e motivi."""

    json: bytes | None
    markdown: bytes | None
    json_status: ArtifactStatus
    markdown_status: ArtifactStatus
    status: str | None
    reasons: tuple[str, ...]
    error_type: str | None = None
    pages_failed: int | None = None
    model_down: bool = False  # the model did not answer: not the document's fault
    cap_reached: bool = False  # spend cap: the result is cut short and must not be written
    cost_usd: float = 0.0
    answers: bytes | None = None  # paid answers to store; None = nothing to change


_BACKEND: ModelBackend | None = None


def _init_worker(factory: BackendFactory) -> None:
    global _BACKEND  # noqa: PLW0603 - one backend per worker process (PDFium is not thread-safe)
    _BACKEND = factory()


def run_job(job: Job, backend: ModelBackend | None = None) -> JobResult:
    """Esegue un lavoro sul documento e restituisce il risultato, anche in caso di errore."""
    backend = backend if backend is not None else _BACKEND
    before = _spent(backend)
    book = AnswerBook(job.answers)
    for client in (backend.client, backend.cross_client) if backend is not None else ():
        if isinstance(client, ModelClient):
            client.answers = book
    try:
        with call_context(doc=job.key):
            artifacts = build_artifacts(
                DocumentInput(key=job.key, name=job.name, doc_type=job.doc_type,
                              program=job.program, data=job.data), backend)
        capped = job.doc_type in MODEL_KINDS and any(
            getattr(client, "cap_reached", False)
            for client in (backend.client, backend.cross_client)) if backend else False
        return replace(_serialize(artifacts), cap_reached=capped,
                       cost_usd=round(_spent(backend) - before, 6),
                       answers=book.dump(_failed_pages(artifacts)))
    except Exception as exc:  # noqa: BLE001 - solo il tipo, mai il messaggio
        return JobResult(None, None, "unavailable", "failed", None,
                         ("file_processing_failed",), type(exc).__name__,
                         cost_usd=round(_spent(backend) - before, 6), answers=book.dump(()))


def _failed_pages(artifacts: Artifacts) -> set[int]:
    pages = getattr(getattr(artifacts.record, "extraction", None), "pages", None)
    return {page.page_number for page in pages or [] if page.outcome is PageOutcome.failed}


def _spent(backend: ModelBackend | None) -> float:
    """What the clients of this process have spent so far: one document at a time works here."""
    return 0.0 if backend is None else sum(
        getattr(client, "cost_usd", 0.0) for client in (backend.client, backend.cross_client))


def _serialize(artifacts: Artifacts) -> JobResult:
    if artifacts.markdown is not None:  # figures are not exported to the store
        artifacts = replace(artifacts, markdown=verified_assets(artifacts.markdown,
                                                                lambda _: False))
    record = artifacts.record
    reasons = outcome_reasons(artifacts)
    pages = getattr(getattr(record, "extraction", None), "pages", None)
    down = any(ReasonCode.model_unavailable in page.reasons for page in pages or [])
    if down and MODEL_DOWN not in reasons:
        reasons = (*reasons, MODEL_DOWN)
    return JobResult(
        json=serialize_record(record) if record is not None else None,
        markdown=(render_document_markdown(artifacts.markdown).encode("utf-8")
                  if artifacts.markdown is not None else None),
        json_status="complete" if record is not None else "unavailable",
        markdown_status=markdown_status(artifacts),
        status=str(record.status) if record is not None else None,
        reasons=reasons,
        pages_failed=(None if pages is None
                      else sum(page.outcome is PageOutcome.failed for page in pages)),
        model_down=MODEL_DOWN in reasons)


class _InlinePool:
    """One worker: no process, the backend lives here (tests and small runs)."""

    def __init__(self, factory: BackendFactory) -> None:
        self._backend = factory()

    def submit(self, job: Job) -> Future:
        future: Future = Future()
        future.set_result(run_job(job, self._backend))
        return future

    def close(self, cancel: bool = False) -> None:
        pass


class _ProcessPool:
    """Separate processes: a document that kills its own does not touch the others."""

    def __init__(self, factory: BackendFactory, config: RunConfig) -> None:
        self._pool = WorkerPool(_init_worker, (factory,), config.workers,
                                time_limit_s=config.document_timeout.total_seconds())

    def submit(self, job: Job) -> Future:
        return self._pool.submit(run_job, job)

    def close(self, cancel: bool = False) -> None:
        # Stopped run: the documents in progress are abandoned (no note: the next run redoes
        # them); waiting for them could take longer than the time given to stop.
        self._pool.close(cancel=cancel)


def _pool(config: RunConfig, factory: BackendFactory) -> _InlinePool | _ProcessPool:
    if not _can_travel(factory) or (config.workers == 1 and not config.separate_process):
        return _InlinePool(factory)
    return _ProcessPool(factory, config)


def _can_travel(factory: BackendFactory) -> bool:
    """True when the factory can be sent to another process."""
    try:
        pickle.dumps(factory)
    except Exception:  # noqa: BLE001 - any refusal: the work stays in this process
        return False
    return True


# --- Il giro -------------------------------------------------------------------------------------


@dataclass
class _Plan:
    document: SourceDocument
    folder: str
    name: str
    revision: int | None
    note: dict | None = None
    sha256: str | None = None


class Run:
    """Un giro di ingestion: blocca, legge i sorgenti, elabora, scrive e rilascia."""

    def __init__(self, config: RunConfig, services: RunServices, run_id: str) -> None:
        self.config = config
        self.services = services
        self.run_id = run_id
        self.store = services.store
        self.tags = model_tags(config)
        self.outcomes: dict[str, DocumentOutcome] = {}
        self.lock = RunLock(self.store, f"state/{config.program.value}/run.lock", run_id,
                            services.clock, config.lock_stale)
        self.progress: Progress | None = None  # night run only
        self.stopped: str | None = None  # run stopped before the end (reason code)
        self.answers: frozenset[str] = frozenset()  # files with paid answers of past runs
        self.unread_notes = 0  # documents whose previous result is unknown: no index without it

    def _set(self, key: str, outcome: DocumentOutcome) -> None:
        self.outcomes[key] = outcome
        if self.progress is not None:
            self.progress.finish(key)

    # -- lucchetto --
    def acquire(self) -> None:
        """Prende il blocco del giro; fallisce se un altro giro lo tiene."""
        self.lock.acquire()

    def release(self) -> None:
        """Rilascia il blocco, solo se è ancora di questo giro."""
        self.lock.release()

    # -- elenco --
    def list_sources(self) -> tuple[list[SourceDocument], bool]:
        """Elenca i documenti dei prefissi sorgente; restituisce anche se l'elenco è completo."""
        documents: list[SourceDocument] = []
        for prefix in self.config.source_prefixes:
            try:
                for info in self.services.source.list(prefix):
                    if info.key.endswith("/"):  # folder marker, not a document
                        continue
                    documents.append(classify_key(info, self.config.program))
            except ListingInterrupted:
                return documents, False
        return sorted(documents, key=lambda d: d.info.key), True

    def removed(self, documents: Iterable[SourceDocument]) -> tuple[str, ...]:
        """Documents of the previous run that are not in the source any more. Only for the
        report: a problem here never stops the run."""
        key = f"state/{self.config.program.value}/documents.json"
        today = sorted(d.info.key for d in documents if d.doc_type is not None)
        try:
            stored = self.store.get(key)
            self.store.put(key, json.dumps(today, ensure_ascii=False).encode("utf-8"))
            before = json.loads(stored.data) if stored is not None else []
            return tuple(sorted(set(before) - set(today)))
        except Exception as exc:  # noqa: BLE001
            log.warning("document list not compared error_type=%s", type(exc).__name__)
            return ()

    def _note_key(self, folder: str, name: str) -> str:
        return f"{folder}/{name}.source.json"

    def _read_note(self, folder: str, name: str) -> dict | None:
        stored = self.store.get(self._note_key(folder, name))
        if stored is None:
            return None
        try:
            note = json.loads(stored.data)
        except ValueError:
            return None
        return note if isinstance(note, dict) else None

    # -- decisione per un documento --
    def _same_file(self, plan: _Plan, seen: Mapping[str, Any], *, by_etag: bool) -> bool:
        info = plan.document.info
        if by_etag:
            return (info.etag is not None and seen.get("source_key") == info.key
                    and seen.get("etag") == info.etag)
        return seen.get("sha256") == plan.sha256

    def _tag(self, plan: _Plan) -> str | None:
        kind = plan.document.doc_type
        return self.tags.get(kind) if kind is not None else None

    def _failures(self, plan: _Plan, *, by_etag: bool) -> int:
        """How many times this same file already failed with this model and converter."""
        attempt = (plan.note or {}).get("attempt")
        if (not isinstance(attempt, dict) or attempt.get("converter") != CONVERTER_VERSION
                or attempt.get("model") != self._tag(plan)
                or not self._same_file(plan, attempt, by_etag=by_etag)):
            return 0
        count = attempt.get("count")
        return count if isinstance(count, int) else 0

    def _skip_reason(self, plan: _Plan, *, by_etag: bool) -> str | None:
        note, kind = plan.note, plan.document.doc_type
        assert kind is not None
        if self._failures(plan, by_etag=by_etag) >= MAX_DOCUMENT_ATTEMPTS:
            return "failed_before"
        if note is None or note.get("converter") != CONVERTER_VERSION:
            return None
        stored = note.get("revision")
        if plan.revision is not None and isinstance(stored, int) and stored > plan.revision:
            return "older_revision"
        tag = self.tags.get(kind)
        has_model = tag is None or note.get("model") == tag
        blocked = note.get("status") == "blocked"
        # A blocked record (pages not read) is retried by a run that can do better.
        retry = blocked and (tag is not None or kind not in MODEL_KINDS)
        if not has_model or retry:
            return None
        return "unchanged" if self._same_file(plan, note, by_etag=by_etag) else None

    def _outcome(self, plan: _Plan, **fields: Any) -> DocumentOutcome:
        kind = plan.document.doc_type
        base = {"source": plan.document.info.key, "doc_type": kind.value if kind else None,
                "json": "unavailable", "markdown": "unavailable", "bundle": plan.folder}
        return DocumentOutcome(**{**base, **fields})

    def _known(self, plan: _Plan, skipped: str | None, **fields: Any) -> DocumentOutcome:
        """The outcome already on S3, from the note of the last good run."""
        note = plan.note or {}
        attempt = note.get("attempt")
        old = (isinstance(attempt, dict) and note.get("json") == "complete"
               and attempt.get("sha256") != note.get("sha256")
               and self._same_file(plan, attempt, by_etag=True))
        base = {"json": note.get("json", "unavailable"),
                "markdown": note.get("markdown", "unavailable"),
                "status": note.get("status"), "skipped": skipped, "old_edition": old}
        return self._outcome(plan, **{**base, **fields})

    def _broken(self, plan: _Plan, reason: str, error: Exception) -> DocumentOutcome:
        """A file that could not be worked: the previous JSON stays in use when there is one."""
        note = plan.note or {}
        if note.get("json") == "complete":
            return self._known(plan, None, kept=True, reasons=(reason,),
                               error_type=type(error).__name__,
                               old_edition=not self._same_file(plan, note, by_etag=True))
        return self._outcome(plan, json="failed", markdown="failed", reasons=(reason,),
                             error_type=type(error).__name__)

    def plan(self, documents: list[SourceDocument]) -> list[_Plan]:
        """One candidate per document folder: the highest revision; the others are outcomes."""
        groups: dict[str, list[_Plan]] = {}
        for document in documents:
            if document.doc_type is None:
                self.outcomes[document.info.key] = DocumentOutcome(
                    document.info.key, None, "unavailable", "unavailable",
                    reasons=(document.reason or "unsupported",))
                continue
            try:
                name, revision = document_identity(document.name)
            except ValueError:
                self.outcomes[document.info.key] = DocumentOutcome(
                    document.info.key, document.doc_type.value, "unavailable", "unavailable",
                    reasons=("unnamed_document",))
                continue
            folder = (f"file_ingestion/{self.config.program.value}/"
                      f"{type_folder(document.doc_type)}/{source_subpath(document)}{name}")
            groups.setdefault(folder.casefold(), []).append(
                _Plan(document, folder, name, revision))
        chosen = []
        for members in groups.values():
            members.sort(key=lambda p: (p.revision if p.revision is not None else -1,
                                        p.document.doc_type is not DocType.DR_PROC,
                                        p.document.info.key))
            top = members[-1]
            for other in members[:-1]:
                if (other.revision == top.revision
                        and (other.document.doc_type, top.document.doc_type)
                        == (DocType.DR_PROC, DocType.DR)):
                    # The same DR as PDF and as Word: the PDF is used, nothing went wrong.
                    self.outcomes[other.document.info.key] = self._outcome(
                        other, skipped=SAME_NAME_PDF)
                    continue
                same_revision = other.revision == top.revision
                self.outcomes[other.document.info.key] = self._outcome(
                    other, json="failed" if same_revision else "unavailable",
                    markdown="failed" if same_revision else "unavailable",
                    reasons=("name_conflict",) if same_revision else (),
                    skipped=None if same_revision else "older_revision")
            chosen.append(top)
        return chosen

    # -- scrittura --
    def _failed(self, plan: _Plan, result: JobResult) -> bool:
        """The document has no usable JSON although this run can make one, or is blocked."""
        makes_json = self._tag(plan) is not None or plan.document.doc_type not in MODEL_KINDS
        return (result.status == "blocked" or result.markdown_status == "failed"
                or (result.json is None and makes_json))

    def _worse(self, plan: _Plan, result: JobResult) -> bool:
        """The stored JSON is better than the new result."""
        before = plan.note or {}
        if before.get("json") != "complete" or not self._failed(plan, result):
            return False
        if result.json is None or before.get("status") != "blocked":
            return result.json is None or result.status == "blocked"
        unread = before.get("pages_failed")
        return (before.get("sha256") == plan.sha256 and isinstance(unread, int)
                and result.pages_failed is not None and result.pages_failed > unread)

    def _attempt(self, plan: _Plan, result: JobResult) -> dict[str, Any]:
        """What failed and how many times, to stop paying for a file that never works."""
        info = plan.document.info
        count = self._failures(plan, by_etag=False) + (0 if result.model_down else 1)
        return {"sha256": plan.sha256, "source_key": info.key, "etag": info.etag,
                "converter": CONVERTER_VERSION, "model": self._tag(plan), "count": count,
                "run_id": self.run_id}

    def _put_note(self, plan: _Plan, note: Mapping[str, Any]) -> None:
        self.store.put(self._note_key(plan.folder, plan.name),
                       (json.dumps(note, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))

    def _keep(self, plan: _Plan, result: JobResult) -> DocumentOutcome:
        """Leaves the previous files in place and writes only the failed attempt."""
        note = plan.note or {}
        self._put_note(plan, {**note, "attempt": self._attempt(plan, result)})
        return self._known(plan, None, kept=True, reasons=result.reasons,
                           error_type=result.error_type,
                           old_edition=note.get("sha256") != plan.sha256)

    def write(self, plan: _Plan, result: JobResult) -> DocumentOutcome:
        """Scrive i file prodotti per un documento e restituisce il suo esito. Un risultato
        peggiore di quello che c'è già non lo sostituisce."""
        if self._worse(plan, result):
            return self._keep(plan, result)
        outcome = self._outcome(plan, json=result.json_status, markdown=result.markdown_status,
                                status=result.status, reasons=result.reasons,
                                error_type=result.error_type)
        # The note is the completion marker, written last. The previous note never matches the
        # new source (other ETag or sha256), so a crash before it makes the next run redo the
        # document. A file this run does not produce keeps its previous content: the note's
        # `files` lists the current ones and the index reads only complete JSON.
        written = []
        for kind, data, suffix in (("json", result.json, ".json"),
                                   ("markdown", result.markdown, ".md")):
            if data is None:
                continue
            key = f"{plan.folder}/{plan.name}{suffix}"
            try:
                self.store.put(key, data)
                written.append(f"{plan.name}{suffix}")
            except Exception as exc:  # noqa: BLE001 - solo il tipo
                failed: dict[str, Any] = {kind: "failed"}
                outcome = replace(outcome, **failed,
                                  reasons=outcome.reasons + (f"{kind}_output_failed",),
                                  error_type=type(exc).__name__)
        if "failed" not in (outcome.json, outcome.markdown):
            info = plan.document.info
            tag = self._tag(plan)
            note: dict[str, Any] = {
                    "converter": CONVERTER_VERSION, "sha256": plan.sha256,
                    "revision": plan.revision, "doc_type": outcome.doc_type,
                    "source_key": info.key, "etag": info.etag, "version_id": info.version_id,
                    "json": outcome.json, "markdown": outcome.markdown, "files": written,
                    # Only when the JSON was actually obtained: otherwise the next run retries.
                    "model": tag if outcome.json == "complete" else None,
                    "status": outcome.status, "pages_failed": result.pages_failed,
                    "run_id": self.run_id}
            if self._failed(plan, result):
                note["attempt"] = self._attempt(plan, result)
            self._put_note(plan, note)
        elif result.markdown_status == "failed":  # the file, not the storage
            self._put_note(plan, {**(plan.note or {}), "attempt": self._attempt(plan, result)})
        return outcome

    def _refresh_note(self, plan: _Plan, skipped: str) -> None:
        """Same bytes under a new ETag (rewritten upload): the next run skips without reading."""
        note = dict(plan.note or {})
        info = plan.document.info
        if skipped == "failed_before":  # these bytes are those of the attempt, not of the JSON
            note["attempt"] = {**note["attempt"], "source_key": info.key, "etag": info.etag}
        else:
            note.update({"source_key": info.key, "etag": info.etag,
                         "version_id": info.version_id})
        plan.note = note
        self._put_note(plan, note)

    # -- risposte già pagate --
    def _answers_key(self, sha256: str | None) -> str:
        return f"state/{self.config.program.value}/answers/{sha256}.json"

    def _list_answers(self) -> frozenset[str]:
        """The files with paid answers; without them the pages are only asked again."""
        if not self.tags:
            return frozenset()
        try:
            return frozenset(self.store.list(self._answers_key("")[:-len(".json")]).keys)
        except Exception as exc:  # noqa: BLE001
            log.warning("paid answers not listed error_type=%s", type(exc).__name__)
            return frozenset()

    def _read_answers(self, plan: _Plan) -> bytes | None:
        key = self._answers_key(plan.sha256)
        if key not in self.answers:
            return None
        try:
            stored = self.store.get(key)
            return stored.data if stored is not None else None
        except Exception as exc:  # noqa: BLE001
            log.warning("paid answers not read error_type=%s", type(exc).__name__)
            return None

    def _put_answers(self, plan: _Plan, result: JobResult) -> None:
        if result.answers is None:
            return
        try:
            self.store.put(self._answers_key(plan.sha256), result.answers)
        except Exception as exc:  # noqa: BLE001
            log.warning("paid answers not stored error_type=%s", type(exc).__name__)

    # -- esecuzione --
    def execute(self, plans: list[_Plan]) -> None:
        """Elabora i documenti pianificati, saltando i duplicati, e scrive gli esiti."""
        self.answers = self._list_answers()
        first_by_sha: dict[str, str] = {}
        duplicates: list[tuple[_Plan, str]] = []
        pending: dict[Future, _Plan] = {}
        night, progress = self.config.night, self.progress
        # Night: one document per worker, so a submitted document is a running document.
        per_worker = 1 if night is not None else self.config.in_flight_per_worker
        window = self.config.workers * per_worker
        if night is None:
            # Long documents first: a long one started last would keep the run waiting alone.
            plans = sorted(plans, key=lambda plan: -(plan.document.info.size or 0))
        pool = _pool(self.config, self.services.backend_factory)
        inline = isinstance(pool, _InlinePool)
        heartbeat: AbstractContextManager[None] = (
            progress.heartbeat() if progress is not None and inline
            else nullcontext())
        interrupted = True
        readers = ThreadPoolExecutor(NOTE_READERS)
        try:
            with heartbeat:
                notes = [readers.submit(self._read_note, p.folder, p.name) for p in plans]
                for index, plan in enumerate(plans):
                    if self.lock.lost:  # another run works on the same folders
                        self.stopped = "lock_lost"
                        break
                    key = plan.document.info.key
                    try:
                        self.unread_notes += 1
                        plan.note = notes[index].result()
                        self.unread_notes -= 1
                        only = self.config.only
                        skipped = ("not_selected"
                                   if only is not None and plan.document.doc_type not in only
                                   else self._skip_reason(plan, by_etag=True))
                        if skipped is not None:
                            self._set(key, self._known(plan, skipped))
                            if plan.note and plan.note.get("sha256"):
                                first_by_sha.setdefault(plan.note["sha256"], key)
                            continue
                        read = self.services.source.read(
                            key, version_id=plan.document.info.version_id)
                        plan.sha256 = hashlib.sha256(read.data).hexdigest()
                        original = first_by_sha.setdefault(plan.sha256, key)
                        if original != key:
                            duplicates.append((plan, original))
                            continue
                        skipped = self._skip_reason(plan, by_etag=False)
                        if skipped is not None:
                            self._refresh_note(plan, skipped)
                            self._set(key, self._known(plan, skipped))
                            continue
                        assert plan.document.doc_type is not None
                        if (self.stopped == STOP_SPEND_CAP
                                and plan.document.doc_type in MODEL_KINDS):
                            self._set(key, self._known(plan, STOP_SPEND_CAP))
                            continue
                        if progress is not None:
                            estimate = estimate_document_usd(read.data)
                            if progress.over_cap(estimate):
                                # Not started: no note, the next run does it.
                                self.stopped = "night_cap"
                                progress.not_started(len(plans) - index)
                                log.error("night spend cap reached run_id=%s", self.run_id)
                                break
                            progress.start(key, plan.document.doc_type.value, estimate)
                        future = pool.submit(Job(key, plan.document.doc_type,
                                                 plan.document.name, read.data,
                                                 self.config.program,
                                                 self._read_answers(plan)))
                        pending[future] = plan
                    except Exception as exc:  # noqa: BLE001 - il guasto resta confinato al file
                        self._set(key, self._broken(plan, "file_processing_failed", exc))
                    while len(pending) >= window:
                        self._collect(pending)
                while pending:
                    self._collect(pending)
            interrupted = False
        finally:
            readers.shutdown(cancel_futures=True)
            pool.close(cancel=interrupted)
        for plan, original in duplicates:
            first = self.outcomes.get(original)
            kind = plan.document.doc_type.value if plan.document.doc_type else None
            reasons = ("duplicate_content",) + (
                (f"duplicate_type_differs:{first.doc_type}",)
                if first and first.doc_type != kind else ())
            self._set(plan.document.info.key, self._outcome(
                plan, json=first.json if first else "unavailable",
                markdown=first.markdown if first else "unavailable",
                status=first.status if first else None, reasons=reasons,
                duplicate_of=original, bundle=first.bundle if first else None))

    def _collect(self, pending: dict[Future, _Plan]) -> None:
        night = self.config.night
        # Night with worker processes: wake up at the heartbeat to keep the progress file alive.
        timeout = night.heartbeat_s if night is not None else None
        done, _ = wait(pending, timeout=timeout, return_when=FIRST_COMPLETED)
        for future in done:
            self._finish(pending.pop(future), future)
        if self.progress is not None:
            self.progress.beat()

    def _finish(self, plan: _Plan, future: Future) -> None:
        try:
            result = future.result()
        except Exception as exc:  # noqa: BLE001 - processo caduto: fallisce solo questo file
            result = JobResult(None, None, "unavailable", "failed", None,
                               ("file_processing_failed",), type(exc).__name__)
        self._put_answers(plan, result)
        if result.cap_reached:
            # The spend cap cut this document short: nothing is written, the next run does it.
            if self.stopped is None:
                self.stopped = STOP_SPEND_CAP
                log.error("spend cap reached run_id=%s", self.run_id)
            self._set(plan.document.info.key, self._known(plan, STOP_SPEND_CAP,
                                                          cost_usd=result.cost_usd))
            return
        try:
            outcome = self.write(plan, result)
        except Exception as exc:  # noqa: BLE001
            outcome = self._broken(plan, "output_failed", exc)
        self._set(plan.document.info.key, replace(outcome, new=plan.note is None,
                                                  cost_usd=result.cost_usd))

def knowledge_bundles(outcomes: Iterable[DocumentOutcome]) -> list[str]:
    """Document folders whose JSON is current: the documents of today's source."""
    return sorted({o.bundle for o in outcomes
                   if o.bundle and o.duplicate_of is None
                   and o.skipped not in {"older_revision", SAME_NAME_PDF}
                   and o.json == "complete"})


def broken_share(outcomes: Iterable[DocumentOutcome]) -> float:
    """Share of the documents this run could not process at all (process or storage failure).
    A document read only in part is not here: it is published as incomplete."""
    documents = [o for o in outcomes if o.doc_type is not None]
    broken = sum("file_processing_failed" in o.reasons or "output_failed" in o.reasons
                 for o in documents)
    return broken / len(documents) if documents else 0.0


def publish_knowledge(store: OutputStore, program: Program, outcomes: Iterable[DocumentOutcome],
                      run_id: str, report_key: str) -> dict[str, Any]:
    """Builds and publishes the knowledge index (knowledge/<program>/current.json). A failure
    never stops the run: it is reported (type and check code only) and the pointer stays."""
    outcomes = list(outcomes)
    try:
        result = publish_run_index(
            store, program.value, knowledge_bundles(outcomes), version=run_id,
            old_editions={o.bundle for o in outcomes if o.old_edition and o.bundle})
        store.put(report_key, result.report_markdown.encode("utf-8"))
        return {**result.summary, "report": report_key}
    except Exception as exc:  # noqa: BLE001 - l'indice non cambia l'elaborazione dei documenti
        log.error("knowledge index failed run_id=%s error_type=%s", run_id, type(exc).__name__)
        failed: dict[str, Any] = {"status": "failed", "error_type": type(exc).__name__}
        if isinstance(exc, ValueError):  # build checks: a code, never document text
            failed["code"] = str(exc)[:200]
        return failed


def _knowledge_lines(knowledge: Mapping[str, Any] | None) -> list[str]:
    if not knowledge:
        return []
    status = knowledge.get("status")
    if status not in KNOWLEDGE_OK:
        detail = knowledge.get("code") or knowledge.get("error_type") or ""
        return [f"- Stato: {status}" + (f" ({detail})" if detail else "")]
    lines = [f"- Stato: {status}, versione {knowledge.get('version')}"]
    lines.append("- " + ", ".join(f"{name} {knowledge.get(name, 0)}" for name in (
        "documents", "tasks", "tags", "sheets", "dr", "conflicts", "not_read")))
    if knowledge.get("report"):
        lines.append(f"- Rapporto: {knowledge['report']}")
    return lines


def render_report(report: RunReport) -> str:
    """Trasforma il rapporto del giro in testo markdown."""
    lines = [f"# Giro di ingestion {report.run_id}", "", *overview(report),
             f"- Programma: {report.program.value}",
             f"- Inizio: {report.started_at}", f"- Fine: {report.finished_at}",
             f"- Elenco della sorgente completo: {'sì' if report.listing_complete else 'NO'}",
             f"- Costo del modello: {report.cost_usd:.4f} USD ({report.model_calls} chiamate)",
             "", "## Conteggi", ""]
    lines.extend(f"- {key}: {value}" for key, value in report.counts.items())
    if report.knowledge is not None:
        lines.extend(["", "## Indice della conoscenza", "", *_knowledge_lines(report.knowledge)])
    attention = to_look_at(report)
    lines.extend(["", "## Da guardare", ""])
    if not attention:
        lines.append("Nessun documento.")
    for outcome in attention:
        lines.extend([f"### {json.dumps(outcome.source, ensure_ascii=True)}", "",
                      f"- Tipo: {outcome.doc_type or 'non supportato'}",
                      f"- Stato: {outcome.status or '-'}",
                      f"- JSON: {outcome.json}", f"- Markdown: {outcome.markdown}"])
        if outcome.bundle:
            lines.append(f"- Cartella: {outcome.bundle}")
        if outcome.kept or (outcome.skipped and outcome.json == "complete"):
            lines.append("- Il nuovo file non si è letto bene: resta in uso il risultato di prima")
        if outcome.skipped == "failed_before":
            lines.append(f"- Già provato {MAX_DOCUMENT_ATTEMPTS} volte: non si riprova finché il "
                         "file non cambia")
        lines.extend(f"- Motivo: {in_words(reason)}" for reason in outcome.reasons)
        if outcome.error_type:
            lines.append(f"- Errore: {outcome.error_type}")
        lines.append("")
    return "\n".join(lines) + "\n"


def _report_payload(report: RunReport) -> bytes:
    payload = {key: value for key, value in asdict(report).items() if key != "outcomes"}
    payload["program"] = report.program.value
    payload["counts"] = report.counts
    payload["outcomes"] = [asdict(o) for o in report.outcomes]
    return (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def new_run_id(now: datetime) -> str:
    """Crea l'identificativo del giro dall'ora data, in UTC."""
    return now.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def run(config: RunConfig, factory: RunFactory, *, run_id: str | None = None,
        ledger_dir: Path | None = None) -> RunReport:
    """Un giro completo. Solleva RunLocked se un altro giro dello stesso programma è in corso."""
    started = datetime.now(UTC)
    run_id = run_id or new_run_id(started)
    with tempfile.TemporaryDirectory(dir=ledger_dir) as scratch:
        # One ledger per run: the code cap (INGESTION_MODEL_SPEND_CAP_USD) is a cap per run.
        ledger = str(Path(scratch) / f"spend_{run_id}.jsonl")
        services = factory(config, run_id, ledger)
        job = Run(config, services, run_id)
        night = config.night
        progress = None
        restore = install_stop_signals()
        try:
            if night is not None:
                progress = Progress(night, run_id=run_id, outcomes=job.outcomes,
                                    cost=lambda: ledger_totals(ledger).usd)
                job.progress = progress
            report = _run_locked(config, services, job, run_id, ledger, started)
            if progress is not None:
                progress.close("fermato" if job.stopped else "finito", reason=job.stopped,
                               knowledge=report.knowledge)
            return report
        except KeyboardInterrupt:  # Interrupt, SIGINT or SIGTERM: report written, lock released
            if progress is not None:
                progress.close("interrotto", reason="signal")
            raise
        finally:
            restore()


def _knowledge(config: RunConfig, services: RunServices, job: "Run", run_id: str,
               base: str, complete: bool) -> dict[str, Any]:
    if not complete:
        return {"status": "skipped_listing_incomplete"}
    night = config.night
    if night is not None and job.stopped is not None:
        return {"status": "skipped_night_stop", "code": job.stopped}
    if night is not None:
        share = failed_share(job.outcomes.values())
        if share > night.max_failed_share:
            log.error("too many failed documents: index not published run_id=%s", run_id)
            return {"status": "skipped_too_many_failures",
                    "code": f"failed_percent:{share * 100:.1f}"}
    if not job.lock.still_mine():
        log.error("run lock lost: index not published run_id=%s", run_id)
        return {"status": "skipped_lock_lost"}
    if job.unread_notes:
        log.error("notes unreadable: index not published run_id=%s", run_id)
        return {"status": "skipped_notes_unreadable", "code": f"notes:{job.unread_notes}"}
    share = broken_share(job.outcomes.values())
    if share > MAX_FAILED_SHARE:
        log.error("too many failed documents: index not published run_id=%s", run_id)
        return {"status": "skipped_too_many_failures", "code": f"failed_percent:{share * 100:.1f}"}
    return publish_knowledge(services.store, config.program, job.outcomes.values(), run_id,
                             f"{base}/knowledge.md")


def _run_locked(config: RunConfig, services: RunServices, job: "Run", run_id: str, ledger: str,
                started: datetime) -> RunReport:
    job.acquire()
    try:
        interrupted: KeyboardInterrupt | None = None
        complete = False
        removed: tuple[str, ...] = ()
        base = f"reports/{config.program.value}/runs/{run_id}"
        try:
            documents, complete = job.list_sources()
            if complete:
                removed = job.removed(documents)
                plans = job.plan(documents)
                if job.progress is not None:
                    job.progress.set_total(len(documents))
                job.execute(plans)
            else:
                log.error("source listing interrupted: no document processed run_id=%s", run_id)
            knowledge = _knowledge(config, services, job, run_id, base, complete)
        except KeyboardInterrupt as stop:
            # The work done stays: its notes are written. Report and spend are saved too.
            interrupted, job.stopped = stop, STOP_INTERRUPTED
            knowledge = {"status": "skipped_interrupted"}
        totals = ledger_totals(ledger)
        report = RunReport(
            run_id=run_id, program=config.program, started_at=started.isoformat(),
            finished_at=services.clock().isoformat(), listing_complete=complete,
            outcomes=[job.outcomes[k] for k in sorted(job.outcomes)],
            cost_usd=round(totals.usd, 6), model_calls=totals.calls, knowledge=knowledge,
            stopped=job.stopped, removed=removed)
        page = render_report(report).encode("utf-8")
        services.store.put(f"{base}/report.json", _report_payload(report))
        services.store.put(f"{base}/report.md", page)
        # Always the same name: the page to open without looking for the run.
        services.store.put(f"reports/{config.program.value}/ultimo.md", page)
        if os.path.isfile(ledger):
            services.store.put(f"state/{config.program.value}/spend/{run_id}.jsonl",
                               Path(ledger).read_bytes())
        notify_report(services.notifier, report,
                      services.report_location + f"{base}/report.md")
        if interrupted is not None:
            raise interrupted
        return report
    finally:
        job.release()


NOTIFY_MAX_ROWS = 20


def run_notification(report: RunReport, report_key: str) -> Notification:
    """Counts and report key. Civil also lists the keys to look at (key and statuses, never a
    reason); EJ200 names no file (D-57)."""
    outcome = "completo" if report.complete else "da guardare"
    lines = [f"Giro di ingestion {report.run_id} · {report.program.value} · {outcome}",
             headline(report),
             f"Elenco della sorgente completo: {'sì' if report.listing_complete else 'NO'}",
             "Conteggi: " + ", ".join(f"{key} {value}" for key, value in report.counts.items()),
             f"Costo del modello: {report.cost_usd:.4f} USD ({report.model_calls} chiamate)"]
    if report.knowledge is not None:
        lines.append(f"Indice della conoscenza: {report.knowledge.get('status')}")
    if report.program is not Program.ej200:
        rows = [o for o in report.outcomes if o.skipped is None and o.duplicate_of is None
                and (o.status != "ok" or "failed" in (o.json, o.markdown) or o.error_type)]
        lines.extend(f"- {o.source}: JSON {o.json} · Markdown {o.markdown} · stato "
                     f"{o.status or '-'}" for o in rows[:NOTIFY_MAX_ROWS])
        if len(rows) > NOTIFY_MAX_ROWS:
            lines.append(f"e altri {len(rows) - NOTIFY_MAX_ROWS}")
    lines.append(f"Report: {report_key}")
    subject = f"Ingestion {report.program.value} · giro {report.run_id} · {outcome}"
    return Notification(subject=subject, body="\n".join(lines), report_key=report_key)


def notify_report(notifier: Notifier | None, report: RunReport, report_key: str) -> str | None:
    """Sends the run notification; a failure does not change the run, only its error type goes
    to stderr (and is returned)."""
    if notifier is None:
        return None
    try:
        notifier.send(run_notification(report, report_key))
    except Exception as exc:  # noqa: BLE001 - la notifica non cambia l'esito del giro
        print(f"notify failed: {type(exc).__name__}", file=sys.stderr)
        return type(exc).__name__
    return None


def summary(report: RunReport) -> dict[str, Any]:
    """Riassume il rapporto in un dizionario pronto per essere scritto come JSON."""
    return {"run_id": report.run_id, "program": report.program.value,
            "listing_complete": report.listing_complete, "counts": report.counts,
            "cost_usd": report.cost_usd, "model_calls": report.model_calls,
            "knowledge": (report.knowledge or {}).get("status")}


