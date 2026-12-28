"""Estrattore e controlli del tipo per le schede processo SP (spec I07, D-28, D-54).

Dalle pagine già lette (nativo o visivo) a una `SpExtraction`: una chiamata al modello per pagina
con schema di riga; ogni riga è poi controllata dal codice contro il testo della pagina (valore
trovato, riga di intestazione ripetuta, riferimenti di cella). genx e leap si prendono dalla cella
della colonna che ha quell'intestazione, non dalla colonna scelta dal modello. Righe annullate
conservate e marcate, righe dubbie `needs_review`, contatori coerenti. Il nome del file dà tabella,
edizione e data; l'edizione letta nel contenuto è solo un controllo. Nessun testo di documento in
log o motivi.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel

from ingestion.llm import (
    ModelMessage,
    ModelPermanentError,
    ModelRequest,
    ModelResult,
    ModelSchemaError,
    ModelTemporaryError,
    ModelText,
)
from ingestion.models import (
    CellRef,
    CheckLevel,
    CheckResult,
    Contract,
    DocumentRef,
    PageOutcome,
    PageResult,
    PageSource,
    PageText,
    ReasonCode,
    RowStatus,
    SpExtraction,
    SpRow,
    StepVersion,
    VersionKind,
    VersionRef,
)
from ingestion.publish.policy_civil import SpTableEdition

EXTRACTOR = StepVersion(name="sp", version="0.1.0")
PROMPT_VERSION = "sp_rows.v1"
PURPOSE = "sp_rows"
PROMPT_PATH = Path(__file__).resolve().parents[1] / "prompts" / "sp" / f"{PROMPT_VERSION}.txt"
SYSTEM_PROMPT = PROMPT_PATH.read_text(encoding="utf-8")

# D-54 punto 3: lista chiusa. Chiave = parola/sequenza nel nome (minuscolo, separata da "_").
SP_TABLES: dict[str, str] = {"cleaning_swab_etch": "cleaning_swab_etch", "fpi": "fpi"}

_EDITION_TOKEN_RE = re.compile(r"(?i)ed(\d+)")
_DIGITS_RE = re.compile(r"\d+")


# --- Nome del file ------------------------------------------------------------------------------


class SpName(Contract):
    """Nome di un file SP scomposto in identificativo tabella, edizione e data."""
    table_id: str
    edition: int
    date: str  # AAAAMMGG

    @property
    def version(self) -> VersionRef:
        """Restituisce la versione del documento, ricavata da edizione e data."""
        return VersionRef(kind=VersionKind.edition_date, label=f"ed{self.edition}_{self.date}",
                          ordinal=(self.edition, int(self.date)))


def valid_date(text: str) -> bool:
    """Dice se il testo è una data valida nel formato AAAAMMGG."""
    if not re.fullmatch(r"\d{8}", text):
        return False
    try:
        datetime.strptime(text, "%Y%m%d")
    except ValueError:
        return False
    return True


def parse_sp_name(stem: str) -> SpName | ReasonCode:
    """`SP_<tabella>_Ed_<N>_<AAAAMMGG>` o `ed<N>` senza separatore. Mai eccezioni: un motivo."""
    segments = stem.split("_")
    if len(segments) < 3 or segments[0] != "SP":
        return ReasonCode.unparsable_name
    last = segments[-1]
    if last.isdigit():
        if not valid_date(last):
            return ReasonCode.unparsable_version
        date, rest = last, segments[:-1]
    else:
        return ReasonCode.missing_version
    edition_match = _EDITION_TOKEN_RE.fullmatch(rest[-1])
    if edition_match is not None:
        edition, table_words = int(edition_match[1]), rest[1:-1]
    elif len(rest) >= 3 and rest[-2].lower() == "ed" and rest[-1].isdigit():
        edition, table_words = int(rest[-1]), rest[1:-2]
    else:
        return ReasonCode.missing_version
    joined = "_".join(w.lower() for w in table_words)
    table = next((tid for key, tid in SP_TABLES.items()
                  if re.search(rf"(?:^|_){re.escape(key)}(?:_|$)", joined)), None)
    if table is None:
        return ReasonCode.unsupported_table_id
    return SpName(table_id=table, edition=edition, date=date)


def sp_edition(document: DocumentRef, document_key: str) -> SpTableEdition:
    """Dati per la regola dell'edizione corrente (`policy_civil.pick_sp_editions`)."""
    ordinal = document.version.ordinal
    return SpTableEdition(table_id=document.doc_code, edition=ordinal[0],
                          date=str(ordinal[1]) if len(ordinal) > 1 else None,
                          document_key=document_key)


# --- Uscita del modello -------------------------------------------------------------------------


class SpRowOutput(BaseModel):
    """Riga di tabella SP restituita dal modello."""
    scheda: str | None
    trattamento: str | None
    genx: str | None
    leap: str | None
    cancelled: bool
    table_index: int | None
    row: int | None


class SpPageOutput(BaseModel):
    """Output del modello per una pagina SP: edizione e righe."""
    edition: str | None
    rows: list[SpRowOutput]


# --- Parti comuni a SP e TM (usate anche da tm.py) ----------------------------------------------


class PageClient(Protocol):
    """Interfaccia del client che chiede al modello una risposta JSON per una pagina."""
    def call_json(self, request: ModelRequest, schema: type) -> ModelResult:
        """Invia la richiesta e restituisce la risposta del modello validata con lo schema."""
        ...


def norm(text: str) -> str:
    """Normalizza il testo: spazi singoli e minuscole, per confronti senza distinzioni."""
    return " ".join(text.split()).casefold()


def render_page_text(text: PageText) -> str:
    """Il livello testo della pagina per il modello; le righe di tabella portano le coordinate."""
    parts = ["Lines:", *(ln.text for ln in text.lines)]
    rows: dict[tuple[int, int], dict[int, str]] = {}
    for cell in text.cells:
        rows.setdefault((cell.table_index, cell.row), {})[cell.col] = cell.text
    if rows:
        parts.append("Table rows:")
        for (ti, ri), cols in sorted(rows.items()):
            cells = [cols.get(c, "") for c in range(max(cols) + 1)]
            parts.append(f"[t{ti} r{ri}] " + " | ".join(cells))
    if text.header_footer:
        parts.extend(["Headers and footers:", *text.header_footer])
    if text.deleted_text:
        parts.extend(["Struck-through text:", *(d.text for d in text.deleted_text)])
    return "\n".join(parts)


class PageIndex:
    """Cosa c'è sulla pagina, per il controllo dei valori restituiti dal modello."""

    def __init__(self, text: PageText) -> None:
        self.valid = [norm(t) for t in (*(ln.text for ln in text.lines),
                                        *(c.text for c in text.cells))]
        self.deleted = [norm(d.text) for d in text.deleted_text]
        self.rows: dict[tuple[int, int], list[CellRef]] = {}
        for cell in sorted(text.cells, key=lambda c: (c.table_index, c.row, c.col)):
            self.rows.setdefault((cell.table_index, cell.row), []).append(
                CellRef(table_index=cell.table_index, row=cell.row, col=cell.col))

    def found(self, values: Sequence[str], in_deleted: bool = False) -> bool:
        """Dice se tutti i valori compaiono nel testo valido (o in quello cancellato)."""
        pool = self.deleted if in_deleted else self.valid
        return all(any(norm(v) in item for item in pool) for v in values)


def header_signatures(pages: Sequence[PageResult]) -> set[tuple[str, ...]]:
    """La riga 0 di ogni tabella di ogni pagina: l'intestazione, anche quando si ripete."""
    signatures: set[tuple[str, ...]] = set()
    for page in pages:
        if page.text is None:
            continue
        first: dict[int, dict[int, str]] = {}
        for cell in page.text.cells:
            if cell.row == 0:
                first.setdefault(cell.table_index, {})[cell.col] = cell.text
        for cols in first.values():
            signature = tuple(n for _, t in sorted(cols.items()) if (n := norm(t)))
            if signature:
                signatures.add(signature)
    return signatures


def classify_row(values: Sequence[str | None], cancelled: bool, table_index: int | None,
                 row: int | None, index: PageIndex, headers: set[tuple[str, ...]]
                 ) -> tuple[RowStatus, list[CellRef]]:
    """Stato della riga e riferimenti di cella; ogni dubbio è `needs_review`, mai una riga persa."""
    given = [v for v in values if v is not None and v.strip()]
    refs = (index.rows.get((table_index, row), [])
            if table_index is not None and row is not None else [])
    if not given or tuple(norm(v) for v in given) in headers:
        return RowStatus.needs_review, refs
    in_valid = index.found(given)
    in_deleted = index.found(given, in_deleted=True)
    if cancelled:
        return (RowStatus.annullata if in_valid or in_deleted else RowStatus.needs_review), refs
    if in_valid and refs:
        return RowStatus.ok, refs
    if in_deleted and not in_valid:
        return RowStatus.annullata, refs
    return RowStatus.needs_review, refs


def failure_reason(exc: Exception) -> ReasonCode | None:
    """D-47: stesso instradamento del lettore visivo. Altre eccezioni sono bug e si propagano."""
    if isinstance(exc, ModelTemporaryError):
        return ReasonCode.model_unavailable
    if isinstance(exc, ModelPermanentError):
        return (ReasonCode.model_refused if exc.kind == "refusal"
                else ReasonCode.model_request_rejected)
    if isinstance(exc, ModelSchemaError):
        return ReasonCode.schema_invalid
    return None


def call_page(client: PageClient, request: ModelRequest, schema: type[BaseModel]
              ) -> tuple[BaseModel | None, ReasonCode | None]:
    """Chiama il modello per una pagina; restituisce (valore, None) o (None, motivo errore)."""
    try:
        return client.call_json(request, schema).value, None
    except (ModelTemporaryError, ModelPermanentError, ModelSchemaError) as exc:
        return None, failure_reason(exc)


def failed_page(page: PageResult, reason: ReasonCode) -> PageResult:
    """Restituisce la pagina segnata come fallita con il motivo indicato."""
    return PageResult(page_number=page.page_number, outcome=PageOutcome.failed,
                      reasons=[reason], text=page.text)


def rows_check(name: str, pages: Sequence[PageResult], statuses_by_page: dict[int, list[RowStatus]],
               total: int) -> CheckResult:
    """Esito sintetico sulle righe: pagine non lette, righe dubbie, nessuna riga."""
    failed = [p for p in pages if p.outcome == PageOutcome.failed]
    reasons = [r for p in failed for r in p.reasons]
    readable = len(pages) - len(failed)
    if not pages or readable == 0:
        return CheckResult(name=name, level=CheckLevel.block,
                           reason=reasons[0] if reasons else ReasonCode.no_text,
                           pages=[p.page_number for p in failed])
    if failed:
        return CheckResult(name=name, level=CheckLevel.needs_review, reason=reasons[0],
                           pages=[p.page_number for p in failed])
    doubtful = sorted(n for n, st in statuses_by_page.items() if RowStatus.needs_review in st)
    if doubtful:
        return CheckResult(name=name, level=CheckLevel.needs_review,
                           reason=ReasonCode.fidelity_check_failed, pages=doubtful)
    if total == 0:
        return CheckResult(name=name, level=CheckLevel.needs_review,
                           reason=ReasonCode.no_text)
    return CheckResult(name=name, level=CheckLevel.ok, reason=None)


# --- Colonne dall'intestazione (rischio R-a della spec I07) -------------------------------------
# Il modello sceglie la colonna di ogni valore e può sbagliarla (ASTM al posto di GEnx, valore
# spostato dopo una cella vuota). genx e leap si prendono quindi dalla cella della riga sotto
# l'intestazione che li nomina; senza quella intestazione restano vuoti e la pagina va rivista.

_SCHEDA_HEADER_RE = re.compile(r"(?i)^\W*(?:nr|n|numero)?\.?\s*scheda\b")
_TREATMENT_HEADER_RE = re.compile(r"(?i)^\W*trattamento\b")
FIELD_HEADERS: dict[str, re.Pattern[str]] = {
    "genx": re.compile(r"(?i)\bgen\s?x\b"),
    "leap": re.compile(r"(?i)\bleap\b"),
}
_MAX_LEVELS_ABOVE = 2  # livelli d'intestazione sopra la riga con «scheda»
_MAX_LEVELS_BELOW = 2  # livelli sotto, con scheda e trattamento vuoti


@dataclass
class TableColumns:
    """Intestazione di una tabella: righe che la compongono e parti del titolo di ogni colonna,
    dall'alto in basso; `fields` è la colonna di genx e leap (None: non trovata o ambigua)."""

    header_rows: frozenset[int]
    labels: dict[int, list[str]]
    fields: dict[str, int | None] = field(default_factory=dict)


def _grids(text: PageText) -> dict[int, dict[int, dict[int, str]]]:
    grids: dict[int, dict[int, dict[int, str]]] = {}
    for cell in text.cells:
        grids.setdefault(cell.table_index, {}).setdefault(cell.row, {})[cell.col] = cell.text
    return grids


def _column_of(row: dict[int, str], pattern: re.Pattern[str]) -> int | None:
    return next((c for c, t in sorted(row.items()) if pattern.match(t.strip())), None)


def _header(grid: dict[int, dict[int, str]]) -> TableColumns | None:
    """La riga con l'intestazione «scheda», le righe sopra (livelli superiori) e quelle sotto che
    ripetono «scheda» o hanno scheda e trattamento vuoti (livelli inferiori)."""
    rows = sorted(grid)
    anchor = next((r for r in rows if _column_of(grid[r], _SCHEDA_HEADER_RE) is not None), None)
    if anchor is None:
        return None
    scheda_col = _column_of(grid[anchor], _SCHEDA_HEADER_RE)
    treatment_col = _column_of(grid[anchor], _TREATMENT_HEADER_RE)
    header = [r for r in rows if anchor - _MAX_LEVELS_ABOVE <= r <= anchor]
    below = 0
    for r in (r for r in rows if r > anchor):
        cells = grid[r]
        if r != header[-1] + 1:
            break
        if _column_of(cells, _SCHEDA_HEADER_RE) is None:
            empty = all(not cells.get(c, "").strip() or _TREATMENT_HEADER_RE.match(cells[c])
                        for c in (scheda_col, treatment_col) if c is not None)
            below += 1
            if not empty or below > _MAX_LEVELS_BELOW:
                break
        header.append(r)
    labels: dict[int, list[str]] = {}
    for r in header:
        for c, text in grid[r].items():
            labels.setdefault(c, []).extend(p.strip() for p in text.splitlines() if p.strip())
    return TableColumns(header_rows=frozenset(header), labels=labels)


def _label(parts: Sequence[str]) -> str:
    return norm(" ".join(parts))


def _field_of(parts: Sequence[str]) -> str | None:
    found = [f for f, pattern in FIELD_HEADERS.items() if pattern.search(" ".join(parts))]
    return found[0] if len(found) == 1 else None


def table_columns(pages: Sequence[PageResult]) -> dict[int, dict[int, TableColumns]]:
    """Per pagina e tabella, le colonne di genx e leap. Un'intestazione ripetuta con il solo
    livello inferiore (es. il codice della specifica) prende il campo che quel livello ha sotto
    il livello superiore su un'altra pagina del documento, solo se lì indica un campo solo."""
    found: dict[int, dict[int, TableColumns]] = {}
    lower: dict[str, set[str | None]] = {}
    for page in pages:
        if page.text is None:
            continue
        for ti, grid in _grids(page.text).items():
            columns = _header(grid)
            if columns is None:
                continue
            found.setdefault(page.page_number, {})[ti] = columns
            for parts in columns.labels.values():
                if len(parts) > 1:
                    lower.setdefault(norm(parts[-1]), set()).add(_field_of(parts))
    for tables in found.values():
        for columns in tables.values():
            for name in FIELD_HEADERS:
                direct = [c for c, parts in columns.labels.items() if _field_of(parts) == name]
                inherited = [c for c, parts in columns.labels.items()
                             if _field_of(parts) is None
                             and lower.get(_label(parts)) == {name}]
                candidates = direct or inherited
                columns.fields[name] = candidates[0] if len(candidates) == 1 else None
    return found


def _cell_text(grid: dict[int, dict[int, str]], row: int, col: int | None) -> str | None:
    text = grid.get(row, {}).get(col, "") if col is not None else ""
    return text.strip() or None


def _from_header(out: "SpRowOutput", grids: dict[int, dict[int, dict[int, str]]],
                 columns: dict[int, TableColumns]) -> "SpRowOutput":
    """genx e leap dalla cella sotto la loro intestazione. Righe annullate, vuote, senza coordinate
    o di tabelle senza intestazione riconosciuta restano come le ha date il modello."""
    given = (out.scheda, out.trattamento, out.genx, out.leap)
    if out.cancelled or out.table_index is None or out.row is None or not any(
            v and v.strip() for v in given):
        return out
    table = columns.get(out.table_index)
    grid = grids.get(out.table_index, {})
    if table is None or out.row in table.header_rows or out.row not in grid:
        return out
    return out.model_copy(update={f: _cell_text(grid, out.row, table.fields.get(f))
                                  for f in FIELD_HEADERS})


def missing_column_pages(pages: Sequence[PageResult]) -> list[int]:
    """Pagine lette dal modello con una tabella che ha l'intestazione «scheda» ma non quella di
    genx o di leap: la colonna può essere stata persa nella lettura. Sul livello testo nativo
    un'intestazione assente è assente nel documento (es. edizione senza colonna LEAP)."""
    visual = {p.page_number for p in pages
              if p.text is not None and p.text.source == PageSource.visual}
    return sorted(n for n, tables in table_columns(pages).items() if n in visual
                  and any(c.fields.get(f) is None for c in tables.values() for f in FIELD_HEADERS))


def visual_pages(pages: Sequence[PageResult]) -> list[int]:
    """Pagine lette dal modello senza prova: non quelle fallite né quelle confermate dalla
    seconda lettura (`cross_checked`, D-115)."""
    return [p.page_number for p in pages
            if p.text is not None and p.text.source == PageSource.visual
            and p.outcome not in {PageOutcome.failed, PageOutcome.cross_checked}]


# --- Estrazione ---------------------------------------------------------------------------------


def extract_sp(document: DocumentRef, pages: Sequence[PageResult], client: PageClient, *,
               model_id: str | None = None) -> SpExtraction:
    """`document.doc_code` è la tabella e `version.ordinal[0]` l'edizione (dal nome, D-54)."""
    headers = header_signatures(pages)
    columns = table_columns(pages)
    out_pages: list[PageResult] = []
    rows: list[SpRow] = []
    edition_content: str | None = None
    model_called = False
    for page in pages:
        if page.text is None or page.outcome == PageOutcome.failed:
            out_pages.append(page)
            continue
        request = ModelRequest(
            system=SYSTEM_PROMPT, purpose=PURPOSE,
            messages=[ModelMessage(role="user",
                                   blocks=[ModelText(text=render_page_text(page.text))])])
        value, reason = call_page(client, request, SpPageOutput)
        if reason is not None or not isinstance(value, SpPageOutput):
            out_pages.append(failed_page(page, reason or ReasonCode.schema_invalid))
            continue
        model_called = True
        out_pages.append(page)
        if edition_content is None and value.edition:
            found = _DIGITS_RE.search(value.edition)
            edition_content = str(int(found[0])) if found else None
        index = PageIndex(page.text)
        grids, page_columns = _grids(page.text), columns.get(page.page_number, {})
        for out in (_from_header(o, grids, page_columns) for o in value.rows):
            status, refs = classify_row(
                [out.scheda, out.trattamento, out.genx, out.leap], out.cancelled,
                out.table_index, out.row, index, headers)
            rows.append(SpRow(scheda=out.scheda, trattamento=out.trattamento, genx=out.genx,
                              leap=out.leap, page_number=page.page_number, row_index=len(rows),
                              status=status, cell_refs=refs))
    statuses = [r.status for r in rows]
    return SpExtraction(
        table_id=document.doc_code, edition=str(document.version.ordinal[0]),
        edition_content=edition_content, pages=out_pages, rows=rows,
        rows_ok=statuses.count(RowStatus.ok), rows_review=statuses.count(RowStatus.needs_review),
        rows_cancelled=statuses.count(RowStatus.annullata), rows_total=len(rows),
        extractor=EXTRACTOR, model=model_id if model_called else None,
        prompt_version=PROMPT_VERSION if model_called else None)


def check_sp(extraction: SpExtraction) -> list[CheckResult]:
    """Controlli del tipo. Le righe annullate non degradano l'esito. «Righe mancanti» non è
    controllato qui (incremento separato, D-52)."""
    by_page: dict[int, list[RowStatus]] = {}
    for row in extraction.rows:
        by_page.setdefault(row.page_number, []).append(row.status)
    mismatch = (extraction.edition_content is not None
                and extraction.edition_content != extraction.edition)
    visual = visual_pages(extraction.pages)
    missing = missing_column_pages(extraction.pages)
    return [
        rows_check("rows", extraction.pages, by_page, extraction.rows_total),
        CheckResult(name="edition_match",
                    level=CheckLevel.needs_review if mismatch else CheckLevel.ok,
                    reason=ReasonCode.edition_mismatch if mismatch else None),
        # Pagine lette dal modello senza prova indipendente restano da rivedere (D-51).
        CheckResult(name="independent_proof",
                    level=CheckLevel.needs_review if visual else CheckLevel.ok,
                    reason=ReasonCode.independent_proof_missing if visual else None,
                    pages=visual),
        # Intestazione «scheda» senza quella di genx o leap: colonna non letta o assente, mai
        # «non applicabile» (i valori restano vuoti).
        CheckResult(name="columns",
                    level=CheckLevel.needs_review if missing else CheckLevel.ok,
                    reason=ReasonCode.fidelity_check_failed if missing else None,
                    pages=missing),
    ]
