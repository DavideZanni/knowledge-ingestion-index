"""Scelta delle versioni correnti del programma civile (spec I10 §4.1) e regola delle edizioni SP.

Funzioni pure su dati: nessun I/O, nessuna lettura dell'ora. Il risultato non dipende dall'ordine
d'ingresso. Messaggi e dettagli contengono solo chiavi, etichette di versione e nomi di motivo.
"""

from collections import defaultdict
from collections.abc import Iterable
from typing import Literal

from ingestion.models import Contract, ExtractionRecord, RecordStatus
from ingestion.publish.corrections import CorrectionRef

REASON_BLOCKED = "blocked"
REASON_SUPERSEDED_VERSION = "superseded_version"
REASON_AMBIGUOUS_VERSION = "ambiguous_version"
REASON_AMBIGUOUS_EXTRACTION = "ambiguous_extraction"
REASON_AMBIGUOUS_EDITION = "ambiguous_edition"
REASON_SOURCE_DELETED = "source_deleted"
REASON_LISTING_INCOMPLETE = "listing_incomplete"
REASON_INCOMPLETE_RECORD = "incomplete_record"

NOTE_INVENTORY_INCOMPLETE = "inventario incompleto: nessuna uscita"


class PublishableRecord(Contract):
    """Estrazione pronta per la pubblicazione, con la sua chiave."""

    record: ExtractionRecord
    extracted_at: str  # ISO 8601 UTC, fornita dal chiamante (DI10-4)
    correction: CorrectionRef | None = None  # I11: marcatore di correzione umana


class Inventory(Contract):
    """Elenco delle chiavi dei documenti attesi."""

    keys: frozenset[str]
    complete: bool


class WithheldItem(Contract):
    """Documento trattenuto, cioè non pubblicato, con il motivo."""

    document_key: str | None
    source_key: str | None
    record_key: str | None
    reason: str
    detail: str


class Selected(Contract):
    """Estrazione scelta per la pubblicazione."""

    record: ExtractionRecord
    state: Literal["complete", "needs_review"]
    correction: CorrectionRef | None = None


class CivilSelection(Contract):
    """Risultato della selezione civile: documenti scelti e documenti trattenuti."""

    current: list[Selected]
    withheld: list[WithheldItem]
    notes: list[str]


def _withheld(record: ExtractionRecord, reason: str, detail: str) -> WithheldItem:
    doc = record.document
    return WithheldItem(document_key=doc.document_key, source_key=doc.source.key,
                        record_key=record.record_key, reason=reason, detail=detail)


def _dedupe_extractions(candidates: list[ExtractionRecord], preferred: str | None,
                        withheld: list[WithheldItem]) -> list[ExtractionRecord]:
    """Stesso file (sha256) con più record: vince l'impronta preferita, altrimenti ambiguo."""
    by_sha: dict[str, list[ExtractionRecord]] = defaultdict(list)
    for record in candidates:
        by_sha[record.document.source.sha256].append(record)
    kept: list[ExtractionRecord] = []
    for sha in sorted(by_sha):
        group = sorted(by_sha[sha], key=lambda r: (r.record_key, r.document.source.key))
        fingerprints = {r.pipeline.fingerprint for r in group}
        if len(fingerprints) == 1:
            kept.append(group[0])  # stesso contenuto e stessa impronta: un solo candidato
            continue
        match = [r for r in group if preferred is not None and r.pipeline.fingerprint == preferred]
        if match:
            kept.append(match[0])
            continue
        withheld.extend(_withheld(r, REASON_AMBIGUOUS_EXTRACTION,
                                  f"{len(fingerprints)} pipeline fingerprints for the same file, "
                                  "none preferred")
                        for r in group)
    return kept


def _pick_version(group: list[ExtractionRecord], withheld: list[WithheldItem]
                  ) -> ExtractionRecord | None:
    if len({r.document.version.kind for r in group}) > 1:
        withheld.extend(_withheld(r, REASON_AMBIGUOUS_VERSION, "mixed version kinds")
                        for r in group)
        return None
    levels: dict[tuple[int, ...], list[ExtractionRecord]] = defaultdict(list)
    for record in group:
        levels[record.document.version.ordinal].append(record)
    winner: ExtractionRecord | None = None
    for ordinal in sorted(levels, reverse=True):
        members = sorted(levels[ordinal], key=lambda r: (r.document.source.sha256, r.record_key))
        if winner is not None:
            withheld.extend(
                _withheld(r, REASON_SUPERSEDED_VERSION,
                          f"superseded by {winner.document.version.label}") for r in members)
        elif len({r.document.source.sha256 for r in members}) > 1:
            withheld.extend(_withheld(r, REASON_AMBIGUOUS_VERSION,
                                      "same version, different content") for r in members)
        else:
            winner = members[0]
            withheld.extend(
                _withheld(r, REASON_SUPERSEDED_VERSION, "same content as the current record")
                for r in members[1:])
    return winner


def select_civil(items: Iterable[PublishableRecord], *, inventory: Inventory | None,
                 preferred_fingerprint: str | None) -> CivilSelection:
    """Sceglie quali estrazioni civili pubblicare e quali trattenere.

    Riceve gli elementi, l'inventario e l'impronta preferita; restituisce la selezione.
    """
    withheld: list[WithheldItem] = []
    notes: set[str] = set()
    blocked: list[ExtractionRecord] = []
    candidates: list[ExtractionRecord] = []
    markers: dict[str, CorrectionRef] = {}
    for item in items:
        record = item.record
        if item.correction is not None:
            markers[record.record_key] = item.correction
        if record.status == RecordStatus.blocked:
            blocked.append(record)
        elif not record.complete:
            withheld.append(_withheld(record, REASON_INCOMPLETE_RECORD, "record not complete"))
        else:
            candidates.append(record)

    candidates = _dedupe_extractions(candidates, preferred_fingerprint, withheld)

    can_remove = inventory is not None and inventory.complete
    if inventory is None:
        if candidates or blocked:
            notes.add(NOTE_INVENTORY_INCOMPLETE)
    elif not inventory.complete and any(
            r.document.source.key not in inventory.keys for r in candidates):
        notes.add(NOTE_INVENTORY_INCOMPLETE)
    present: list[ExtractionRecord] = []
    for record in candidates:
        if can_remove and record.document.source.key not in inventory.keys:  # type: ignore[union-attr]
            withheld.append(_withheld(record, REASON_SOURCE_DELETED, "source no longer present"))
        else:
            present.append(record)

    groups: dict[str, list[ExtractionRecord]] = defaultdict(list)
    for record in present:
        groups[record.document.document_key].append(record)
    winners: dict[str, ExtractionRecord] = {}
    for key in sorted(groups):
        winner = _pick_version(groups[key], withheld)
        if winner is not None:
            winners[key] = winner

    for record in blocked:
        doc = record.document
        current = winners.get(doc.document_key)
        if current is not None and current.document.version.ordinal < doc.version.ordinal:
            detail = (f"resta corrente {current.document.version.label} "
                      f"al posto di {doc.version.label}")
        else:
            detail = f"version {doc.version.label} blocked"
        withheld.append(_withheld(record, REASON_BLOCKED, detail))

    current_list = [
        Selected(record=winners[key],
                 state="needs_review" if winners[key].status == RecordStatus.needs_review
                 else "complete",
                 correction=markers.get(winners[key].record_key))
        for key in sorted(winners)]
    withheld.sort(key=lambda w: (w.document_key or "", w.record_key or "", w.reason))
    return CivilSelection(current=current_list, withheld=withheld, notes=sorted(notes))


# --- Schede processo (D-28) ---------------------------------------------------------------------


class SpTableEdition(Contract):
    """Edizione di una tabella SP."""

    table_id: str
    edition: int
    date: str | None
    document_key: str


class SpEditionChoice(Contract):
    """Edizioni SP scelte e scartate per ogni tabella."""

    chosen: list[SpTableEdition]
    withheld: list[WithheldItem]
    notes: list[str]


def _sp_withheld(row: SpTableEdition, reason: str, detail: str) -> WithheldItem:
    return WithheldItem(document_key=row.document_key, source_key=None, record_key=None,
                        reason=reason, detail=detail)


def pick_sp_editions(rows: Iterable[SpTableEdition]) -> SpEditionChoice:
    """Per ogni tabella SP sceglie l'edizione da usare; restituisce la scelta."""
    by_table: dict[str, set[SpTableEdition]] = defaultdict(set)
    for row in rows:
        by_table[row.table_id].add(row)
    chosen: list[SpTableEdition] = []
    withheld: list[WithheldItem] = []
    notes: list[str] = []
    for table in sorted(by_table):
        group = sorted(by_table[table], key=lambda r: (r.edition, r.date or "", r.document_key),
                       reverse=True)
        top = [r for r in group if r.edition == group[0].edition]
        lower = [r for r in group if r.edition != group[0].edition]
        withheld.extend(_sp_withheld(r, REASON_SUPERSEDED_VERSION,
                                     f"table {table}: edition {top[0].edition} is current")
                        for r in lower)
        if len(top) == 1:
            chosen.append(top[0])
            continue
        newest = max(r.date or "" for r in top)
        newest_rows = [r for r in top if (r.date or "") == newest]
        if newest == "" or len(newest_rows) > 1:
            withheld.extend(_sp_withheld(r, REASON_AMBIGUOUS_EDITION,
                                         f"table {table}: edition {r.edition} and date tie")
                            for r in top)
            continue
        chosen.append(newest_rows[0])
        notes.append(f"table {table}: edition {top[0].edition} decided by date")
        withheld.extend(_sp_withheld(r, REASON_SUPERSEDED_VERSION,
                                     f"table {table}: newer date at the same edition")
                        for r in top if r is not newest_rows[0])
    return SpEditionChoice(chosen=chosen, withheld=withheld, notes=notes)
