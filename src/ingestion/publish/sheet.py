"""Foglio di revisione v2 -> file di correzione (I11, spec §4). Libreria, nessuna scrittura.

`notes` ed `error_type` non vengono mai letti; gli scarti portano solo il numero di riga (la prima
riga dati del CSV e' la 2, dopo l'intestazione) e un motivo da elenco chiuso, mai il contenuto.
"""

import json
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError

from ingestion.models import Contract, DocType, Program
from ingestion.publish.corrections import Correction

MAX_PAGE_TEXT_CHARS = 200_000
SHEET_REASONS = (
    "invalid_key", "unknown_document", "invalid_page", "page_not_found", "empty_row", "mixed_row",
    "text_too_long", "invalid_flag", "invalid_field_path", "duplicate_page", "duplicate_field",
    "empty_correction", "invalid_correction")


class SheetDocument(Contract):
    """Cio' che il resolver sa del documento: pagine esistenti e pagine da rivedere."""

    pages: frozenset[int]
    needs_review_pages: frozenset[int]


class DiscardedRow(Contract):
    """Riga del foglio scartata, con il numero di riga e il motivo."""

    row: int
    reason: str


class SheetKey(Contract):
    """Chiave di un documento nel foglio: programma, tipo e impronta."""

    program: Program
    doc_type: DocType
    sha256: str


class SheetCorrection(SheetKey):
    """Correzione ricavata da una riga del foglio, con la chiave del documento."""

    correction: Correction


class SheetResult(Contract):
    """Risultato della lettura del foglio: correzioni valide e righe scartate."""

    corrections: list[SheetCorrection]
    discarded: list[DiscardedRow]
    held_back: list[SheetKey]  # documenti con righe scartate: nessun file parziale


class _Reject(Exception):
    def __init__(self, reason: str):
        self.reason = reason


class _Parsed(Contract):
    row: int
    key: SheetKey
    page: int | None
    text: str
    path: str | None
    value: Any
    reviewer_ok: bool | None
    release: bool


def _flag(raw: str) -> bool | None:
    value = raw.strip().lower()
    if value not in ("", "si", "no"):
        raise _Reject("invalid_flag")
    return None if not value else value == "si"


def _field_value(raw: str) -> Any:
    """`field_value` e' JSON (numeri, liste, oggetti, true/false/null); se non lo e', ripiego alla
    stringa cosi' com'e' (D-68). Il testo di una pagina e' limitato a `MAX_PAGE_TEXT_CHARS`."""
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def _cell(row: Mapping[str, str | None], name: str) -> str:
    value = row.get(name)
    return value if isinstance(value, str) else ""


def _parse_row(number: int, row: Mapping[str, str],
               resolver: Callable[[Program, DocType, str], SheetDocument | None]
               ) -> tuple[_Parsed, SheetDocument]:
    try:
        key = SheetKey(program=Program(_cell(row, "program").strip()),
                       doc_type=DocType(_cell(row, "doc_type").strip()),
                       sha256=_cell(row, "sha256").strip())
    except ValueError:
        raise _Reject("invalid_key") from None
    if not key.sha256:
        raise _Reject("invalid_key")
    doc = resolver(key.program, key.doc_type, key.sha256)
    if doc is None:
        raise _Reject("unknown_document")
    page_raw, path = _cell(row, "page").strip(), _cell(row, "field_path").strip()
    text = _cell(row, "corrected_text")
    reviewer_ok, release = _flag(_cell(row, "reviewer_ok")), _flag(_cell(row, "release"))
    if (page_raw and path) or (path and text.strip()):
        raise _Reject("mixed_row")
    if page_raw:
        if not (page_raw.isdigit() and int(page_raw) >= 1):
            raise _Reject("invalid_page")
        if int(page_raw) not in doc.pages:
            raise _Reject("page_not_found")
        if len(text) > MAX_PAGE_TEXT_CHARS:
            raise _Reject("text_too_long")
        page, value = int(page_raw), None
    elif path:
        if "" in path.split("."):
            raise _Reject("invalid_field_path")
        if not _cell(row, "field_value").strip():
            raise _Reject("empty_row")
        page, value = None, _field_value(_cell(row, "field_value"))
    else:
        raise _Reject("empty_row")
    parsed = _Parsed(row=number, key=key, page=page, text=text if text.strip() else "",
                     path=path or None,
                     value=value, reviewer_ok=reviewer_ok, release=bool(release))
    return parsed, doc


def sheet_to_corrections(rows: Iterable[Mapping[str, str]], *,
                         resolver: Callable[[Program, DocType, str], SheetDocument | None],
                         reviewed_by: str, clock: Callable[[], datetime]) -> SheetResult:
    """Trasforma le righe del foglio in correzioni.

    Riceve righe, resolver dei documenti, revisore e orologio; restituisce correzioni e scarti.
    """
    reviewed_at = clock().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    discarded: list[DiscardedRow] = []
    groups: dict[SheetKey, list[_Parsed]] = {}
    docs: dict[SheetKey, SheetDocument] = {}
    tainted: list[SheetKey] = []
    for number, row in enumerate(rows, start=2):
        try:
            parsed, doc = _parse_row(number, row, resolver)
        except _Reject as rejected:
            discarded.append(DiscardedRow(row=number, reason=rejected.reason))
            key = _key_of(row)
            if key is not None and key not in tainted and rejected.reason != "unknown_document":
                tainted.append(key)
            continue
        groups.setdefault(parsed.key, []).append(parsed)
        docs[parsed.key] = doc

    corrections: list[SheetCorrection] = []
    for key, parsed_rows in groups.items():
        if key in tainted:
            continue
        built = _build(key, parsed_rows, docs[key], reviewed_by, reviewed_at, discarded)
        if built is not None:
            corrections.append(built)
    held = [k for k in tainted if k in groups]
    discarded.sort(key=lambda d: d.row)
    return SheetResult(corrections=corrections, discarded=discarded, held_back=held)


def _key_of(row: Mapping[str, str]) -> SheetKey | None:
    try:
        key = SheetKey(program=Program(_cell(row, "program").strip()),
                       doc_type=DocType(_cell(row, "doc_type").strip()),
                       sha256=_cell(row, "sha256").strip())
    except ValueError:
        return None
    return key if key.sha256 else None


def _build(key: SheetKey, rows: list[_Parsed], doc: SheetDocument, reviewed_by: str,
           reviewed_at: str, discarded: list[DiscardedRow]) -> SheetCorrection | None:
    pages: dict[int, str] = {}
    fields: dict[str, Any] = {}
    seen: set[int] = set()
    confirmed: set[int] = set()
    refused = False
    for row in rows:
        if row.page is not None:
            if row.page in seen:
                discarded.append(DiscardedRow(row=row.row, reason="duplicate_page"))
                refused = True
                continue
            seen.add(row.page)
            if row.reviewer_ok:
                confirmed.add(row.page)
            if row.text:
                pages[row.page] = row.text
        elif row.path is not None:
            if row.path in fields:
                discarded.append(DiscardedRow(row=row.row, reason="duplicate_field"))
                refused = True
                continue
            fields[row.path] = row.value
    if refused:
        return None
    declined = any(r.reviewer_ok is False for r in rows)
    clears = bool(doc.needs_review_pages) and doc.needs_review_pages <= confirmed and not declined
    release = rows[0].release
    if not (pages or fields or clears or release):
        discarded.append(DiscardedRow(row=rows[0].row, reason="empty_correction"))
        return None
    try:
        correction = Correction(reviewed_by=reviewed_by, reviewed_at=reviewed_at, pages=pages,
                                fields=fields, clears_needs_review=clears, release=release)
    except ValidationError:
        discarded.append(DiscardedRow(row=rows[0].row, reason="invalid_correction"))
        return None
    return SheetCorrection(program=key.program, doc_type=key.doc_type, sha256=key.sha256,
                           correction=correction)
