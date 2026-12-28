"""Estrattore e controlli del tipo per le targhe macchina TM (spec I07, D-54 punti 4 e 5).

Braccio TI provvisorio: testo della pagina più, se c'è un renderer, l'immagine. Ogni targa e ogni
funzione restituite dal modello si cercano nel testo della pagina, ma il modello ha visto quel
testo: la ricerca NON è una prova indipendente e `check_tm` lo dichiara. La data viene dal nome.
"""

import re
from collections.abc import Callable, Iterable, Sequence

from pydantic import BaseModel

from ingestion.extractors.sp import (
    PROMPT_PATH as _SP_PROMPT_PATH,
)
from ingestion.extractors.sp import (
    PageClient,
    PageIndex,
    call_page,
    classify_row,
    failed_page,
    header_signatures,
    render_page_text,
    rows_check,
    valid_date,
)
from ingestion.llm import ModelImage, ModelMessage, ModelRequest, ModelText
from ingestion.models import (
    CheckLevel,
    CheckResult,
    Contract,
    DocumentRef,
    PageOutcome,
    PageResult,
    PageText,
    ReasonCode,
    RowStatus,
    StepVersion,
    TmExtraction,
    TmPlate,
    VersionKind,
    VersionRef,
)

EXTRACTOR = StepVersion(name="tm", version="0.1.0")
PROMPT_VERSION = "tm_plates.v2"  # v2: anche le targhe elencate nel testo (paragrafi «T.M. ...»)
PURPOSE = "tm_plates"
PROMPT_PATH = _SP_PROMPT_PATH.parents[1] / "tm" / f"{PROMPT_VERSION}.txt"
SYSTEM_PROMPT = PROMPT_PATH.read_text(encoding="utf-8")


# --- Nome del file ------------------------------------------------------------------------------


class TmName(Contract):
    """Nome di un file TM: contiene la data in formato AAAAMMGG."""
    date: str  # AAAAMMGG

    @property
    def version(self) -> VersionRef:
        """Restituisce la versione del documento, ricavata dalla data."""
        return VersionRef(kind=VersionKind.date, label=self.date, ordinal=(int(self.date),))


def parse_tm_name(stem: str) -> TmName | ReasonCode:
    """`TM_<descrizione>_<AAAAMMGG>`, senza `chN`. Mai eccezioni: un motivo."""
    segments = stem.split("_")
    if len(segments) < 2 or segments[0] != "TM":
        return ReasonCode.unparsable_name
    last = segments[-1]
    if not last.isdigit():
        return ReasonCode.missing_version
    if not valid_date(last):
        return ReasonCode.unparsable_version
    return TmName(date=last)


# --- Regola della TM corrente (D-54 punto 4) ----------------------------------------------------


class TmChoice(Contract):
    """Scelta tra le targhette TM: quella attuale, le sostituite e le ambigue."""
    current: str | None
    superseded: list[str]
    ambiguous: list[str]


def pick_tm_current(items: Iterable[tuple[str, str]]) -> TmChoice:
    """Una sola TM corrente: la data più recente. Pari data = ambigua, nessuna corrente."""
    pairs = sorted(items, key=lambda p: (p[1], p[0]), reverse=True)
    if not pairs:
        return TmChoice(current=None, superseded=[], ambiguous=[])
    top = [key for key, date in pairs if date == pairs[0][1]]
    rest = [key for key, date in pairs if date != pairs[0][1]]
    if len(top) == 1:
        return TmChoice(current=top[0], superseded=rest, ambiguous=[])
    return TmChoice(current=None, superseded=rest, ambiguous=sorted(top))


# --- Uscita del modello -------------------------------------------------------------------------


class TmPlateOutput(BaseModel):
    """Targhetta TM restituita dal modello: codice, funzioni e se è annullata."""
    plate: str | None
    functions: list[str]
    cancelled: bool
    table_index: int | None
    row: int | None


class TmPageOutput(BaseModel):
    """Output del modello per una pagina TM: l'elenco delle targhette."""
    plates: list[TmPlateOutput]


# --- Estrazione ---------------------------------------------------------------------------------


def extract_tm(document: DocumentRef, pages: Sequence[PageResult], client: PageClient, *,
               model_id: str | None = None,
               render: Callable[[int], bytes] | None = None) -> TmExtraction:
    """Estrae le targhette dalle pagine di un documento TM usando il modello."""
    headers = header_signatures(pages)
    out_pages: list[PageResult] = []
    plates: list[TmPlate] = []
    model_called = False
    for page in pages:
        if page.text is None or page.outcome == PageOutcome.failed:
            out_pages.append(page)
            continue
        blocks: list[ModelText | ModelImage] = [ModelText(text=render_page_text(page.text))]
        if render is not None:
            blocks.append(ModelImage(format="png", data=render(page.page_number)))
        request = ModelRequest(system=SYSTEM_PROMPT, purpose=PURPOSE,
                               messages=[ModelMessage(role="user", blocks=blocks)])
        value, reason = call_page(client, request, TmPageOutput)
        if reason is not None or not isinstance(value, TmPageOutput):
            out_pages.append(failed_page(page, reason or ReasonCode.schema_invalid))
            continue
        model_called = True
        out_pages.append(page)
        index = PageIndex(page.text)
        for out in value.plates:
            status, refs = classify_row([out.plate, *out.functions], out.cancelled,
                                        out.table_index, out.row, index, headers)
            plates.append(TmPlate(plate=out.plate, functions=out.functions,
                                  page_number=page.page_number, row_index=len(plates),
                                  status=status, cell_refs=refs))
    statuses = [p.status for p in plates]
    date = str(document.version.ordinal[0]) if document.version.kind == VersionKind.date else None
    return TmExtraction(
        date=date, pages=out_pages, plates=plates,
        rows_ok=statuses.count(RowStatus.ok), rows_review=statuses.count(RowStatus.needs_review),
        rows_cancelled=statuses.count(RowStatus.annullata), rows_total=len(plates),
        extractor=EXTRACTOR, model=model_id if model_called else None,
        prompt_version=PROMPT_VERSION if model_called else None)


def check_tm(extraction: TmExtraction) -> list[CheckResult]:
    """Controlla l'estrazione TM e restituisce i risultati dei controlli."""
    by_page: dict[int, list[RowStatus]] = {}
    for plate in extraction.plates:
        by_page.setdefault(plate.page_number, []).append(plate.status)
    uncovered = uncovered_plate_pages(extraction)
    return [
        rows_check("plates", extraction.pages, by_page, extraction.rows_total),
        # Il modello ha visto il testo in cui si cercano i valori: non è prova indipendente
        # (D-54 punto 5, D-51). Resta da rivedere finché non c'è un controllo indipendente.
        CheckResult(name="independent_proof", level=CheckLevel.needs_review,
                    reason=ReasonCode.independent_proof_missing),
        # L'esito di pagina non prova la copertura: una targa scritta sulla pagina deve
        # comparire fra le targhe estratte (su quella pagina o su un'altra).
        CheckResult(name="plate_coverage",
                    level=CheckLevel.needs_review if uncovered else CheckLevel.ok,
                    reason=ReasonCode.fidelity_check_failed if uncovered else None,
                    pages=uncovered),
    ]


# --- Copertura delle targhe ---------------------------------------------------------------------
# Prove che una pagina elenca targhe: codici dopo «T.M.» nel testo (paragrafi «3.2.1.1 T.M. AB 001
# - AB 308, ...») e celle sotto una colonna d'intestazione «Targa»/«T.M.». Una citazione di «T.M.»
# senza codice (definizioni, conteggi) non è una prova; i codici fatti di sole lettere si vedono
# solo nelle colonne.

_PLATE_CODE = r"(?:[A-Z]{1,4}\s?/?\s?)?\d{2,6}"
_PLATE_SEP = r"\s*(?:-|\u2013|\u2014|\ufffd|\be\b|&)\s*"
_PLATE_LIST_RE = re.compile(
    rf"\bT\.\s?M\.\s+({_PLATE_CODE}(?:{_PLATE_SEP}{_PLATE_CODE})*)(?![\w/])")
_PLATE_HEADER_RE = re.compile(r"(?i)\btarga\b|\bT\.\s?M\.")
_HEADER_ROWS = 3  # righe in cima a una tabella in cui si cerca l'intestazione della targa


def _plate_key(code: str) -> str:
    return re.sub(r"\s+", "", code).casefold()


def page_plate_codes(text: PageText) -> set[str]:
    """Codici di targa che la pagina dichiara, normalizzati senza spazi."""
    codes: set[str] = set()
    for line in (*(ln.text for ln in text.lines), *(c.text for c in text.cells)):
        for match in _PLATE_LIST_RE.finditer(line):
            codes.update(_plate_key(c) for c in re.split(_PLATE_SEP, match[1]) if c.strip())
    tables: dict[int, dict[int, dict[int, str]]] = {}
    for cell in text.cells:
        tables.setdefault(cell.table_index, {}).setdefault(cell.row, {})[cell.col] = cell.text
    for grid in tables.values():
        top = sorted(grid)[:_HEADER_ROWS]
        heads = {(r, c) for r in top for c, t in grid[r].items() if _PLATE_HEADER_RE.search(t)}
        for head_row, col in heads:
            codes.update(_plate_key(t) for r, cells in grid.items() if r > head_row
                         and (t := cells.get(col, "")).strip()
                         and not _PLATE_HEADER_RE.search(t))
    return codes


def uncovered_plate_pages(extraction: TmExtraction) -> list[int]:
    """Pagine con un codice di targa che nessuna targa estratta del documento riporta: pagina
    con prova di targhe e risultato vuoto o incompleto."""
    found = {_plate_key(p.plate) for p in extraction.plates if p.plate}
    return sorted(p.page_number for p in extraction.pages
                  if p.text is not None and page_plate_codes(p.text) - found)
