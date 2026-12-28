"""Fotografia corrente per programma: oggetti, verifiche e puntatore (spec I10 §3, §4.5).

Tutto ciò che si scrive è nuovo (`put_if_absent`) tranne il puntatore `current.json`, che si sposta
solo con scrittura condizionata. `contents.json` è l'ultimo oggetto della fotografia: senza di
esso la fotografia non è valida. Messaggi, dettagli e log contengono solo chiavi, numeri e nomi.
"""

import hashlib
import json
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

from pydantic import ValidationError, model_serializer

from ingestion.models import (
    Contract,
    DocType,
    ExtractionRecord,
    Family,
    ManualExtraction,
    Program,
    VersionKind,
    VersionRef,
)
from ingestion.publish import policy_civil as civ
from ingestion.publish import policy_ej200 as ej
from ingestion.publish.corrections import CorrectionNotice, CorrectionRef
from ingestion.publish.policy_civil import (
    CivilSelection,
    Inventory,
    PublishableRecord,
    SpTableEdition,
    WithheldItem,
)
from ingestion.store import serialize_record

POINTER_NAME = "current.json"
HOLD_NAME = "hold.json"  # I11: fermo scritto da rollback, tolto solo da una persona
REASON_HELD_AFTER_ROLLBACK = "held_after_rollback"
DEFAULT_MAX_DROP_PERCENT = 10 # spec DI10-13; chi chiama può passare il valore approvato


# --- Archivio degli oggetti (contratto minimo, nessuna scrittura incondizionata) ----------------


class StoredObject(Contract):
    """Oggetto letto dallo store: contenuto e etag."""

    data: bytes
    etag: str


class Listing(Contract):
    """Elenco di chiavi presenti nello store e se l'elenco è completo."""

    keys: list[str]
    complete: bool


class ObjectStore(Protocol):
    """Interfaccia dello store di oggetti usato per pubblicare gli snapshot."""

    def get(self, key: str) -> StoredObject | None:
        """Legge l'oggetto con la chiave data; restituisce None se non esiste."""
        ...

    def put_if_absent(self, key: str, data: bytes) -> str | None:
        """Scrive l'oggetto solo se la chiave non esiste; restituisce l'etag o None."""
        ...

    def put_if_match(self, key: str, data: bytes, etag: str) -> str | None:
        """Scrive l'oggetto solo se l'etag coincide; restituisce il nuovo etag o None."""
        ...

    def list(self, prefix: str) -> Listing:
        """Elenca le chiavi che iniziano con il prefisso dato."""
        ...


# --- Tipi della fotografia ----------------------------------------------------------------------


class _MaybeCorrected(Contract):
    """Base con `correction` opzionale: se assente non compare tra i campi scritti, cosi' i byte
    delle voci senza correzione restano quelli di prima (solo questo campo, non gli altri None)."""

    correction: CorrectionRef | None = None

    @model_serializer(mode="wrap")
    def _omit_empty_correction(self, handler: Any) -> Any:
        data = handler(self)
        if data.get("correction", 0) is None:
            del data["correction"]
        return data


class SnapshotEntry(_MaybeCorrected):
    """Voce dello snapshot: un documento pubblicato."""

    document_key: str
    doc_type: DocType
    doc_code: str
    scope: str | None
    version: VersionRef
    family: Family | None
    sha256: str
    record_key: str
    state: Literal["complete", "needs_review"]


class ContentsFile(Contract):
    """File con l'elenco dei documenti contenuti in uno snapshot."""

    schema_version: Literal["0"] = "0"
    program: Program
    entries: list[SnapshotEntry]


class WithheldFile(Contract):
    """File con l'elenco dei documenti trattenuti."""

    withheld: list[WithheldItem]


class TaskCodeRef(Contract):
    """Riferimento a un documento associato a un codice di task."""

    document_key: str
    pages: list[int]


class TaskCodesFile(Contract):
    """File che associa ogni codice di task ai documenti che lo riguardano."""

    task_codes: dict[str, list[TaskCodeRef]]


class PointerFile(Contract):
    """File puntatore che indica lo snapshot corrente."""

    snapshot: str
    etag_prev: str | None


class WithheldChunk(Contract):
    """Parte (chunk) di un documento trattenuta, con il motivo."""

    chunk_index: int
    pages: list[int]


class Ej200DocFile(_MaybeCorrected):
    """File di un documento EJ200 pubblicato nello snapshot."""

    document_type: str
    document_id: str
    source_key: str
    record_key: str
    content_hash: str
    extracted_at: str
    document_code: str | None
    base_code: str | None
    issue: str | None
    complete: bool
    chunks: list[dict[str, Any]]
    withheld_chunks: list[WithheldChunk]


class CheckOutcome(Contract):
    """Esito di un controllo eseguito prima di pubblicare."""

    name: str
    level: Literal["ok", "blocco", "solo_report"]
    reason: str | None = None
    doc_type: str | None = None
    detail: str = ""


class SnapshotDiff(Contract):
    """Differenze tra due snapshot: documenti aggiunti, tolti o cambiati."""

    added: list[str] = []
    removed: list[str] = []
    changed: list[str] = []


class PublishResult(Contract):
    """Esito di una pubblicazione: pubblicato, invariato o bloccato."""

    status: Literal["published", "unchanged", "blocked"]
    snapshot_id: str | None
    previous_snapshot_id: str | None
    entries: int
    withheld: list[WithheldItem]
    checks: list[CheckOutcome]
    diff: SnapshotDiff
    notes: list[str]
    run_id: str = ""
    corrections: list[CorrectionNotice] = []


class PointerConflictError(Exception):
    """L'etag di current.json non è più quello letto: un'altra pubblicazione ha vinto."""


class SnapshotWriteError(Exception):
    """Una scrittura è fallita. Il messaggio contiene solo la chiave."""


@dataclass(frozen=True)
class PublishRequest:
    """Richiesta di pubblicazione di un programma con i suoi contenuti."""

    program: Program
    items: Sequence[PublishableRecord] = ()
    ej200_candidates: Sequence[ej.Ej200Candidate] = ()
    items_listing_complete: bool = True
    inventory: Inventory | None = None
    preferred_fingerprint: str | None = None
    run_id: str = ""
    # EJ200: segmenti da rivedere pubblicati con stato "needs_review"; False = severa.
    include_needs_review: bool = True
    # Solo civile: con program=ej200 questo campo e' ignorato.
    sp_editions: Sequence[SpTableEdition] = field(default_factory=tuple)


@dataclass
class SnapshotContent:
    """Contenuto di uno snapshot pronto da scrivere: voci, trattenuti e file collegati."""

    program: Program
    entries: list[SnapshotEntry]
    docs: dict[str, bytes]  # percorso relativo -> byte
    task_codes: dict[str, list[TaskCodeRef]] | None
    withheld: list[WithheldItem]
    deleted_keys: frozenset[str] = frozenset()


# --- Serializzazione ----------------------------------------------------------------------------


def _dump(obj: Any) -> bytes:
    if isinstance(obj, Contract):
        obj = obj.model_dump(mode="json")
    text = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return (text + "\n").encode("utf-8")


def _safe(part: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", part)


def doc_path(doc_type: str, doc_code: str, scope: str | None) -> str:
    """Costruisce il percorso del file di un documento da tipo, codice e ambito."""
    name = _safe(doc_code) + (f"__{_safe(scope)}" if scope else "")
    return f"docs/{doc_type}/{name}.json"


def _entry_path(entry: SnapshotEntry) -> str:
    return doc_path(entry.doc_type, entry.doc_code, entry.scope)


class PathCollisionError(Exception):
    """Due documenti diversi danno lo stesso nome in `docs/`; porta solo le due chiavi."""

    def __init__(self, first: str, second: str):
        super().__init__(f"same docs/ path for {first} and {second}")


def _claim_path(owners: dict[str, str], entry: SnapshotEntry) -> str:
    path = _entry_path(entry)
    if path in owners:
        raise PathCollisionError(owners[path], entry.document_key or entry.record_key)
    owners[path] = entry.document_key or entry.record_key
    return path


def kb_prefix(prefix: str, program: Program) -> str:
    """Restituisce il prefisso dello store dove sta la base di conoscenza del programma."""
    return f"{prefix}/kb/{program}"


# --- Contenuto: civile ed EJ200 -----------------------------------------------------------------


def content_from_civil(selection: CivilSelection) -> SnapshotContent:
    """Trasforma una selezione civile nel contenuto dello snapshot."""
    entries: list[SnapshotEntry] = []
    docs: dict[str, bytes] = {}
    owners: dict[str, str] = {}
    task_codes: dict[str, list[TaskCodeRef]] = {}
    for selected in selection.current:
        record = selected.record
        doc = record.document
        entry = SnapshotEntry(
            document_key=doc.document_key, doc_type=doc.doc_type, doc_code=doc.doc_code,
            scope=doc.scope, version=doc.version, family=doc.family, sha256=doc.source.sha256,
            record_key=record.record_key, state=selected.state,
            correction=selected.correction)
        entries.append(entry)
        docs[_claim_path(owners, entry)] = serialize_record(record)
        if not isinstance(record.extraction, ManualExtraction):
            continue  # solo i manuali hanno codici di task da indicizzare
        for code, pages in record.extraction.task_codes.items():
            task_codes.setdefault(code, []).append(
                TaskCodeRef(document_key=doc.document_key, pages=sorted(pages)))
    deleted = frozenset(w.document_key for w in selection.withheld
                        if w.reason == civ.REASON_SOURCE_DELETED and w.document_key)
    return SnapshotContent(program=Program.civil, entries=entries, docs=docs,
                           task_codes=task_codes, withheld=list(selection.withheld),
                           deleted_keys=deleted)


# Tipo di documento EJ200 non ancora modellato nella fotografia (es. EF: contratto a I08/I09).
REASON_UNSUPPORTED_DOC_TYPE = "unsupported_document_type"


def _ej_document_key(candidate: ej.Ej200Candidate) -> str | None:
    return f"{candidate.document_type}|{candidate.identity}|" if candidate.identity else None


def _ej_withheld(item: ej.Ej200Withheld) -> WithheldItem:
    c = item.candidate
    return WithheldItem(document_key=_ej_document_key(c), source_key=c.source_key or None,
                        record_key=c.record_key or None, reason=item.reason, detail=item.detail)


def content_from_ej200(plan: ej.Ej200Plan, gone: Iterable[ej.Ej200Candidate] = ()
                       ) -> SnapshotContent:
    """Trasforma un piano EJ200 (più i documenti spariti) nel contenuto dello snapshot."""
    entries: list[SnapshotEntry] = []
    docs: dict[str, bytes] = {}
    owners: dict[str, str] = {}
    unsupported: list[WithheldItem] = []
    for planned in plan.publish:
        c = planned.candidate
        if c.document_type not in DocType.__members__:
            unsupported.append(WithheldItem(
                document_key=_ej_document_key(c), source_key=c.source_key or None,
                record_key=c.record_key or None, reason=REASON_UNSUPPORTED_DOC_TYPE,
                detail=f"document type {c.document_type} not published in the snapshot yet"))
            continue
        entry = SnapshotEntry(
            document_key=_ej_document_key(c) or "", doc_type=DocType(c.document_type),
            doc_code=c.base_code or "", scope=None,
            version=VersionRef(kind=VersionKind.issue, label=c.issue or "n/a",
                               ordinal=(c.issue_number or 0,)),
            family=Family.EJ200, sha256=c.content_hash, record_key=c.record_key,
            state="complete" if planned.complete else "needs_review",
            correction=c.correction)
        entries.append(entry)
        # i segmenti trattenuti entrano come conteggio e pagine, mai come testo
        docs[_claim_path(owners, entry)] = _dump(Ej200DocFile(
            document_type=c.document_type, document_id=c.document_id, source_key=c.source_key,
            record_key=c.record_key, content_hash=c.content_hash, extracted_at=c.extracted_at,
            document_code=c.document_code, base_code=c.base_code, issue=c.issue,
            complete=planned.complete, chunks=planned.chunks,
            withheld_chunks=[WithheldChunk(chunk_index=k["chunk_index"], pages=list(k["pages"]))
                             for k in planned.withheld_chunks],
            correction=c.correction))
    withheld = [_ej_withheld(w) for w in plan.withheld] + unsupported
    deleted = set()
    for c in gone:
        withheld.append(WithheldItem(
            document_key=_ej_document_key(c), source_key=c.source_key, record_key=c.record_key,
            reason=civ.REASON_SOURCE_DELETED, detail="source no longer present"))
        if (key := _ej_document_key(c)) is not None:
            deleted.add(key)
    return SnapshotContent(program=Program.ej200, entries=entries, docs=docs, task_codes=None,
                           withheld=withheld, deleted_keys=frozenset(deleted))


def build_snapshot(content: SnapshotContent) -> dict[str, bytes]:
    """Chiave relativa -> byte, in ordine di scrittura: `contents.json` per ultimo."""
    objects: dict[str, bytes] = {path: content.docs[path] for path in sorted(content.docs)}
    if content.task_codes is not None:
        ordered = {code: sorted(refs, key=lambda r: r.document_key)
                   for code, refs in sorted(content.task_codes.items())}
        objects["index/task_codes.json"] = _dump(TaskCodesFile(task_codes=ordered))
    objects["withheld.json"] = _dump(WithheldFile(withheld=sorted(
        content.withheld, key=lambda w: (w.document_key or "", w.record_key or "", w.reason))))
    entries = sorted(content.entries, key=lambda e: e.document_key)
    objects["contents.json"] = _dump(ContentsFile(program=content.program, entries=entries))
    return objects


# --- Verifiche ----------------------------------------------------------------------------------


def drop_exceeds(*, previous: int, explained: int, new: int, max_drop_percent: float) -> bool:
    """Calo non spiegato = precedenti - spiegati - nuovi; blocca se supera la soglia."""
    if previous <= 0:
        return False
    return (previous - explained - new) * 100 > previous * max_drop_percent


def _load(store: ObjectStore, key: str, model: type[Contract]) -> Contract | None:
    stored = store.get(key)
    if stored is None:
        return None
    try:
        return model.model_validate_json(stored.data)
    except ValidationError:
        return None  # il messaggio di pydantic può contenere valori: mai riportato


def verify_snapshot(store: ObjectStore, snapshot_prefix: str, *, program: Program,
                    previous_entries: Sequence[SnapshotEntry], deleted_keys: frozenset[str],
                    sp_current: Sequence[SpTableEdition] = (),
                    max_drop_percent: float = DEFAULT_MAX_DROP_PERCENT) -> list[CheckOutcome]:
    """Rilegge dallo store ciò che è stato scritto (02 §7.4)."""
    checks: list[CheckOutcome] = []
    invalid: list[str] = []

    contents = _load(store, f"{snapshot_prefix}/contents.json", ContentsFile)
    if contents is None:
        return [CheckOutcome(name="schema", level="blocco", reason="invalid_object",
                             detail="contents.json missing or invalid")]
    assert isinstance(contents, ContentsFile)
    if _load(store, f"{snapshot_prefix}/withheld.json", WithheldFile) is None:
        invalid.append("withheld.json")
    for entry in contents.entries:
        path = _entry_path(entry)
        model = ExtractionRecord if program == Program.civil else Ej200DocFile
        doc = _load(store, f"{snapshot_prefix}/{path}", model)
        if doc is None or (isinstance(doc, ExtractionRecord)
                           and doc.record_key != entry.record_key):
            invalid.append(path)
    task_codes: TaskCodesFile | None = None
    if program == Program.civil:
        loaded = _load(store, f"{snapshot_prefix}/index/task_codes.json", TaskCodesFile)
        if loaded is None:
            invalid.append("index/task_codes.json")
        else:
            assert isinstance(loaded, TaskCodesFile)
            task_codes = loaded
    if invalid:
        checks.append(CheckOutcome(name="schema", level="blocco", reason="invalid_object",
                                   detail="invalid objects: " + ", ".join(sorted(invalid))))
    else:
        checks.append(CheckOutcome(name="schema", level="ok"))

    if task_codes is not None:
        known = {e.document_key for e in contents.entries}
        missing = sorted({ref.document_key for refs in task_codes.task_codes.values()
                          for ref in refs} - known)
        if missing:
            checks.append(CheckOutcome(name="index", level="blocco", reason="missing_document",
                                       detail=f"{len(missing)} indexed documents not in docs"))
        else:
            checks.append(CheckOutcome(name="index", level="ok"))

    new_keys = {e.document_key for e in contents.entries}
    for doc_type in sorted({e.doc_type for e in previous_entries}):
        before = [e for e in previous_entries if e.doc_type == doc_type]
        explained = sum(1 for e in before
                        if e.document_key in deleted_keys and e.document_key not in new_keys)
        now = sum(1 for e in contents.entries if e.doc_type == doc_type)
        exceeds = drop_exceeds(previous=len(before), explained=explained, new=now,
                               max_drop_percent=max_drop_percent)
        checks.append(CheckOutcome(
            name="drop", level="blocco" if exceeds else "ok", doc_type=str(doc_type),
            reason="drop_over_threshold" if exceeds else None,
            detail=f"previous {len(before)}, new {now}, explained {explained}"))

    tables = [row.table_id for row in sp_current]
    duplicated = sorted({t for t in tables if tables.count(t) > 1})
    if duplicated:
        checks.append(CheckOutcome(name="sp_edition", level="blocco", reason="multiple_editions",
                                   detail=f"{len(duplicated)} tables with more than one edition"))
    elif tables:
        checks.append(CheckOutcome(name="sp_edition", level="ok"))
    return checks


# --- Pubblicazione ------------------------------------------------------------------------------


def _diff(previous: Sequence[SnapshotEntry], current: Sequence[SnapshotEntry]) -> SnapshotDiff:
    before = {e.document_key: e for e in previous}
    after = {e.document_key: e for e in current}
    return SnapshotDiff(
        added=sorted(set(after) - set(before)),
        removed=sorted(set(before) - set(after)),
        changed=sorted(k for k in set(before) & set(after)
                       if (before[k].record_key, before[k].state)
                       != (after[k].record_key, after[k].state)))


def _snapshot_id(now: datetime, objects: dict[str, bytes]) -> str:
    digest = hashlib.sha256()
    for key, data in objects.items():
        digest.update(key.encode("utf-8") + b"\0" + hashlib.sha256(data).digest())
    return f"{now.astimezone(UTC):%Y-%m-%dT%H%M%SZ}-{digest.hexdigest()[:8]}"


def _blocked(request: PublishRequest, check: CheckOutcome) -> PublishResult:
    return PublishResult(status="blocked", snapshot_id=None, previous_snapshot_id=None, entries=0,
                         withheld=[], checks=[check], diff=SnapshotDiff(), notes=[],
                         run_id=request.run_id)


def publish(store: ObjectStore, request: PublishRequest, *, prefix: str,
            clock: Callable[[], datetime],
            max_drop_percent: float = DEFAULT_MAX_DROP_PERCENT) -> PublishResult:
    """Pubblica un nuovo snapshot nello store dopo i controlli.

    Riceve store, richiesta, prefisso e orologio; restituisce l'esito della pubblicazione.
    """
    # 1. Elenco delle estrazioni incompleto: nessuna lettura né scrittura.
    if not request.items_listing_complete:
        return _blocked(request, CheckOutcome(
            name=civ.REASON_LISTING_INCOMPLETE, level="blocco",
            reason=civ.REASON_LISTING_INCOMPLETE, detail="extraction listing incomplete"))

    base = kb_prefix(prefix, request.program)
    pointer_key = f"{base}/{POINTER_NAME}"

    # 1b. Fermo dopo un rollback (I11, DI11-9): nessuna scrittura finche' non lo toglie una persona.
    if store.get(f"{base}/{HOLD_NAME}") is not None:
        return _blocked(request, CheckOutcome(
            name=REASON_HELD_AFTER_ROLLBACK, level="blocco", reason=REASON_HELD_AFTER_ROLLBACK,
            detail="publication held after a rollback"))

    # 2. Corrente: etag del puntatore e contenuto della fotografia attuale.
    pointer_obj = store.get(pointer_key)
    pointer_etag = pointer_obj.etag if pointer_obj else None
    previous_id: str | None = None
    previous_entries: list[SnapshotEntry] = []
    previous_bytes: dict[str, bytes] = {}
    if pointer_obj is not None:
        parsed = _load(store, pointer_key, PointerFile)
        contents = (_load(store, f"{base}/{parsed.snapshot}/contents.json", ContentsFile)
                    if isinstance(parsed, PointerFile) else None)
        if not isinstance(parsed, PointerFile) or not isinstance(contents, ContentsFile):
            return _blocked(request, CheckOutcome(
                name="previous_snapshot", level="blocco", reason="invalid_object",
                detail="current pointer or its contents.json unreadable"))
        previous_id, previous_entries = parsed.snapshot, list(contents.entries)
        for name in ("contents.json", "withheld.json"):
            stored = store.get(f"{base}/{previous_id}/{name}")
            previous_bytes[name] = stored.data if stored else b""

    # 3. Selezione.
    notes: list[str] = []
    sp_current: list[SpTableEdition] = []
    has_input = bool(request.ej200_candidates if request.program == Program.ej200
                     else request.items)
    if not has_input:
        notes.append("nessuna estrazione in ingresso")
        return PublishResult(
            status="unchanged", snapshot_id=previous_id, previous_snapshot_id=previous_id,
            entries=len(previous_entries), withheld=[], checks=[], diff=SnapshotDiff(),
            notes=notes, run_id=request.run_id)
    try:
        if request.program == Program.ej200:
            keep, gone, inv_notes = ej.apply_inventory(request.ej200_candidates, request.inventory)
            plan = ej.plan_ej200(keep, include_needs_review=request.include_needs_review)
            content = content_from_ej200(plan, gone)
            notes.extend(inv_notes)
        else:
            selection = civ.select_civil(request.items, inventory=request.inventory,
                                         preferred_fingerprint=request.preferred_fingerprint)
            content = content_from_civil(selection)
            notes.extend(selection.notes)
    except PathCollisionError as exc:
        return _blocked(request, CheckOutcome(
            name="path_collision", level="blocco", reason="invalid_object", detail=str(exc)))
    # Con program=ej200 `sp_editions` e' ignorato: le edizioni SP valgono solo per il civile.
    if request.program != Program.ej200:
        if request.sp_editions:
            choice = civ.pick_sp_editions(request.sp_editions)
            sp_current = list(choice.chosen)
            content.withheld.extend(choice.withheld)
            notes.extend(choice.notes)
    objects = build_snapshot(content)

    # 4. Nulla di nuovo: stesse voci e stessi trattenuti.
    if (pointer_obj is not None
            and objects["contents.json"] == previous_bytes.get("contents.json")
            and objects["withheld.json"] == previous_bytes.get("withheld.json")):
        return PublishResult(
            status="unchanged", snapshot_id=previous_id, previous_snapshot_id=previous_id,
            entries=len(content.entries), withheld=content.withheld, checks=[],
            diff=SnapshotDiff(), notes=notes, run_id=request.run_id)

    # 5. Scrittura: solo oggetti nuovi, `contents.json` per ultimo.
    snapshot_id = _snapshot_id(clock(), objects)
    snapshot_prefix = f"{base}/{snapshot_id}"
    for rel, data in objects.items():
        key = f"{snapshot_prefix}/{rel}"
        try:
            etag = store.put_if_absent(key, data)
        except Exception:
            raise SnapshotWriteError(key) from None
        if etag is None:
            raise SnapshotWriteError(key)

    # 6. Verifiche sulla fotografia riletta.
    checks = verify_snapshot(store, snapshot_prefix, program=request.program,
                             previous_entries=previous_entries,
                             deleted_keys=content.deleted_keys, sp_current=sp_current,
                             max_drop_percent=max_drop_percent)
    diff = _diff(previous_entries, content.entries)
    status: Literal["published", "blocked"] = (
        "blocked" if any(c.level == "blocco" for c in checks) else "published")

    # 7. Puntatore, con scrittura condizionata e nessun nuovo tentativo.
    if status == "published":
        payload = _dump({"snapshot": snapshot_id, "etag_prev": pointer_etag})
        try:
            if pointer_etag is None:
                moved = store.put_if_absent(pointer_key, payload)
            else:
                moved = store.put_if_match(pointer_key, payload, pointer_etag)
        except Exception:
            raise SnapshotWriteError(pointer_key) from None
        if moved is None:
            raise PointerConflictError(pointer_key)
        # 8. Marcatore di pubblicazione, dopo lo spostamento: un guasto non annulla la
        # pubblicazione (il puntatore e' gia' spostato), resta visibile come `solo_report`.
        marker_key = f"{base}/history/{snapshot_id}.json"
        try:
            written = store.put_if_absent(marker_key, _dump({
                "snapshot": snapshot_id, "run_id": request.run_id, "previous": previous_id}))
        except Exception:
            written = None
        if written is None:
            checks.append(CheckOutcome(name="history_marker", level="solo_report",
                                       reason="marker_write_failed",
                                       detail="publication marker not written"))

    return PublishResult(
        status=status, snapshot_id=snapshot_id, previous_snapshot_id=previous_id,
        entries=len(content.entries), withheld=content.withheld, checks=checks, diff=diff,
        notes=notes, run_id=request.run_id)
