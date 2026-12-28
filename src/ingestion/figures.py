"""Disegni e foto di un documento, in un file accanto al suo Markdown (`<nome>.disegni.md`).

Parte solo con il comando `figures`: nessun giro lo fa da solo, e né l'indice né la validazione
leggono questo file. Una quota letta male in un disegno non può quindi confermare o bocciare un
ciclo. Ogni quota ha uno stato:

- «confermato»: le sue cifre sono anche nel testo del PDF, oppure due modelli diversi hanno letto
  la stessa cosa;
- «da verificare»: tutto il resto. Una foto è sempre e solo una descrizione.
"""

import logging
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ingestion.documents import ModelBackend
from ingestion.llm import (
    ModelImage,
    ModelMessage,
    ModelPermanentError,
    ModelRequest,
    ModelSchemaError,
    ModelTemporaryError,
    call_context,
)
from ingestion.models import DocType
from ingestion.pages import map_pages, one_at_a_time
from ingestion.readers.pdf import PdfReader
from ingestion.verify.numbers import holds_decimal, plain_numbers

log = logging.getLogger(__name__)

PROMPT_VERSION = "figures.v1"
PURPOSE = "figures"
SUFFIX = ".disegni.md"
CONFIRMED, TO_CHECK = "confermato", "da verificare"
FIGURE_KINDS = frozenset({DocType.RN, DocType.RI, DocType.RDR})
MIN_IMAGE_COVER = 0.1  # un'immagine più piccola è un logo
_PROMPT = Path(__file__).resolve().parents[2] / "prompts" / "figures" / f"{PROMPT_VERSION}.md"
_FIGURE_MARK = "[FIGURE]"
_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")
_UNREAD = "[?]"


class _Answer(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")


class Dimension(_Answer):
    """Una quota scritta in un disegno."""

    label: str | None = None
    quantity: str
    value: str
    tolerance: str | None = None

    def key(self) -> tuple[str, tuple[str, ...], str]:
        """Grandezza, cifre e limite: due letture uguali hanno la stessa chiave."""
        written = plain_numbers(f"{self.value} {self.tolerance or ''}")
        limit = re.search(r"\b(min|max)", written, re.I)
        return (self.quantity.strip().casefold(), _numbers(written),
                limit[1].casefold() if limit else "")


class Figure(_Answer):
    """Un disegno o una foto della pagina."""

    number: str | None = None
    kind: Literal["drawing", "photo"]
    description: str | None = None
    dimensions: list[Dimension] = Field(default_factory=list)


class FigurePage(_Answer):
    """La risposta del modello per una pagina."""

    figures: list[Figure] = Field(default_factory=list)


@dataclass(frozen=True)
class PageFigures:
    """Le figure di una pagina, con lo stato di ogni quota; `failed` se il modello non ha letto."""

    page: int
    figures: tuple[tuple[Figure, tuple[str, ...]], ...] = field(default=(), repr=False)
    failed: str | None = None

    def states(self) -> list[str]:
        """Lo stato di tutte le quote della pagina."""
        return [state for _figure, states in self.figures for state in states]


def _numbers(text: str) -> tuple[str, ...]:
    return tuple(sorted(number.replace(",", ".") for number in _NUMBER_RE.findall(text)))


def pages_with_figures(read: Mapping[str, str] | None, profiles: Sequence[Any]) -> list[int]:
    """Le pagine da guardare. In RN e RI (`read`: le pagine già trascritte) il modello ha segnato
    ogni figura con `[FIGURE]`; negli altri casi, quelle con un'immagine più grande di un logo."""
    if read:
        return [p.page_number for p in profiles if _FIGURE_MARK in read.get(str(p.page_number), "")]
    return [p.page_number for p in profiles if p.image_cover >= MIN_IMAGE_COVER]


def _ask(client: Any, page: int, views: Sequence[ModelImage]) -> FigurePage:
    request = ModelRequest(system=_PROMPT.read_text(encoding="utf-8"), purpose=PURPOSE, messages=[
        ModelMessage(role="user", blocks=list(views))])
    with call_context(page=page):
        return client.call_json(request, FigurePage).value


def _in_text(dimension: Dimension, text: str) -> bool:
    """Tutte le cifre sono nel testo del PDF. Un numero intero da solo è troppo comune."""
    numbers = dimension.key()[1]
    return any("." in n for n in numbers) and all(holds_decimal(n, text) for n in numbers)


def _states(figure: Figure, text: str, second: set[tuple]) -> tuple[str, ...]:
    return tuple(
        CONFIRMED if _UNREAD not in f"{d.value}{d.tolerance or ''}" and d.key()[1]
        and (_in_text(d, text) or d.key() in second) else TO_CHECK
        for d in figure.dimensions)


def read_page(page: int, views: Sequence[ModelImage], text: str,
              backend: ModelBackend) -> PageFigures:
    """Legge le figure di una pagina. La seconda lettura si chiede solo se serve."""
    try:
        found = _ask(backend.client, page, views)
    except (ModelTemporaryError, ModelPermanentError) as exc:
        return PageFigures(page, failed=exc.kind)
    except ModelSchemaError:
        return PageFigures(page, failed="schema")
    text = plain_numbers(text).replace(",", ".")
    second: set[tuple] = set()
    if backend.cross_client is not None and _other_model(backend) and any(
            TO_CHECK in _states(figure, text, second) for figure in found.figures):
        try:
            other = _ask(backend.cross_client, page, views)
            second = {d.key() for figure in other.figures for d in figure.dimensions}
        except (ModelTemporaryError, ModelPermanentError, ModelSchemaError) as exc:
            log.warning("second reading of the figures failed error_type=%s", type(exc).__name__)
    return PageFigures(page, tuple((f, _states(f, text, second)) for f in found.figures))


def _other_model(backend: ModelBackend) -> bool:
    """Lo stesso modello sbaglia due volte nello stesso modo: non è una conferma."""
    cross = backend.cross_settings
    return cross is not None and cross.model_id != backend.settings.model_id


def read_document(data: bytes, read: Mapping[str, str] | None,
                  backend: ModelBackend) -> list[PageFigures]:
    """Le figure di un PDF, pagina per pagina."""
    with PdfReader().open(data) as session:
        profiles = session.analyze_pages()
        wanted = pages_with_figures(read, profiles)
        has_text = {p.page_number: p.has_text for p in profiles}

        def prepare(page: int) -> tuple[list[ModelImage], str]:
            layer = session.read_native(page) if has_text.get(page) else None
            text = "\n".join([*(line.text for line in layer.lines),
                              *(cell.text for cell in layer.cells)]) if layer else ""
            return session.render_views(page), text

        guarded: Callable[[int], tuple[list[ModelImage], str]] = one_at_a_time(prepare)
        return map_pages(lambda page: read_page(page, *guarded(page), backend), wanted,
                         backend.pages_at_once)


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
        for figure, states in page.figures:
            number = f" {_cell(figure.number)}" if figure.number else ""
            photo = figure.kind == "photo"
            out += ["", f"> [{'FOTO' if photo else 'DISEGNO'}]{number}"
                    + (f" {_cell(figure.description)}" if photo and figure.description else "")]
            if figure.dimensions:
                out += [">", "> | Sigla | Grandezza | Valore | Tolleranza | Stato |",
                        "> |---|---|---|---|---|"]
            out += [f"> | {_cell(d.label)} | {_cell(d.quantity)} | {_cell(d.value)} "
                    f"| {_cell(d.tolerance)} | {state} |"
                    for d, state in zip(figure.dimensions, states, strict=True)]
    return "\n".join(out) + "\n"
