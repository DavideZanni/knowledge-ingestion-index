"""Disegni, foto e tabelle incollate come immagine: che cosa c'è scritto dentro.

Si leggono da soli, insieme al documento (RN, RI, RDR) e finiscono nel suo JSON, nel
Markdown e nell'indice. Il comando `figures` li legge invece a mano, in un file accanto
(`<nome>.disegni.md`). Ogni quota ha uno stato:

- «confermato»: le sue cifre sono anche nel testo del PDF, oppure due modelli diversi hanno letto
  la stessa cosa;
- «da verificare»: tutto il resto; nell'indice c'è senza il numero. Una foto è sempre e solo una
  descrizione.
"""

import logging
import re
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ingestion.llm import (
    MODEL_FAILURES,
    ModelImage,
    ModelMessage,
    ModelRequest,
    call_context,
    failure_kind,
)
from ingestion.models import (
    DocType,
    FigureDimension,
    PageFigure,
    PageProfile,
    PageReadError,
    PageResult,
    PageText,
    center_inside,
)
from ingestion.pages import map_pages, one_at_a_time
from ingestion.readers.cross_check import extract_tokens, normalize_token
from ingestion.readers.page_layout import PageLayout
from ingestion.readers.pdf import PdfReader
from ingestion.verify.numbers import holds_decimal, plain_numbers

if TYPE_CHECKING:
    from ingestion.documents import ModelBackend

log = logging.getLogger(__name__)

PROMPT_VERSION = "figures.v3"
PURPOSE = "figures"
SUFFIX = ".disegni.md"
CONFIRMED, TO_CHECK = "confermato", "da verificare"
FIGURE_KINDS = frozenset({DocType.RN, DocType.RI, DocType.RDR})
MIN_IMAGE_COVER = 0.1  # un'immagine più piccola è un logo
_PROMPT = Path(__file__).resolve().parents[2] / "prompts" / "figures" / f"{PROMPT_VERSION}.md"
FIGURE_MARK = "[FIGURE]"
_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")
_WORD_RE = re.compile(r"[^\W\d_]{2,}")
_UNREAD = "[?]"
# «4x Ø5,5», «2 HOLES Ø5,5»: quante volte c'è non è la quota, e un modello su due non lo scrive.
_TIMES_RE = re.compile(
    r"(?<![\d.,])\d{1,2}\s?(?:[x×]\s?(?=[ØR])|(?:holes?|fori|places|plcs|posti)\b)", re.I)
# Due modelli possono chiamare in modo diverso la stessa quota lineare, o lo stesso raggio.
_KIN = {**dict.fromkeys(("larghezza", "altezza", "distanza", "profondità", "spessore"),
                        "lunghezza"), "spigoli": "raggio"}


class _Answer(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")


class Dimension(_Answer):
    """Una quota scritta in un disegno; `image` è l'immagine in cui si legge meglio (da 1)."""

    label: str | None = None
    quantity: str
    value: str
    tolerance: str | None = None
    image: int | None = None

    def key(self) -> tuple[str, tuple[str, ...], str]:
        """Grandezza, cifre e limite: due letture uguali hanno la stessa chiave."""
        written = _TIMES_RE.sub("", plain_numbers(f"{self.value} {self.tolerance or ''}"))
        limit = re.search(r"\b(min|max)", written, re.I)
        quantity = self.quantity.strip().casefold()
        return (_KIN.get(quantity, quantity), _numbers(written),
                limit[1].casefold() if limit else "")


class Figure(_Answer):
    """Un disegno, una foto o un testo incollato come immagine; `image`: per un testo, l'immagine
    più piccola in cui si vede tutto (da 1)."""

    number: str | None = None
    kind: Literal["drawing", "photo", "text"]
    description: str | None = None
    text: str | None = None
    image: int | None = None
    dimensions: list[Dimension] = Field(default_factory=list)


class FigurePage(_Answer):
    """La risposta del modello per una pagina."""

    figures: list[Figure] = Field(default_factory=list)


@dataclass(frozen=True)
class PageFigures:
    """Le figure di una pagina; `failed` se il modello non ha letto."""

    page: int
    figures: tuple[PageFigure, ...] = field(default=(), repr=False)
    failed: str | None = None

    def states(self) -> list[str]:
        """Lo stato di tutte le quote della pagina."""
        return [CONFIRMED if dimension.confirmed else TO_CHECK
                for figure in self.figures for dimension in figure.dimensions]


@dataclass(frozen=True)
class _Known:
    """Che cosa si sa già della pagina: il testo del PDF e i numeri scritti dentro il disegno."""

    text: str = field(default="", repr=False)
    drawn: frozenset[str] = field(default=frozenset(), repr=False)

    def holds(self, dimension: Dimension) -> bool:
        """Tutte le cifre sono nel testo. Un numero intero da solo è troppo comune: vale solo se è
        scritto dentro il disegno."""
        numbers = dimension.key()[1]
        return bool(numbers) and all(
            number in self.drawn or ("." in number and holds_decimal(number, self.text))
            for number in numbers)


def _numbers(text: str) -> tuple[str, ...]:
    return tuple(sorted(number.replace(",", ".") for number in _NUMBER_RE.findall(text)))


def pages_with_figures(read: Mapping[str, str] | None, profiles: Sequence[PageProfile]
                       ) -> list[int]:
    """Le pagine da guardare. In RN e RI (`read`: le pagine già trascritte) il modello ha segnato
    ogni figura con `[FIGURE]`; negli altri casi, quelle con un'immagine più grande di un logo."""
    if read:
        return [p.page_number for p in profiles if FIGURE_MARK in read.get(str(p.page_number), "")]
    return [p.page_number for p in profiles if p.image_cover >= MIN_IMAGE_COVER]


def _ask(client: Any, page: int, views: Sequence[ModelImage]) -> FigurePage:
    request = ModelRequest(system=_PROMPT.read_text(encoding="utf-8"), purpose=PURPOSE, messages=[
        ModelMessage(role="user", blocks=list(views))])
    with call_context(page=page):
        return client.call_json(request, FigurePage).value


def _data(text: str) -> set[str]:
    text = plain_numbers(text)
    return {normalize_token(token) for token in extract_tokens(text)} | set(_numbers(text))


def _same_text(text: str, other: str) -> bool:
    """Tutti i dati e quasi tutte le parole del primo sono nel secondo."""
    words = {word.casefold() for word in _WORD_RE.findall(text)}
    others = {word.casefold() for word in _WORD_RE.findall(other)}
    return (_UNREAD not in text and _data(text) <= _data(other)
            and len(words & others) >= 0.9 * len(words))


def _checked(found: FigurePage, known: _Known, other: FigurePage | None = None,
             look: FigurePage | None = None) -> tuple[PageFigure, ...]:
    """Le figure con lo stato di ogni dato. `other`: la lettura di un modello diverso; una quota
    che ha visto solo lei si aggiunge, da verificare. `look`: il primo modello che guarda di nuovo;
    se dà ragione all'altro, la quota è confermata e prende il posto di quella letta male."""
    seen = [d for figure in other.figures for d in figure.dimensions] if other else []
    keys = {d.key() for d in seen}
    texts = "\n".join([known.text, *(f.text or "" for f in (other.figures if other else []))])

    def sure(dimension: Dimension) -> bool:
        return (_UNREAD not in f"{dimension.value}{dimension.tolerance or ''}"
                and bool(dimension.key()[1])
                and (known.holds(dimension) or dimension.key() in keys))

    def noted(dimension: Dimension, confirmed: bool) -> FigureDimension:
        return FigureDimension(label=dimension.label, quantity=dimension.quantity,
                               value=dimension.value, tolerance=dimension.tolerance,
                               confirmed=confirmed)

    mine = {d.key() for figure in found.figures for d in figure.dimensions}
    figures = []
    for figure in found.figures:
        once = {(d.label, d.key(), d.value): d for d in figure.dimensions}
        figures.append(PageFigure(
            kind=figure.kind, number=figure.number, description=figure.description,
            text=figure.text, text_confirmed=bool(figure.text) and _same_text(
                figure.text or "", texts),
            dimensions=[noted(d, sure(d)) for d in once.values()]))
    again = {d.key() for figure in look.figures for d in figure.dimensions} if look else set()
    extra = {d.key(): noted(d, known.holds(d) or (d.key() in again and sure(d)))
             for d in seen if d.key() not in mine}
    for key, dimension in extra.items():
        if dimension.confirmed and key in again:
            _take_out(figures, dimension, again)
    if extra and figures:
        at = next((n for n, figure in enumerate(figures) if figure.kind == "drawing"), 0)
        figures[at] = figures[at].model_copy(update={
            "dimensions": [*figures[at].dimensions, *extra.values()]})
    return tuple(figures)


def _same_names(found: FigurePage, other: FigurePage) -> FigurePage:
    """Le stesse cifre lette dai due modelli con un nome diverso («lunghezza 7,25» e «diametro
    7,25») sono una quota sola: vale il nome dell'altro modello, il più bravo. Solo se è chiaro
    quale: un numero con i decimali, e una volta sola in ciascuna lettura."""
    def by_numbers(page: FigurePage) -> dict[tuple[Any, ...], list[Dimension]]:
        groups: dict[tuple[Any, ...], list[Dimension]] = {}
        for figure in page.figures:
            for dimension in figure.dimensions:
                _quantity, numbers, limit = dimension.key()
                if any("." in number for number in numbers):
                    groups.setdefault((numbers, limit), []).append(dimension)
        return groups

    mine, theirs = by_numbers(found), by_numbers(other)
    names = {id(dims[0]): theirs[key][0].quantity for key, dims in mine.items()
             if len(dims) == 1 and len(theirs.get(key, ())) == 1}
    return FigurePage(figures=[figure.model_copy(update={"dimensions": [
        d.model_copy(update={"quantity": names[id(d)]}) if id(d) in names else d
        for d in figure.dimensions]}) for figure in found.figures])


def _take_out(figures: list[PageFigure], right: FigureDimension, again: set[Any]) -> None:
    """Via la quota letta male: stessa sigla e stessa grandezza di quella giusta, e nessuno dei due
    modelli l'ha rivista. Solo se è una: tra due non si sa quale."""
    def wrong(dimension: FigureDimension) -> bool:
        key = Dimension.model_validate(dimension.model_dump()).key()
        return (not dimension.confirmed and dimension.label == right.label
                and dimension.quantity.casefold() == right.quantity.casefold()
                and key not in again)

    at = [n for n, figure in enumerate(figures) for d in figure.dimensions if wrong(d)]
    if len(at) == 1:
        figures[at[0]] = figures[at[0]].model_copy(update={
            "dimensions": [d for d in figures[at[0]].dimensions if not wrong(d)]})


def _doubtful(figures: Sequence[PageFigure]) -> bool:
    return any((figure.text and not figure.text_confirmed)
               or any(not d.confirmed for d in figure.dimensions) for figure in figures)


def _worth(found: FigurePage, figures: Sequence[PageFigure], views: Sequence[ModelImage]
           ) -> list[ModelImage]:
    """Le immagini per la seconda lettura: solo quelle con le quote in dubbio, se si sa quali."""
    wanted: set[int] = set()
    for figure, checked in zip(found.figures, figures, strict=True):
        if checked.text and not checked.text_confirmed:
            if not 2 <= (figure.image or 0) <= len(views):
                return list(views)     # si vede tutto solo nella pagina intera: servono i dettagli
            wanted.add(figure.image or 0)
        doubts = {(d.label, d.value) for d in checked.dimensions if not d.confirmed}
        for dimension in figure.dimensions:
            if (dimension.label, dimension.value) in doubts:
                if not 1 <= (dimension.image or 0) <= len(views):
                    return list(views)
                wanted.add(dimension.image or 0)
    return [views[number - 1] for number in sorted(wanted)] or list(views)


def read_page(page: int, views: Sequence[ModelImage], text: str, backend: "ModelBackend",
              drawn: Sequence[str] = ()) -> PageFigures:
    """Legge le figure di una pagina. La seconda lettura si chiede solo se serve; se restano dubbi
    il primo modello guarda di nuovo gli stessi riquadri. `drawn`: le scritte del PDF che stanno
    dentro il disegno."""
    other = backend.different[1] if backend.different else None
    try:
        found = _ask(backend.client, page, views)
    except MODEL_FAILURES as exc:
        if other is None:
            return PageFigures(page, failed=failure_kind(exc))
        try:  # il primo non ci riesce: ci prova l'altro
            found, other = _ask(other, page, views), None
        except MODEL_FAILURES as second:
            return PageFigures(page, failed=failure_kind(second))
    known = _Known(plain_numbers(text).replace(",", "."),
                   frozenset(n for label in drawn for n in _numbers(plain_numbers(label))))
    figures = _checked(found, known)
    if other is not None and _doubtful(figures):
        try:
            parts = _worth(found, figures, views)
            again = _ask(other, page, parts)
            found = _same_names(found, again)
            figures = _checked(found, known, again)
            if _doubtful(figures):
                figures = _checked(found, known, again, _ask(backend.client, page, parts))
        except MODEL_FAILURES as exc:
            log.warning("second reading of the figures failed error_type=%s", type(exc).__name__)
    return PageFigures(page, figures)


def look_at(page: int, pdf: Callable[..., Any], layer: PageText | None,
            layout: PageLayout | None, backend: "ModelBackend", written: str = "") -> PageFigures:
    """Le figure di una pagina del documento che si sta leggendo. `pdf` usa il PDF aperto, una
    pagina alla volta. Se si sa dov'è il disegno si manda solo quella zona. `written`: la pagina
    già trascritta; una tabella incollata come immagine che è già lì non si ripete."""
    zone = layout.figure if layout is not None else None
    lines = [] if layer is None else layer.lines
    text = "\n".join([*(line.text for line in lines),
                      *(cell.text for cell in (layer.cells if layer else []))])
    drawn = [line.text for line in lines if zone is not None and center_inside(line.bbox, zone)]
    try:
        views = pdf("render_views", page, zone)
    except Exception as exc:  # noqa: BLE001 - il testo è già letto: resta, la figura no
        log.warning("figures not drawn error_type=%s", type(exc).__name__)
        return PageFigures(page, failed="render")
    found = read_page(page, views, text, backend, drawn)
    return replace(found, figures=tuple(
        figure for figure in found.figures
        if not (figure.kind == "text" and _same_text(figure.text or "", written))))


def add_figures(pages: Sequence[PageResult], written: Mapping[int, str] | None,
                pdf: Callable[..., Any], backend: "ModelBackend") -> list[PageResult]:
    """Le pagine di un documento con quello che dicono le loro figure. In RN e RI (`written`: le
    pagine trascritte) si guarda dove la trascrizione segna `[FIGURE]` o dove il PDF ha un disegno;
    in un RDR dove il PDF ha un disegno e in ogni pagina scansionata."""
    def look(page: PageResult) -> PageResult:
        number, layer, layout = page.page_number, None, None
        if page.text is None:
            return page  # la pagina intera non è stata letta: lo dice già il suo esito
        text = (written or {}).get(number, "")
        with suppress(PageReadError):
            layout = pdf("layout", number)
            layer = pdf("read_native", number)
        scan = layer is None or not (layer.lines or layer.cells)
        drawn = layout is not None and layout.figure is not None and not scan
        if not (drawn or FIGURE_MARK in text or (written is None and scan)):
            return page
        found = look_at(number, pdf, layer, layout, backend, text)
        return page.model_copy(update={"figures": list(found.figures),
                                       "figures_unread": found.failed is not None})

    return map_pages(look, pages, backend.pages_at_once)


def read_document(data: bytes, read: Mapping[str, str] | None,
                  backend: "ModelBackend") -> list[PageFigures]:
    """Le figure di un PDF, pagina per pagina."""
    with PdfReader().open(data) as session:
        profiles = session.analyze_pages()
        wanted = pages_with_figures(read, profiles)
        has_text = {p.page_number: p.has_text for p in profiles}
        pdf = one_at_a_time(lambda what, *args: getattr(session, what)(*args))

        def look(page: int) -> PageFigures:
            layer = pdf("read_native", page) if has_text.get(page) else None
            return look_at(page, pdf, layer, None, backend)

        return map_pages(look, wanted, backend.pages_at_once)


def _cell(text: str | None) -> str:
    return " ".join((text or "").replace("|", "/").split())


def render(name: str, mark: str, pages: Sequence[PageFigures]) -> str:
    """Il file per le persone. Le righe cominciano con `>`: non aprono mai un task."""
    out = [mark, f"# Disegni e foto: {name}", "",
           "Letti da un programma: prima di usare una quota guardarla sul PDF.",
           f"«{CONFIRMED}» = le stesse cifre sono nel testo del PDF o in una seconda lettura."]
    for page in pages:
        out += ["", f"<!-- page {page.page} -->", f"## Pagina {page.page}"]
        if page.failed:
            out += ["", "> Pagina non letta."]
        elif not page.figures:
            out += ["", "> Nessun disegno e nessuna foto."]
        for figure in page.figures:
            number = f" {_cell(figure.number)}" if figure.number else ""
            name = {"photo": "FOTO", "drawing": "DISEGNO", "text": "TESTO"}[figure.kind]
            out += ["", f"> [{name}]{number}"
                    + (f" {_cell(figure.description)}" if figure.description else "")]
            if figure.text:
                state = CONFIRMED if figure.text_confirmed else TO_CHECK
                out += [f"> ({state})", ">", *(f"> {row.strip()}"
                                               for row in figure.text.splitlines() if row.strip())]
            if figure.dimensions:
                out += [">", "> | Sigla | Grandezza | Valore | Tolleranza | Stato |",
                        "> |---|---|---|---|---|"]
            out += [f"> | {_cell(d.label)} | {_cell(d.quantity)} | {_cell(d.value)} "
                    f"| {_cell(d.tolerance)} | {CONFIRMED if d.confirmed else TO_CHECK} |"
                    for d in figure.dimensions]
    return "\n".join(out) + "\n"
