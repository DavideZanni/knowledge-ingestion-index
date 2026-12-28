"""Strato delle correzioni umane (I11, spec §2): contratto, lettura/scrittura e applicazione.

Le estrazioni non si toccano mai: l'applicazione lavora in memoria su nuovi oggetti e non scrive
sotto `extracted/`. Il modulo importa solo da `ingestion.models` a livello di modulo, cosi'
`snapshot.py` e `policy_*` possono importarlo senza cicli; `snapshot` entra solo dentro
`publish_with_corrections`. Il testo corretto sta solo nel file di correzione e nel documento
corretto in `docs/`: risultati, avvisi ed eccezioni portano chiavi, impronte, numeri e percorsi.
"""

import copy
import hashlib
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Literal

from pydantic import ValidationError, field_validator, model_validator

from ingestion.models import (
    Contract,
    DocType,
    ExtractionRecord,
    PageOutcome,
    PageSource,
    Program,
    RecordStatus,
)

if TYPE_CHECKING:
    from ingestion.publish.policy_civil import PublishableRecord
    from ingestion.publish.policy_ej200 import Ej200Candidate
    from ingestion.publish.snapshot import ObjectStore, PublishRequest, PublishResult, SnapshotEntry

REASON_CORRECTION_INVALID = "correction_invalid"
REASON_CORRECTIONS_UNREADABLE = "corrections_unreadable"
REASON_NOT_INHERITED = "correction_not_inherited"
REASON_NOT_APPLICABLE = "correction_not_applicable"

HUMAN_READER = ("human_correction", "0")
_FORBIDDEN_FIELD_ROOTS = ("pages", "doc_type")  # le pagine hanno `pages`; il tipo non si cambia


class CorrectionRef(Contract):
    """Marcatore di correzione di un documento nella fotografia (spec I11 §2.4)."""

    corrected: Literal[True]
    correction_sha256: str
    reviewed_by: str
    reviewed_at: str
    released: bool
    pages: list[int]
    fields: list[str]  # solo percorsi dei campi, mai valori


class CorrectionNotice(Contract):
    """Segnalazione per il report; l'attribuzione è presente solo per le correzioni applicate."""

    kind: Literal["applied", "not_inherited", "not_applicable", "invalid"]
    document_key: str
    doc_type: DocType
    sha256: str
    previous_sha256: str | None
    reviewed_by: str | None = None
    reviewed_at: str | None = None

    @model_validator(mode="after")
    def _audit_for_applied(self) -> "CorrectionNotice":
        if self.kind == "applied":
            if (not self.reviewed_by or not self.reviewed_by.strip()
                    or "@" in self.reviewed_by or not self.reviewed_at):
                raise ValueError(
                    "applied correction notice requires a non-email reviewer and timestamp")
            try:
                instant = parse_instant(self.reviewed_at)
            except ValueError:
                raise ValueError("applied correction notice requires an ISO 8601 UTC timestamp") \
                    from None
            if instant.utcoffset() != UTC.utcoffset(instant):
                raise ValueError("applied correction notice requires an ISO 8601 UTC timestamp")
        elif self.reviewed_by is not None or self.reviewed_at is not None:
            raise ValueError("only applied correction notices carry reviewer data")
        return self


# --- Contratto del file -------------------------------------------------------------------------


def parse_instant(value: str) -> datetime:
    """Legge una data ISO 8601 (anche con "Z") e restituisce un datetime."""
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("a time zone is required")
    return parsed


class Correction(Contract):
    """Correzione manuale di un documento, con chi l'ha fatta e quando."""

    schema_version: Literal["0"] = "0"
    reviewed_by: str
    reviewed_at: str
    pages: dict[int, str] = {}
    fields: dict[str, Any] = {}
    clears_needs_review: bool = False
    release: bool = False

    @field_validator("reviewed_by")
    @classmethod
    def _reviewer(cls, value: str) -> str:
        if not value.strip() or "@" in value:
            raise ValueError("reviewed_by must be a non-email identifier")
        return value

    @field_validator("reviewed_at")
    @classmethod
    def _instant(cls, value: str) -> str:
        instant = parse_instant(value)
        if instant.utcoffset() != UTC.utcoffset(instant):
            raise ValueError("reviewed_at must be UTC")
        return value

    @field_validator("pages")
    @classmethod
    def _pages(cls, value: dict[int, str]) -> dict[int, str]:
        if any(n < 1 or not text.strip() for n, text in value.items()):
            raise ValueError("pages start at 1 and carry non-empty text")
        return value

    @field_validator("fields")
    @classmethod
    def _fields(cls, value: dict[str, Any]) -> dict[str, Any]:
        if any(not path or "" in path.split(".") for path in value):
            raise ValueError("field paths are non-empty dotted names")
        return value

    @model_validator(mode="after")
    def _not_empty(self) -> "Correction":
        if not (self.pages or self.fields or self.clears_needs_review or self.release):
            raise ValueError("an empty correction has no effect")
        return self


class LoadedCorrection(Contract):
    """Correzione letta dallo store, insieme alla sua chiave."""

    correction: Correction
    etag: str
    correction_sha256: str


class CorrectionKey(Contract):
    """Chiave che identifica la correzione di un documento."""

    key: str
    history_key: str
    correction_sha256: str


class CorrectionInvalidError(Exception):
    """File di correzione non valido. Porta solo la chiave e i nomi dei campi, mai i valori."""

    reason = REASON_CORRECTION_INVALID

    def __init__(self, key: str, fields: Sequence[str] = ()):
        self.key, self.fields = key, tuple(fields)
        super().__init__(f"invalid correction {key}" + (f": {', '.join(self.fields)}"
                                                        if self.fields else ""))


class CorrectionWriteError(Exception):
    """Una scrittura di correzione e' fallita. Il messaggio contiene solo la chiave."""


class CorrectionStoreError(Exception):
    """Lo store delle correzioni non risponde: non si pubblica senza saperlo (R6)."""

    reason = REASON_CORRECTIONS_UNREADABLE

    def __init__(self, key: str):
        self.key = key
        super().__init__(f"corrections store failure: {key}")


# --- Lettura e scrittura ------------------------------------------------------------------------


def correction_key(prefix: str, program: Program, doc_type: DocType, sha256: str) -> str:
    """Costruisce il percorso nello store del file di correzione di un documento."""
    return f"{prefix}/corrections/{program}/{doc_type}/{sha256}.json"


def _history_key(prefix: str, program: Program, doc_type: DocType, sha256: str, csha: str) -> str:
    return f"{prefix}/corrections/{program}/{doc_type}/history/{sha256}__{csha}.json"


def _canonical(correction: Correction) -> bytes:
    text = json.dumps(correction.model_dump(mode="json"), sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"))
    return (text + "\n").encode("utf-8")


def _parse(key: str, data: bytes, etag: str) -> LoadedCorrection:
    try:
        correction = Correction.model_validate_json(data)
    except ValidationError as exc:  # il messaggio di pydantic puo' contenere valori: mai riportato
        names = {str(err["loc"][0]) if err["loc"] else "file" for err in exc.errors()}
        raise CorrectionInvalidError(key, sorted(names)) from None
    return LoadedCorrection(correction=correction, etag=etag,
                            correction_sha256=hashlib.sha256(_canonical(correction)).hexdigest())


def load_correction(store: "ObjectStore", prefix: str, program: Program, doc_type: DocType,
                    sha256: str) -> LoadedCorrection | None:
    """Per chiave, mai per elenco. `None` solo se l'oggetto manca (fail closed, DI11-5)."""
    key = correction_key(prefix, program, doc_type, sha256)
    try:
        stored = store.get(key)
    except Exception:
        raise CorrectionStoreError(key) from None
    return None if stored is None else _parse(key, stored.data, stored.etag)


def write_correction(store: "ObjectStore", prefix: str, program: Program, doc_type: DocType,
                     sha256: str, correction: Correction, *,
                     clock: Callable[[], datetime]) -> CorrectionKey:
    """Copia append-only nello storico, poi file corrente con scrittura condizionata (DI11-6)."""
    key = correction_key(prefix, program, doc_type, sha256)
    if parse_instant(correction.reviewed_at) > clock():
        raise CorrectionInvalidError(key, ["reviewed_at"])
    data = _canonical(correction)
    csha = hashlib.sha256(data).hexdigest()
    history = _history_key(prefix, program, doc_type, sha256, csha)
    try:
        store.put_if_absent(history, data)  # `None`: gia' presente, stesso contenuto
    except Exception:
        raise CorrectionWriteError(history) from None
    try:
        current = store.get(key)
        if current is None:
            etag = store.put_if_absent(key, data)
        elif current.data == data:
            etag = current.etag
        else:
            etag = store.put_if_match(key, data, current.etag)
    except Exception:
        raise CorrectionWriteError(key) from None
    if etag is None:
        raise CorrectionWriteError(key)  # un altro ha scritto nel frattempo: nessun nuovo tentativo
    return CorrectionKey(key=key, history_key=history, correction_sha256=csha)


def _identify(item: Any) -> tuple[DocType | None, str, str]:
    """Tipo, sha256 e chiave del documento di un record civile o di un candidato EJ200."""
    if hasattr(item, "record"):
        doc = item.record.document
        return doc.doc_type, doc.source.sha256, doc.document_key
    doc_type = DocType(item.document_type) if item.document_type in DocType.__members__ else None
    return doc_type, item.content_hash, f"{item.document_type}|{item.identity}|" if (
        item.identity) else ""


def store_loader(store: "ObjectStore", prefix: str, program: Program
                 ) -> Callable[[Any], LoadedCorrection | None]:
    """Restituisce una funzione che carica dallo store la correzione di un documento."""
    def load(item: Any) -> LoadedCorrection | None:
        doc_type, sha256, _ = _identify(item)
        return None if doc_type is None else load_correction(store, prefix, program, doc_type,
                                                              sha256)

    return load


# --- Applicazione -------------------------------------------------------------------------------


class _NotApplicable(Exception):
    pass


@dataclass(frozen=True)
class AppliedCorrection:
    """Esito dell'applicazione di una correzione a un documento."""

    status: Literal["applied", "not_applicable"]
    record: ExtractionRecord
    ref: CorrectionRef | None


@dataclass(frozen=True)
class AppliedEntry:
    """Documento a cui è stata applicata una correzione."""

    document_key: str
    doc_type: DocType
    sha256: str
    ref: CorrectionRef


@dataclass
class CorrectionOutcome:
    """Risultato dell'applicazione delle correzioni: elementi finali e correzioni usate."""

    items: list["PublishableRecord"] = field(default_factory=list)
    candidates: list["Ej200Candidate"] = field(default_factory=list)
    applied: list[AppliedEntry] = field(default_factory=list)
    not_inherited: list[CorrectionNotice] = field(default_factory=list)
    not_applicable: list[CorrectionNotice] = field(default_factory=list)
    invalid: list[CorrectionNotice] = field(default_factory=list)
    blocking: list[CorrectionNotice] = field(default_factory=list)  # R5

    @property
    def notices(self) -> list[CorrectionNotice]:
        """Restituisce gli avvisi sulle correzioni applicate o non applicabili."""
        applied = [CorrectionNotice(kind="applied", document_key=a.document_key,
                                    doc_type=a.doc_type, sha256=a.sha256, previous_sha256=None,
                                    reviewed_by=a.ref.reviewed_by,
                                    reviewed_at=a.ref.reviewed_at)
                   for a in self.applied]
        return [*applied, *self.not_inherited, *self.not_applicable, *self.invalid]


def _page_dict(number: int, text: str) -> dict[str, Any]:
    lines = [{"text": line, "bbox": None} for line in text.splitlines()]
    return {"page_number": number, "outcome": PageOutcome.corrected, "reasons": [],
            "text": {"page_number": number, "source": PageSource.native,
                     "reader": {"name": HUMAN_READER[0], "version": HUMAN_READER[1]},
                     "lines": lines}}


def _set_path(root: dict[str, Any], path: str, value: Any) -> None:
    tokens = path.split(".")
    if tokens[0] in _FORBIDDEN_FIELD_ROOTS:
        raise _NotApplicable
    node: Any = root
    for index, token in enumerate(tokens):
        last = index == len(tokens) - 1
        if isinstance(node, dict) and token in node:
            if last:
                node[token] = copy.deepcopy(value)
            else:
                node = node[token]
        elif isinstance(node, list) and token.isdigit() and int(token) < len(node):
            if last:
                node[int(token)] = copy.deepcopy(value)
            else:
                node = node[int(token)]
        else:
            raise _NotApplicable  # il percorso deve esistere


def _next_status(record: ExtractionRecord, c: Correction) -> tuple[RecordStatus, bool]:
    """Tabella R3: `release` toglie solo la trattenuta di stato (bloccato o incompleto)."""
    if c.release and (record.status == RecordStatus.blocked or not record.complete):
        return (RecordStatus.ok if c.clears_needs_review else RecordStatus.needs_review), True
    if c.clears_needs_review and record.status == RecordStatus.needs_review:
        return RecordStatus.ok, record.complete
    return record.status, record.complete


def _ref(c: Correction, loaded: LoadedCorrection) -> CorrectionRef:
    return CorrectionRef(corrected=True, correction_sha256=loaded.correction_sha256,
                         reviewed_by=c.reviewed_by, reviewed_at=c.reviewed_at,
                         released=c.release, pages=sorted(c.pages), fields=sorted(c.fields))


def apply_correction(record: ExtractionRecord, loaded: LoadedCorrection) -> AppliedCorrection:
    """Nuovo record con la correzione, o l'originale se non e' applicabile (tutto o niente, R4)."""
    c = loaded.correction
    refused = AppliedCorrection("not_applicable", record, None)
    try:
        data = record.model_dump()
        ext = data["extraction"]
        if c.pages:
            pages = ext.get("pages")
            if not isinstance(pages, list):
                return refused
            position = {p["page_number"]: i for i, p in enumerate(pages)}
            if any(n not in position for n in c.pages):
                return refused
            for number, text in c.pages.items():
                pages[position[number]] = _page_dict(number, text)
        fields = dict(c.fields)
        if "decision_text" in fields and "decision_text_source" in ext:
            fields.setdefault("decision_text_source", "human")  # il testo ora e' di una persona
        for path, value in fields.items():
            _set_path(ext, path, value)
        status, complete = _next_status(record, c)
        data["status"], data["complete"] = status, complete
        if status == RecordStatus.ok and record.status != RecordStatus.ok:
            data["reasons"] = []
        corrected = ExtractionRecord.model_validate(data)
    except (_NotApplicable, ValidationError):
        return refused
    return AppliedCorrection("applied", corrected, _ref(c, loaded))


def _apply_ej200(candidate: "Ej200Candidate", loaded: LoadedCorrection
                 ) -> tuple["Ej200Candidate", CorrectionRef | None]:
    """Solo lo stato: testo e campi aspettano l'adattatore `ExtractionRecord -> Ej200Candidate`.

    Come R3 civile (D-68): solo `clears_needs_review` toglie `needs_review` dai segmenti; `release`
    da solo registra il marcatore ma non sblocca. La pubblicazione ha un solo `include_needs_review`
    per giro, quindi il marcatore (`released`) e' la traccia.
    """
    c = loaded.correction
    if c.pages or c.fields:
        return candidate, None
    chunks = ([{**k, "needs_review": False} for k in candidate.chunks]
              if c.clears_needs_review else list(candidate.chunks))
    return replace(candidate, chunks=chunks, correction=_ref(c, loaded)), _ref(c, loaded)


def _run(subjects: Sequence[Any], load: Callable[[Any], LoadedCorrection | None],
         previous_entries: "Sequence[SnapshotEntry]",
         apply_one: Callable[[Any, LoadedCorrection], tuple[Any, CorrectionRef | None]]
         ) -> tuple[list[Any], CorrectionOutcome]:
    previous = {e.document_key: e for e in previous_entries}
    out = CorrectionOutcome()
    result: list[Any] = []
    for item in subjects:
        doc_type, sha256, key = _identify(item)
        result.append(item)
        if doc_type is None:
            continue
        before = previous.get(key)
        was_corrected = before is not None and before.correction is not None

        def notice(kind: Literal["not_inherited", "not_applicable", "invalid"],
                   old: str | None = None, _t: DocType = doc_type, _s: str = sha256,
                   _k: str = key) -> CorrectionNotice:
            return CorrectionNotice(kind=kind, document_key=_k, doc_type=_t, sha256=_s,
                                    previous_sha256=old)

        try:
            loaded = load(item)
        except CorrectionInvalidError:
            out.invalid.append(notice("invalid"))
            if was_corrected:
                out.blocking.append(out.invalid[-1])
            continue
        if loaded is None:
            if before is not None and was_corrected:
                out.not_inherited.append(notice("not_inherited", before.sha256))
            continue
        new_item, ref = apply_one(item, loaded)
        if ref is None:
            out.not_applicable.append(notice("not_applicable"))
            continue
        result[-1] = new_item
        out.applied.append(AppliedEntry(document_key=key, doc_type=doc_type, sha256=sha256,
                                        ref=ref))
    return result, out


def _civil_apply(item: "PublishableRecord", loaded: LoadedCorrection
                 ) -> tuple["PublishableRecord", CorrectionRef | None]:
    applied = apply_correction(item.record, loaded)
    if applied.ref is None:
        return item, None
    update = {"record": applied.record, "correction": applied.ref}
    return item.model_copy(update=update), applied.ref


def apply_corrections(items: "Sequence[PublishableRecord]",
                      load: Callable[["PublishableRecord"], LoadedCorrection | None],
                      previous_entries: "Sequence[SnapshotEntry]") -> CorrectionOutcome:
    """Applica le correzioni ai record che stanno per essere pubblicati (prima di `select_civil`).

    Solleva `CorrectionStoreError` se lo store fallisce; un file non valido e' registrato (R5).
    """
    result, outcome = _run(items, load, previous_entries, _civil_apply)
    outcome.items = result
    return outcome


def apply_ej200_corrections(candidates: "Sequence[Ej200Candidate]",
                            load: Callable[["Ej200Candidate"], LoadedCorrection | None],
                            previous_entries: "Sequence[SnapshotEntry]") -> CorrectionOutcome:
    """Applica le correzioni EJ200 ai candidati e restituisce l'esito."""
    result, outcome = _run(candidates, load, previous_entries, _apply_ej200)
    outcome.candidates = result
    return outcome


# --- Pubblicazione con correzioni ---------------------------------------------------------------


def _previous_entries(store: "ObjectStore", base: str) -> "list[SnapshotEntry]":
    from ingestion.publish import snapshot as snap

    pointer = snap._load(store, f"{base}/{snap.POINTER_NAME}", snap.PointerFile)
    if not isinstance(pointer, snap.PointerFile):
        return []
    contents = snap._load(store, f"{base}/{pointer.snapshot}/contents.json", snap.ContentsFile)
    return list(contents.entries) if isinstance(contents, snap.ContentsFile) else []


def publish_with_corrections(store: "ObjectStore", request: "PublishRequest", *, prefix: str,
                             clock: Callable[[], datetime],
                             load: Callable[[Any], LoadedCorrection | None],
                             max_drop_percent: float | None = None) -> "PublishResult":
    """Applica le correzioni a monte di `publish()` e ne riporta gli avvisi nel risultato."""
    from ingestion.publish import snapshot as snap

    options: dict[str, Any] = ({} if max_drop_percent is None
                               else {"max_drop_percent": max_drop_percent})
    base = snap.kb_prefix(prefix, request.program)
    if (not request.items_listing_complete
            or store.get(f"{base}/{snap.HOLD_NAME}") is not None):
        return snap.publish(store, request, prefix=prefix, clock=clock, **options)

    previous = _previous_entries(store, base)
    if request.program == Program.ej200:
        outcome = apply_ej200_corrections(request.ej200_candidates, load, previous)
        prepared = replace(request, ej200_candidates=outcome.candidates)
    else:
        outcome = apply_corrections(request.items, load, previous)
        prepared = replace(request, items=outcome.items)
    if outcome.blocking:
        check = snap.CheckOutcome(
            name=REASON_CORRECTION_INVALID, level="blocco", reason=REASON_CORRECTION_INVALID,
            detail=f"{len(outcome.blocking)} invalid corrections for documents already corrected")
        return snap.PublishResult(
            status="blocked", snapshot_id=None, previous_snapshot_id=None, entries=0,
            withheld=[], checks=[check], diff=snap.SnapshotDiff(), notes=[],
            run_id=request.run_id, corrections=outcome.notices)
    result = snap.publish(store, prepared, prefix=prefix, clock=clock, **options)
    extra = ([snap.CheckOutcome(name=REASON_CORRECTION_INVALID, level="solo_report",
                                reason=REASON_CORRECTION_INVALID,
                                detail=f"{len(outcome.invalid)} invalid corrections")]
             if outcome.invalid else [])
    return result.model_copy(update={"corrections": outcome.notices,
                                     "checks": [*result.checks, *extra]})
