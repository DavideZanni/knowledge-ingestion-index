"""Estrattore RDR (spec I08): sezione Decision per posizione, ancore dal modello, testo ritagliato
dal livello testo del PDF.

Porting di `indexing/operators/rdr` (rdr_sections, decision_record, template_detector,
rdr_postprocess.parse_rdr_no, decision_extractor) su pdfplumber + PDFium (come `reader_new` di
E5). Il modello restituisce solo i campi e le ancore: il testo pubblicato è sempre il ritaglio del
PDF. Nessun messaggio, log o controllo contiene testo del documento (RQ-09, RK-12).
"""

import contextlib
import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from io import BytesIO
from itertools import pairwise
from pathlib import Path
from typing import Any, Literal

import pdfplumber
import pypdfium2 as pdfium
from pydantic import BaseModel, Field, model_validator

from ingestion.checks import check_completeness, check_reasons, record_status
from ingestion.llm import (
    MODEL_FAILURES,
    ModelImage,
    ModelMessage,
    ModelRequest,
    ModelText,
    ModelUsage,
    call_context,
    failure_reason,
)
from ingestion.models import (
    INDEPENDENCE_FOR_TEXT_LAYER,
    REASONS,
    BBox,
    CheckLevel,
    CheckResult,
    Contract,
    DecisionTextSource,
    DocType,
    DocumentRef,
    Evidence,
    EvidenceSource,
    EvidenceStatus,
    EvidenceSubject,
    ExtractionRecord,
    FileStatus,
    Location,
    PageOutcome,
    PageResult,
    PageSource,
    PageText,
    PipelineVersion,
    RdrDetectedType,
    RdrExtraction,
    RdrFigure,
    RdrSection,
    RdrSectionPage,
    RdrTemplate,
    ReasonCode,
    RecordStatus,
    StepVersion,
    TextLine,
    UnreadableDocument,
)

# pdfminer (sotto pdfplumber) scrive in DEBUG il contenuto delle pagine: mai testo nei log.
for _name in ("pdfminer", "pdfplumber"):
    logging.getLogger(_name).setLevel(logging.WARNING)

PROMPT_VERSION = "rdr_decision.v1"
# Variante senza immagini (pagine con testo nativo): celle di tabella al posto delle immagini.
TEXT_PROMPT_VERSION = "rdr_decision_text.v1"
PROMPT_PARTS = ("system", "intro", "retry_rdr_no")
PURPOSE = "rdr_decision"
EXTRACTOR = StepVersion(name="rdr", version="0.1.0")
CHECKS = StepVersion(name="rdr_checks", version="0.1.0")
READER = StepVersion(name="rdr_layout", version="0.1.0")

_PROMPTS_DIR = Path(__file__).resolve().parents[3] / "prompts" / "rdr"

_TITLES = (("decision of approval nominee", RdrSection.decision),
           ("description of deviation", RdrSection.description))

# Costanti di indexing/operators/rdr/rdr_sections.py (stesso valore, stesso significato).
_NOISE_RE = re.compile(
    r"nato|unclassified|releasable|rdr excel template|version\s*:"
    r"|rdr\s*no|submission\s*no|CONSORZIO|re-?use\s*/\s*deviation|deviation report"
    r"|decision of approval|description of deviation",
    re.I,
)
_PAGE_NUMBER_RE = re.compile(r"^(page\s+)?\d+(\s+of\s+\d+)?$|^of$", re.I)
_BANNER_LINE_RE = re.compile(
    r"^(nato|unclassified|restricted|nato unclassified|unclassified nato"
    r"|releasable to .*|rdr excel template|version\s*:\s*[\d.]*)$",
    re.I,
)
_HEADER_MAX_FRAC = 0.28
_FOOTER_MIN_FRAC = 0.88
_FIGURE_ROW_BAND_FRAC = 0.10
_BAND_PT = 6
_LINE_TOL_PT = 2
_TEMPLATE_PAGES = 3
_MIN_TEXT_CHARS = 50  # come la soglia di pagina con testo di I02 (DI02-2)

_TEMPLATE_A_ANCHORS = ("iwssc task number", "type of deviation/defect",
                       "decision of approval nominee")
_TEMPLATE_B_ANCHORS = ("ejpc ref no", "damage type", "mod. p/n", "mod. s/n")
_MIN_ANCHOR_MATCHES = 2

_DASH_CHARS = "-‐‑‒–—―−"
_QUOTE_MAP = {"‘": "'", "’": "'", "“": '"', "”": '"'}
_MIN_ANCHOR_WORDS = 4
_MIN_BARE_CHARS = 12
_NULL_TOKENS = {"", "-", "na", "n/a", "n/k", "none", "null", "nan"}


# --- Contratti ----------------------------------------------------------------------------------


class RdrSettings(Contract):
    """Impostazioni per la lettura degli RDR: modello, versione del prompt, limite immagini."""
    model_id: str
    prompt_version: str = PROMPT_VERSION
    max_images: int = Field(default=20, ge=1)  # come RDR_MAX_IMAGES_PER_CALL di oggi
    # False: nessuna immagine, celle di tabella delle pagine Decision (prompt TEXT_PROMPT_VERSION).
    send_images: bool = True
    fig_min_page_frac: float = 0.015
    fig_h_overlap: float = 0.85
    fig_v_gap: float = 3.0
    fig_strip_max_frac: float = 0.08

    @model_validator(mode="after")
    def _prompt_matches_inputs(self):
        if not self.send_images and self.prompt_version == PROMPT_VERSION:
            raise ValueError("the image prompt needs send_images")
        return self


class RdrModelOutput(BaseModel):
    """Contratto ridotto di `decision_extractor`: campi di intestazione e ancore."""

    rdr_no: str | None = None
    submission_no: str | None = None
    parts_to_be_marked_with_rdr_no: str | None = None
    decision_start_anchor: str | None = None
    decision_end_anchor: str | None = None


class RdrFailure(Contract):
    """Fallimento di un file RDR: stato del file e motivo."""
    status: FileStatus
    reason: ReasonCode


class RdrResult(Contract):
    """Esito dell'estrazione di un file: l'estrazione (con controlli e prove) oppure un guasto di
    file. Mai entrambi."""

    extraction: RdrExtraction | None
    checks: list[CheckResult] = Field(default_factory=list)
    evidence: list[Evidence] = Field(default_factory=list)
    usage: ModelUsage | None = None
    failure: RdrFailure | None = None

    @model_validator(mode="after")
    def _one_of(self):
        if (self.extraction is None) == (self.failure is None):
            raise ValueError("exactly one of extraction and failure")
        return self

    @property
    def record_status(self) -> RecordStatus:
        """Calcola lo stato del record dai controlli e dagli esiti delle pagine."""
        return record_status(self.checks, self._extraction().pages)

    @property
    def reasons(self) -> list[ReasonCode]:
        """Restituisce i motivi distinti dei controlli non superati, senza ripetizioni."""
        return check_reasons(self.checks)

    @property
    def complete(self) -> bool:
        """Dice se nessuna pagina è fallita."""
        return all(p.outcome is not PageOutcome.failed for p in self._extraction().pages)

    def _extraction(self) -> RdrExtraction:
        if self.extraction is None:
            raise ValueError("no extraction")
        return self.extraction


def pipeline_version(settings: RdrSettings) -> PipelineVersion:
    """Versione che entra nell'impronta di riuso: cambia con prompt, modello e regole (R13)."""
    return PipelineVersion(reader=READER, extractor=EXTRACTOR, checks=CHECKS,
                           model=settings.model_id, prompt_version=settings.prompt_version)


def build_record(key: str, ref: DocumentRef, pipeline: PipelineVersion,
                 result: RdrResult) -> ExtractionRecord:
    """Costruisce il record di estrazione dal risultato; un file fallito dà errore."""
    if result.extraction is None:
        raise ValueError("a failed file has no record")
    return ExtractionRecord(record_key=key, document=ref, pipeline=pipeline,
                            extraction=result.extraction, evidence=result.evidence,
                            checks=result.checks, status=result.record_status,
                            complete=result.complete, reasons=result.reasons)


def load_prompt(name: str, version: str = PROMPT_VERSION) -> str:
    """Legge il prompt RDR con il nome e la versione indicati e ne restituisce il testo."""
    stem = version.removeprefix("rdr_")  # "rdr_decision.v1" -> "decision.v1"
    return (_PROMPTS_DIR / f"{stem}.{name}.md").read_text(encoding="utf-8")


# --- Lettura per posizione (R1, R2, R11) ------------------------------------------------------


@dataclass(frozen=True)
class SectionMark:
    """Segnaposto di una sezione RDR trovato nel testo, con indice e totale."""
    section: RdrSection
    index: int | None
    total: int | None


@dataclass(frozen=True)
class _Word:
    text: str
    x0: float
    top: float
    x1: float
    bottom: float


@dataclass(frozen=True)
class _Line:
    text: str
    x0: float
    top: float
    x1: float
    bottom: float
    words: tuple[_Word, ...]


@dataclass
class PageLayout:
    """Impaginazione di una pagina RDR: numero, altezza e righe di testo."""
    number: int
    height: float = 0.0
    lines: list[_Line] = field(default_factory=list)
    mark: SectionMark | None = None
    figures: list[RdrFigure] = field(default_factory=list)
    template_text: str = ""
    error: bool = False
    _excluded: frozenset[int] = frozenset()

    def body_text(self) -> str:
        """Restituisce il testo del corpo della pagina, escluse le parti da ignorare."""
        return _body_text(self.lines, self.height, self._excluded)

    def proof_text(self) -> str:
        """Restituisce tutto il testo della pagina su una riga, usato come prova."""
        return " ".join(line.text for line in self.lines)


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def read_layout(pdf: bytes, settings: RdrSettings) -> list[PageLayout]:
    """Una `PageLayout` per pagina. `UnreadableDocument` se il PDF non si apre; una pagina la cui
    lettura fallisce ha `error=True` (mai l'eccezione, che potrebbe contenere testo)."""
    try:
        plumber = pdfplumber.open(BytesIO(pdf))
    except Exception as exc:
        raise UnreadableDocument(type(exc).__name__) from None
    try:
        try:
            document = pdfium.PdfDocument(pdf)
        except Exception as exc:
            raise UnreadableDocument(type(exc).__name__) from None
        try:
            try:
                # pdfminer analizza le pagine qui: un dizionario rotto solleva prima del ciclo.
                pages = list(plumber.pages)
            except Exception as exc:
                raise UnreadableDocument(type(exc).__name__) from None
            layouts = []
            for n, pl_page in enumerate(pages, start=1):
                try:
                    layouts.append(_read_page(n, pl_page, document, settings))
                except Exception:
                    layouts.append(PageLayout(number=n, error=True))
                finally:
                    with contextlib.suppress(Exception):
                        pl_page.flush_cache()
            return layouts
        finally:
            with contextlib.suppress(Exception):
                document.close()
    finally:
        # Un errore in chiusura non deve coprire l'esito né portare testo del PDF.
        with contextlib.suppress(Exception):
            plumber.close()


def _read_page(number: int, pl_page: Any, document: Any, settings: RdrSettings) -> PageLayout:
    textpage = document[number - 1].get_textpage()
    try:
        lines = _page_lines(pl_page, textpage)
        template_text = textpage.get_text_range() or "" if number <= _TEMPLATE_PAGES else ""
    finally:
        textpage.close()
    height = float(pl_page.height)
    found = _find_mark(lines)
    mark, excluded = (None, frozenset()) if found is None else found
    figures: list[RdrFigure] = []
    if mark is not None and mark.section is RdrSection.decision:
        figures = _figures(number, pl_page, settings)
    return PageLayout(number=number, height=height, lines=lines, mark=mark, figures=figures,
                      template_text=template_text, _excluded=excluded)


def _split_columns(text: str, words: Sequence[_Word]) -> str:
    """PDFium può unire due scritte della stessa riga, in colonne diverse, se nel file non sono una
    dopo l'altra («AB1» e «ZZ1» → «AB1ZZ1»). Lo spazio torna dove le parole sono lontane più
    dell'altezza di una riga. Se le lettere non sono le stesse, il testo resta com'è."""
    if re.sub(r"\s", "", text) != re.sub(r"\s", "", "".join(w.text for w in words)):
        return text
    breaks, seen = set(), 0
    for word, after in pairwise(words):
        seen += len(re.sub(r"\s", "", word.text))
        if after.x0 - word.x1 > word.bottom - word.top:
            breaks.add(seen)
    out: list[str] = []
    seen = 0
    for char in text:
        if not char.isspace():
            if seen in breaks and out[-1] != " ":
                out.append(" ")
            seen += 1
        out.append(char)
    return "".join(out)


def _page_lines(pl_page: Any, textpage: Any) -> list[_Line]:
    """Righe dalle parole di pdfplumber raggruppate per `top` (2 pt); testo della riga da PDFium."""
    words = [_Word(w["text"], float(w["x0"]), float(w["top"]), float(w["x1"]),
                   float(w["bottom"]))
             for w in pl_page.extract_words(x_tolerance=1.5)]
    words.sort(key=lambda w: (w.top, w.x0))
    groups: list[list[_Word]] = []
    for w in words:
        if groups and abs(w.top - groups[-1][0].top) <= _LINE_TOL_PT:
            groups[-1].append(w)
        else:
            groups.append([w])
    height = float(pl_page.height)
    lines = []
    for g in groups:
        g.sort(key=lambda w: w.x0)
        x0, x1 = min(w.x0 for w in g), max(w.x1 for w in g)
        top, bottom = min(w.top for w in g), max(w.bottom for w in g)
        text = textpage.get_text_bounded(left=x0 - 1, bottom=height - bottom - 0.5,
                                         right=x1 + 1, top=height - top + 0.5)
        lines.append(_Line(_split_columns(_flat(text), g), x0, top, x1, bottom, tuple(g)))
    return lines


def _find_title(lines: list[_Line]) -> tuple[tuple[_Word, ...], RdrSection] | None:
    """Prima sequenza di parole il cui testo unito inizia con un titolo di sezione (R1)."""
    for line in lines:
        ws = line.words
        for i in range(len(ws)):
            joined = ""
            for j in range(i, len(ws)):
                joined = _flat(f"{joined} {ws[j].text}").lower()
                for title, section in _TITLES:
                    if joined.startswith(title):
                        return ws[i:j + 1], section
                if not any(t.startswith(joined) for t, _ in _TITLES):
                    break
    return None


def _find_mark(lines: list[_Line]) -> tuple[SectionMark, frozenset[int]] | None:
    """Sezione della pagina e contatore «i di n» sulla stessa banda del titolo. Restituisce anche
    le parole del titolo e del contatore, che non appartengono al corpo."""
    found = _find_title(lines)
    if found is None:
        return None
    title, section = found
    title_ids = {id(w) for w in title}
    last = title[-1]
    centre = (min(w.top for w in title) + max(w.bottom for w in title)) / 2
    band = sorted((w.x0, _flat(w.text), id(w)) for line in lines for w in line.words
                  if id(w) not in title_ids
                  and abs((w.top + w.bottom) / 2 - centre) <= _BAND_PT
                  and w.x0 >= last.x1 - 2 and _flat(w.text))
    numbers = [t for _, t, _ in band if t.isdigit()]
    index = int(numbers[0]) if numbers else None
    total = int(numbers[1]) if len(numbers) > 1 else None
    excluded = frozenset(title_ids | {i for _, _, i in band})
    return SectionMark(section, index, total), excluded


def _header_bottom(lines: list[_Line], page_height: float) -> float:
    bottom, limit = 0.0, page_height * _HEADER_MAX_FRAC
    for ln in lines:
        if ln.top > limit:
            continue
        if ln.text and (_NOISE_RE.search(ln.text) or _PAGE_NUMBER_RE.match(ln.text)):
            bottom = max(bottom, ln.bottom)
    return bottom


def _footer_top(lines: list[_Line], page_height: float) -> float:
    top, limit = page_height, page_height * _FOOTER_MIN_FRAC
    for ln in lines:
        if ln.bottom < limit:
            continue
        if ln.text and (_NOISE_RE.search(ln.text) or _PAGE_NUMBER_RE.match(ln.text)):
            top = min(top, ln.top)
    return top


def _body_text(lines: list[_Line], page_height: float, excluded: frozenset[int]) -> str:
    """Corpo della pagina in ordine di lettura, senza rumore. Righe di banner e numeri di pagina
    solo per corrispondenza esatta; le righe fatte solo di parole del titolo e del contatore
    (cifre senza «of» comprese) non entrano nel corpo."""
    top, bottom = _header_bottom(lines, page_height), _footer_top(lines, page_height)
    kept = []
    for ln in lines:
        if not ln.text or _PAGE_NUMBER_RE.match(ln.text) or _BANNER_LINE_RE.match(ln.text):
            continue
        if ln.words and all(id(w) in excluded for w in ln.words):
            continue
        if ln.bottom <= top or ln.top >= bottom:
            continue
        kept.append((round(ln.top, 1), ln.x0, ln.text))
    kept.sort()
    return "\n".join(t for _, _, t in kept)


def section_text(layouts: Sequence[PageLayout], page_numbers: Sequence[int]) -> str:
    """Corpo delle pagine indicate, in ordine di pagina, separato da una riga vuota (R2)."""
    return "\n\n".join(layouts[n - 1].body_text() for n in page_numbers)


# --- Figure (R11) -------------------------------------------------------------------------------

_Rect = tuple[float, float, float, float]


def _contains(a: _Rect, b: _Rect) -> bool:
    return a[0] <= b[0] and a[1] <= b[1] and a[2] >= b[2] and a[3] >= b[3]


def _mergeable(a: _Rect, b: _Rect, page_height: float, s: RdrSettings) -> bool:
    """Solo riquadri contenuti e strisce sottili contigue appartengono a una figura."""
    if _contains(a, b) or _contains(b, a):
        return True
    overlap = min(a[2], b[2]) - max(a[0], b[0])
    if overlap <= 0 or overlap < s.fig_h_overlap * min(a[2] - a[0], b[2] - b[0]):
        return False
    if min(a[3] - a[1], b[3] - b[1]) > s.fig_strip_max_frac * page_height:
        return False
    return max(a[1], b[1]) - min(a[3], b[3]) <= s.fig_v_gap


def _union(group: list[_Rect]) -> _Rect:
    return (min(r[0] for r in group), min(r[1] for r in group),
            max(r[2] for r in group), max(r[3] for r in group))


def _figures(number: int, pl_page: Any, s: RdrSettings) -> list[RdrFigure]:
    width, height = float(pl_page.width), float(pl_page.height)
    items = [(float(im["x0"]), float(im["top"]), float(im["x1"]), float(im["bottom"]))
             for im in pl_page.images]
    items = [r for r in items if r[2] - r[0] > 0 and r[3] - r[1] > 0]
    groups: list[list[_Rect]] = []
    for item in items:
        for group in groups:
            if any(_mergeable(item, other, height, s) for other in group):
                group.append(item)
                break
        else:
            groups.append([item])
    merged = True
    while merged:
        merged = False
        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                if any(_mergeable(a, b, height, s) for a in groups[i] for b in groups[j]):
                    groups[i].extend(groups.pop(j))
                    merged = True
                    break
            if merged:
                break
    band = height * _FIGURE_ROW_BAND_FRAC
    ordered = sorted(groups, key=lambda g: (int(_union(g)[1] / band), _union(g)[0]))
    area = width * height
    figures: list[RdrFigure] = []
    for group in ordered:
        x0, top, x1, bottom = _union(group)
        if (x1 - x0) * (bottom - top) / area < s.fig_min_page_frac:
            continue  # logo, firme, caselle
        figures.append(RdrFigure(
            page_number=number, index=len(figures) + 1,
            bbox=(round(x0 / width, 4), round(top / height, 4),
                  round(x1 / width, 4), round(bottom / height, 4)),
            parts=len(group), rendered=False))
    return figures


# --- Template (R4) ------------------------------------------------------------------------------


@dataclass(frozen=True)
class TemplateDetection:
    """Risultato del riconoscimento del modello (template) di un RDR, con i punteggi."""
    template: RdrTemplate
    score_a: int
    score_b: int


def detect_template(text: str) -> TemplateDetection:
    """Ancore A → old, ancore B → new, soglia 2; altrimenti `unknown` (mai ripiego su new)."""
    normalized = re.sub(r"\s*/\s*", "/", re.sub(r"\s+", " ", text.lower())).strip()
    score_a = sum(1 for a in _TEMPLATE_A_ANCHORS if a in normalized)
    score_b = sum(1 for a in _TEMPLATE_B_ANCHORS if a in normalized)
    if score_a >= _MIN_ANCHOR_MATCHES and score_a > score_b:
        template = RdrTemplate.old
    elif score_b >= _MIN_ANCHOR_MATCHES and score_b > score_a:
        template = RdrTemplate.new
    else:
        template = RdrTemplate.unknown
    return TemplateDetection(template, score_a, score_b)


# --- Ritaglio con le ancore (R3) ----------------------------------------------------------------


def _normalize_with_offsets(text: str) -> tuple[str, list[int]]:
    """Normalizza per il confronto tenendo l'indice originale di ogni carattere."""
    chars: list[str] = []
    offsets: list[int] = []
    index, length = 0, len(text)
    while index < length:
        char = text[index]
        if char in _DASH_CHARS:
            probe = index + 1
            while probe < length and text[probe] in " \t\r":
                probe += 1
            # «exam-\nple» è una parola sola: via il trattino e l'a capo.
            if probe < length and text[probe] == "\n" and chars and chars[-1].isalnum():
                after = probe + 1
                while after < length and text[after] in " \t\r":
                    after += 1
                if after < length and text[after].isalnum():
                    index = after
                    continue
            chars.append("-")
            offsets.append(index)
            index += 1
            continue
        if char.isspace():
            probe = index
            while probe < length and text[probe].isspace():
                probe += 1
            if chars:
                chars.append(" ")
                offsets.append(index)
            index = probe
            continue
        chars.append(_QUOTE_MAP.get(char, char))
        offsets.append(index)
        index += 1
    while chars and chars[-1] == " ":
        chars.pop()
        offsets.pop()
    return "".join(chars), offsets


def _find_anchor(haystack: str, anchor: str, from_index: int,
                 drop_from_front: bool) -> tuple[int, int]:
    """Cerca un'ancora accorciandola (fino a 4 parole) se la forma intera non si trova."""
    words = anchor.split()
    total = len(words)
    if not total:
        return -1, 0
    floor = max(1, min(total, _MIN_ANCHOR_WORDS))
    for size in range(total, floor - 1, -1):
        candidate = " ".join(words[total - size:] if drop_from_front else words[:size])
        if not candidate:
            continue
        position = haystack.find(candidate, from_index)
        if position != -1:
            return position, len(candidate)
    return -1, 0


def _bare(text: str) -> tuple[str, list[int]]:
    """Solo lettere e cifre, con l'indice di ognuna nel testo di partenza."""
    kept = [(char, i) for i, char in enumerate(text) if char.isalnum()]
    return "".join(char for char, _ in kept), [i for _, i in kept]


def _slice_bare(lowered: str, start_anchor: str, end_anchor: str) -> tuple[int, int] | None:
    """Le due ancore senza guardare spazi e punteggiatura: il modello copia le parole giuste ma non
    sempre la virgola o lo spazio. Intere, e ognuna in un posto solo."""
    section, places = _bare(lowered)
    first, last = _bare(start_anchor)[0], _bare(end_anchor)[0]
    if min(len(first), len(last)) < _MIN_BARE_CHARS:
        return None
    if section.count(first) != 1 or section.count(last) != 1:
        return None
    start, end = section.find(first), section.find(last) + len(last)
    return (places[start], places[end - 1] + 1) if end > start + len(first) else None


def slice_decision(section: str, start_anchor: str | None, end_anchor: str | None) -> str | None:
    """Ritaglio del testo ORIGINALE fra le due ancore, estremi inclusi; None se non si trovano."""
    if not section or not start_anchor or not end_anchor:
        return None
    normalized, offsets = _normalize_with_offsets(section)
    lowered = normalized.lower()
    start_norm, _ = _normalize_with_offsets(start_anchor)
    end_norm, _ = _normalize_with_offsets(end_anchor)
    start, _ = _find_anchor(lowered, start_norm.lower(), 0, drop_from_front=False)
    end, length = (-1, 0) if start == -1 else _find_anchor(
        lowered, end_norm.lower(), start, drop_from_front=True)
    if end == -1 or end + length <= start:
        found = _slice_bare(lowered, start_norm.lower(), end_norm.lower())
        if found is None:
            return None
        start, end, length = found[0], found[1], 0
    return section[offsets[start]:offsets[end + length - 1] + 1].strip()


# --- Campi del modello (R10) --------------------------------------------------------------------


@dataclass(frozen=True)
class ParsedRdrNo:
    """Numero RDR scomposto in numero, base e codice di decisione."""
    rdr_no: str | None
    rdr_base: str | None
    decision_code: str | None
    issue_no: str | None


def _clean_scalar(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return None if text.lower() in _NULL_TOKENS else text


def parse_rdr_no(raw: str | None) -> ParsedRdrNo:
    """«EJ990001R-01» → base «EJ990001», decisione «R», issue «01»."""
    text = _clean_scalar(raw)
    if not text:
        return ParsedRdrNo(None, None, None, None)
    issue = None
    if "-" in text:
        left, right = text.rsplit("-", 1)
        issue = re.sub(r"(?i)\bissue\b", "", right).strip() or None
    else:
        left = text
    left = left.strip()
    if left and left[-1].isalpha():
        return ParsedRdrNo(text, left[:-1] or None, left[-1].upper(), issue)
    return ParsedRdrNo(text, left or None, None, issue)


def _yes_no(value: Any) -> Literal["YES", "NO"] | None:
    cleaned = _clean_scalar(value)
    if cleaned is None:
        return None
    letters = re.sub(r"[^A-Z]", "", cleaned.upper())
    if letters == "YES":
        return "YES"
    return "NO" if letters == "NO" else None


# --- Controlli di tipo --------------------------------------------------------------------------


def check_counters(pages: Sequence[RdrSectionPage]) -> CheckResult:
    """R8: indici 1..k e totale k sulle pagine Decision contigue. Un contatore mancante è un
    avviso; contatori che si contraddicono, più blocchi o pagine non contigue vanno in revisione."""
    name = "decision_counters"
    ordered = sorted(pages, key=lambda p: p.page_number)
    k = len(ordered)
    numbers = [p.page_number for p in ordered]
    inconsistent = k > 0 and numbers != list(range(numbers[0], numbers[0] + k))
    for position, p in enumerate(ordered, start=1):
        if p.counter_index is not None and p.counter_index != position:
            inconsistent = True
        if p.counter_total is not None and p.counter_total != k:
            inconsistent = True
    if inconsistent:
        return CheckResult(name=name, level=CheckLevel.needs_review,
                           reason=ReasonCode.decision_blocks_inconsistent,
                           pages=[p.page_number for p in ordered])
    if any(p.counter_index is None or p.counter_total is None for p in ordered):
        return CheckResult(name=name, level=CheckLevel.warning, reason=None,
                           pages=[p.page_number for p in ordered])
    return CheckResult(name=name, level=CheckLevel.ok, reason=None)


def check_rdr(extraction: RdrExtraction) -> list[CheckResult]:
    """Controlli deterministici sull'estrazione. La prova dei campi nel livello testo si aggiunge
    in `RdrExtractor.extract`, che ha il testo delle pagine."""
    failed = [p.page_number for p in extraction.pages if p.outcome is PageOutcome.failed]
    checks = check_completeness(len(extraction.pages), extraction.pages)
    decision_sections = [s for s in extraction.sections if s.section is RdrSection.decision]
    if decision_sections:
        checks.append(CheckResult(name="decision_section", level=CheckLevel.ok, reason=None,
                                  pages=extraction.decision_pages))
        checks.append(check_counters(decision_sections))
    elif (not failed and extraction.detected_type is RdrDetectedType.RDR
          and extraction.template is not RdrTemplate.old):
        # Con template old decide la politica (fuori ambito); con pagine non lette, la completezza.
        checks.append(CheckResult(name="decision_section", level=CheckLevel.needs_review,
                                  reason=ReasonCode.no_decision_section))
    if extraction.model is not None and decision_sections:
        found = extraction.decision_text is not None
        checks.append(CheckResult(
            name="decision_anchors", level=CheckLevel.ok if found else CheckLevel.needs_review,
            reason=None if found else ReasonCode.anchors_not_found,
            pages=[] if found else extraction.decision_pages))
    if extraction.decision_text is not None:
        # Il testo è un ritaglio del livello testo: la prova di fedeltà non serve (R9).
        checks.append(CheckResult(name="evidence", level=CheckLevel.ok,
                                  reason=ReasonCode.evidence_not_required))
    return checks


# --- Estrattore ---------------------------------------------------------------------------------


def decision_request(settings: RdrSettings, decision_pages: Sequence[int], text: str, *,
                     retry: bool, render: Callable[[int], bytes],
                     table_text: Callable[[int], str] | None = None) -> ModelRequest:
    """La domanda sulle pagine Decision: immagini (o celle di tabella) e testo della sezione.
    `retry`: con la frase di aiuto per `rdr_no` vuoto."""
    def prompt(name: str) -> str:
        return load_prompt(name, settings.prompt_version)

    blocks: list[ModelText | ModelImage] = [ModelText(text=prompt("intro"))]
    for n in decision_pages[:settings.max_images]:
        if settings.send_images:
            blocks.append(ModelText(text=f"[Image of page {n}]"))
            blocks.append(ModelImage(format="png", data=render(n)))
        elif table_text is not None:
            blocks.append(ModelText(text=f"--- TABLE CELLS OF PAGE {n} ---\n{table_text(n)}"))
    blocks.append(ModelText(text=f"--- SECTION TEXT ---\n{text}"))
    if retry:
        blocks.append(ModelText(text=prompt("retry_rdr_no")))
    return ModelRequest(system=prompt("system"), purpose=PURPOSE,
                        messages=[ModelMessage(role="user", blocks=blocks)])


class RdrExtractor:
    """`client`: un `ingestion.llm.ModelClient` (serve solo `call_json`); `render(n)`: PNG della
    pagina n, iniettato come in `VisualReader`; `table_text(n)`: celle di tabella della pagina n,
    una riga per riga di tabella, obbligatorio con `send_images=False`; `read_page(n)`: lettura
    visiva di una pagina senza testo (una foto in fondo): senza, la RDR resta con pagine non
    lette; `better`: il modello più bravo, a cui si chiede solo se il testo della decisione non si
    ritrova."""

    def __init__(self, client: Any, settings: RdrSettings, *,
                 render: Callable[[int], bytes],
                 table_text: Callable[[int], str] | None = None,
                 read_page: Callable[[int], PageResult] | None = None,
                 better: Any = None) -> None:
        if not settings.send_images and table_text is None:
            raise ValueError("table_text is required without images")
        self._client = client
        self._settings = settings
        self._render = render
        self._table_text = table_text
        self._read_page = read_page
        self._better = better

    def extract(self, document: DocumentRef, pdf: bytes) -> RdrResult:
        """Non solleva per il contenuto del documento. I guasti del modello diventano un
        `RdrFailure`; `ModelSettingsError` e gli errori di programma si propagano."""
        if document.doc_type is not DocType.RDR:
            raise ValueError("doc_type")
        try:
            layouts = read_layout(pdf, self._settings)
        except UnreadableDocument:
            return _rejected(ReasonCode.unreadable_pdf)
        if not layouts:
            return _rejected(ReasonCode.no_pages)

        pages = [_page_result(layout) for layout in layouts]
        template = detect_template(
            "\n".join(layout.template_text for layout in layouts[:_TEMPLATE_PAGES]))
        sections = [RdrSectionPage(page_number=layout.number, section=layout.mark.section,
                                   counter_index=layout.mark.index,
                                   counter_total=layout.mark.total)
                    for layout in layouts if layout.mark is not None]
        decision_pages = [s.page_number for s in sections if s.section is RdrSection.decision]
        detected = (RdrDetectedType.RDR if sections or template.template in {
            RdrTemplate.old, RdrTemplate.new} else RdrDetectedType.OTHER)
        photos = self._read_photos(pages, sections)
        pages = [photos.get(page.page_number, page) for page in pages]
        base: dict[str, Any] = dict(
            template=template.template, detected_type=detected, sections=sections,
            decision_pages=decision_pages, figures=[f for p in layouts for f in p.figures],
            pages=pages, extractor=EXTRACTOR)

        # Senza pagine Decision, o con pagine non lette, il modello non serve: il record è
        # trattenuto comunque (R7, R14).
        if not decision_pages or any(p.outcome is PageOutcome.failed for p in pages):
            extraction = _extraction(base, text=None, rdr=ParsedRdrNo(None, None, None, None),
                                     submission=None, parts=None, model=None, prompt=None)
            return RdrResult(extraction=extraction, checks=check_rdr(extraction))

        text = section_text(layouts, decision_pages)
        try:
            output, usage = self._ask(decision_pages, text)
        except MODEL_FAILURES as exc:
            return _failure(failure_reason(exc))

        rdr = parse_rdr_no(output.rdr_no)
        submission = _clean_scalar(output.submission_no)
        parts = _yes_no(output.parts_to_be_marked_with_rdr_no)
        decision_text = slice_decision(text, output.decision_start_anchor,
                                       output.decision_end_anchor)
        if decision_text is None and self._better is not None:
            decision_text, more = self._ask_better(decision_pages, text)
            usage = _sum(usage, more)
        extraction = _extraction(base, text=decision_text, rdr=rdr, submission=submission,
                                 parts=parts, model=self._settings.model_id,
                                 prompt=self._settings.prompt_version)
        proofs = [(layouts[n - 1].number, layouts[n - 1].proof_text()) for n in decision_pages]
        evidence, proof_checks = _prove_fields(rdr, submission, parts, proofs)
        unproven = [n for n, page in photos.items()
                    if page.outcome is not PageOutcome.cross_checked]
        photo_checks = [CheckResult(
            name="scan_reading", level=CheckLevel.needs_review,
            reason=ReasonCode.fidelity_check_failed, pages=unproven)] if unproven else []
        return RdrResult(extraction=extraction,
                         checks=check_rdr(extraction) + proof_checks + photo_checks,
                         evidence=evidence, usage=usage)

    def _read_photos(self, pages: list[PageResult], sections: list[RdrSectionPage]
                     ) -> dict[int, PageResult]:
        """Le pagine senza testo lette dall'immagine, se la sezione Decision è tutta nel testo
        nativo. Altrimenti (contatori che non tornano, titolo Decision in una foto, una pagina non
        letta) niente: decide chi chiama, leggendo tutta la RDR come scansione."""
        missing = [p.page_number for p in pages if p.outcome is PageOutcome.failed]
        decision = [s for s in sections if s.section is RdrSection.decision]
        if (self._read_page is None or not missing or not decision
                or check_counters(decision).level is not CheckLevel.ok):
            return {}
        read = {n: self._read_page(n) for n in missing}
        for page in read.values():
            if page.text is None or any(
                    title in _flat(line.text).lower() for line in page.text.lines
                    for title, section in _TITLES if section is RdrSection.decision):
                return {}
        return read

    # --- chiamata al modello ---

    def _ask(self, decision_pages: list[int], text: str) -> tuple[RdrModelOutput, ModelUsage]:
        first = self._call(decision_pages, text, retry=False)
        if _clean_scalar(first.value.rdr_no) is not None:
            return first.value, first.usage
        # Un solo tentativo in più per rdr_no vuoto, con la frase di aiuto del vecchio prompt.
        second = self._call(decision_pages, text, retry=True)
        return second.value, _sum(first.usage, second.usage)

    def _ask_better(self, decision_pages: list[int], text: str) -> tuple[str | None, ModelUsage]:
        """Dove comincia e dove finisce la decisione, dal modello più bravo; gli altri campi restano
        quelli già letti. Se non risponde, il testo resta non trovato."""
        try:
            asked = self._call(decision_pages, text, retry=False, client=self._better)
        except MODEL_FAILURES:
            return None, ModelUsage(input_tokens=0, output_tokens=0, calls=0)
        return slice_decision(text, asked.value.decision_start_anchor,
                              asked.value.decision_end_anchor), asked.usage

    def _call(self, decision_pages: list[int], text: str, *, retry: bool,
              client: Any = None) -> Any:
        request = decision_request(self._settings, decision_pages, text, retry=retry,
                                   render=self._render, table_text=self._table_text)
        with call_context(pages=list(decision_pages)):
            return (client or self._client).call_json(request, RdrModelOutput)


def _sum(first: ModelUsage, second: ModelUsage) -> ModelUsage:
    return ModelUsage(input_tokens=first.input_tokens + second.input_tokens,
                      output_tokens=first.output_tokens + second.output_tokens,
                      calls=first.calls + second.calls)


def _rejected(reason: ReasonCode) -> RdrResult:
    return RdrResult(extraction=None, failure=RdrFailure(status=FileStatus.rejected, reason=reason))


def _failure(reason: ReasonCode) -> RdrResult:
    status = REASONS[reason].status or FileStatus.blocked
    return RdrResult(extraction=None, failure=RdrFailure(status=status, reason=reason))


def _page_result(layout: PageLayout) -> PageResult:
    if layout.error:
        return PageResult(page_number=layout.number, outcome=PageOutcome.failed,
                          reasons=[ReasonCode.native_failed,
                                   ReasonCode.visual_reading_unavailable], text=None)
    chars = sum(len(line.text) for line in layout.lines)
    if chars < _MIN_TEXT_CHARS and layout.mark is None:
        # Scansione o pagina senza testo: serve la lettura visiva (I05), non ancora disponibile.
        return PageResult(page_number=layout.number, outcome=PageOutcome.failed,
                          reasons=[ReasonCode.visual_reading_unavailable], text=None)
    lines = [TextLine(text=ln.text, bbox=BBox(x0=ln.x0, top=ln.top, x1=ln.x1, bottom=ln.bottom))
             for ln in layout.lines if ln.text]
    text = PageText(page_number=layout.number, source=PageSource.native, reader=READER,
                    lines=lines)
    return PageResult(page_number=layout.number, outcome=PageOutcome.native, text=text)


def _extraction(base: dict[str, Any], *, text: str | None, rdr: ParsedRdrNo,
                submission: str | None, parts: Literal["YES", "NO"] | None,
                model: str | None, prompt: str | None) -> RdrExtraction:
    return RdrExtraction(
        decision_text=text,
        decision_text_source=(DecisionTextSource.anchors if text is not None
                              else DecisionTextSource.none),
        rdr_no=rdr.rdr_no, rdr_base=rdr.rdr_base, decision_code=rdr.decision_code,
        issue_no=rdr.issue_no, submission_no=submission, parts_to_be_marked=parts,
        model=model, prompt_version=prompt, **base)


# --- Prova dei campi (R9) -----------------------------------------------------------------------


def _norm(text: str) -> str:
    return _flat(text).casefold()


def _prove_fields(rdr: ParsedRdrNo, submission: str | None, parts: str | None,
                  proofs: list[tuple[int, str]]) -> tuple[list[Evidence], list[CheckResult]]:
    """`rdr_no` e `submission_no` devono comparire nel livello testo delle pagine inviate (stessa
    fonte del modello: `same_source`). La casella «Parts to be marked» non è verificabile."""
    evidence: list[Evidence] = []
    checks: list[CheckResult] = []
    fallback_page = proofs[0][0]
    for path, value, missing_base in (("rdr_no", rdr.rdr_no, rdr.rdr_base is None),
                                      ("submission_no", submission, False)):
        if value is None:
            checks.append(CheckResult(name=path, level=CheckLevel.needs_review,
                                      reason=ReasonCode.fidelity_check_failed))
            continue
        page = next((n for n, text in proofs if _norm(value) in _norm(text)), None)
        verified = page is not None
        evidence.append(_evidence(EvidenceSubject.token, path, value,
                                  EvidenceStatus.verified if verified
                                  else EvidenceStatus.unverified,
                                  page if page is not None else fallback_page))
        ok = verified and not missing_base
        checks.append(CheckResult(
            name=path, level=CheckLevel.ok if ok else CheckLevel.needs_review,
            reason=None if ok else ReasonCode.fidelity_check_failed,
            pages=[] if verified else [fallback_page]))
    if parts is not None:
        evidence.append(_evidence(EvidenceSubject.field, "parts_to_be_marked", parts,
                                  EvidenceStatus.unverified, fallback_page))
    return evidence, checks


def _evidence(subject: EvidenceSubject, path: str, value: str, status: EvidenceStatus,
              page: int) -> Evidence:
    source = EvidenceSource.text_layer_pdfium
    return Evidence(subject=subject, value_original=value, value_normalized=_norm(value),
                    status=status, evidence_source=source,
                    independence=INDEPENDENCE_FOR_TEXT_LAYER[source],
                    location=Location(page_number=page, bbox=None, cell=None, field_path=path))
