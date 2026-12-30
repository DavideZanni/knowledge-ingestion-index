"""Document content rendering, independent of structured extraction records."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import PurePosixPath
from statistics import median
from typing import Literal
from urllib.parse import quote

from ingestion.document_card import on_pages
from ingestion.figure_text import figure_lines
from ingestion.knowledge.text import TaskRules, leaves_open
from ingestion.models import BBox, PageOutcome, PageResult, PageText

_HEADING_RE = re.compile(r"(?m)^(#{1,6})\s+")
# A line of the model's Markdown that already has its own shape: heading, table, list, quote.
_SHAPED_LINE = re.compile(r"\s*(?:[#|>`]|[-*+]\s|\d+[.)]\s|$)")
_TASKS = TaskRules()
# Space between two lines of a paragraph, in line heights: this much is always one; on a page with
# wide spacing the usual space counts, up to the second value.
_SAME_PARAGRAPH, _WIDE_SPACING = 0.8, 1.5


@dataclass(frozen=True)
class MarkdownBlock:
    """Un blocco di un documento markdown: paragrafo, tabella, titolo o altro."""

    kind: Literal["paragraph", "table", "deleted", "asset", "heading", "markdown", "aside"]
    text: str = ""
    rows: tuple[tuple[str, ...], ...] = ()
    asset: str | None = None


@dataclass(frozen=True)
class MarkdownSection:
    """Una sezione del documento: posizione e blocchi che contiene."""

    locator: str
    blocks: tuple[MarkdownBlock, ...]


@dataclass(frozen=True)
class MarkdownDocument:
    """Tre livelli di avviso: `limitations` (blocco: il testo può mancare o non essere
    verificato, il documento è incompleto), `notes` (avviso: il testo è giusto ma qualcosa della
    forma non è reso, una riga nel Markdown) e `technical` (solo nel report e nel JSON)."""

    title: str
    sections: tuple[MarkdownSection, ...]
    complete: bool = True
    limitations: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    technical: tuple[str, ...] = ()
    # The table under the title: (name, value), for example ("Codice", "RN-1000").
    facts: tuple[tuple[str, str], ...] = ()


HEADERS_LABEL = "Intestazioni e piè di pagina"
_NOT_READ = "non lette, o lette senza conferma: il testo può mancare o essere sbagliato."
_WITHHELD = "una tabella non è riportata, perché c'è del testo cancellato sopra."
_EMPTY = "senza testo."
_FIGURES_NOT_READ = "disegni e foto non letti: ci sono, ma qui non c'è scritto che cosa dicono."
_CROSS_CHECKED = "scansione: letta dal modello e confermata da una seconda lettura."
_FIGURES_TO_CHECK = ("nei disegni c'è qualcosa letto da un solo modello: è segnato «da verificare "
                     "sul PDF».")
_CHANGES = "le parti evidenziate come modificate non sono segnate qui."
_NO_POSITIONS = "posizione del testo non disponibile."
WORD_NOTE = "File Word: numerazione, modifiche e riquadri di testo non sono controllati."
OLD_WORD_NOTE = "Vecchio file Word: c'è solo il testo, senza tabelle, figure e modifiche."
NO_FIGURES_NOTE = "Le figure non sono riportate qui."
PDF_NOTE = ("Testo preso dal PDF: figure, tabelle senza righe e ordine di lettura vanno "
            "guardati nel documento originale.")
# True of every document of that kind: nothing for a person to do.
ONLY_NOTES = (_CROSS_CHECKED, _FIGURES_TO_CHECK, _CHANGES, _NO_POSITIONS, WORD_NOTE,
              OLD_WORD_NOTE, NO_FIGURES_NOTE, PDF_NOTE)


def _grouped(pages: dict[str, list[int]]) -> tuple[str, ...]:
    return tuple(f"{on_pages(numbers).capitalize()}: {message}"
                 for message, numbers in pages.items() if numbers)


def _trim_table(rows: list[list[str]]) -> list[list[str]]:
    """Senza righe e colonne del tutto vuote: le celle unite dei modelli Excel le moltiplicano."""
    rows = [row for row in rows if any(value.strip() for value in row)]
    keep = [c for c in range(max(map(len, rows), default=0))
            if any(c < len(row) and row[c].strip() for row in rows)]
    return [[row[c] if c < len(row) else "" for c in keep] for row in rows]


def _escape(text: str) -> str:
    text = re.sub(r"([\\`*\[\]<>|~])", r"\\\1", text)
    text = re.sub(r"(?<!\w)_(?!\s)|(?<!\s)_(?!\w)", r"\\_", text)
    text = re.sub(r"(?m)^(\s*)([#>+-])", r"\1\\\2", text)
    text = re.sub(r"(?m)^(\s*\d+)([.)])", r"\1\\\2", text)
    return text.replace("\n", "  \n")


def _inside(box: BBox | None, region: BBox) -> bool:
    return box is not None and (
        region.x0 <= box.x0 and box.x1 <= region.x1
        and region.top <= box.top and box.bottom <= region.bottom
    )


def _overlaps(left: BBox, right: BBox) -> bool:
    return (left.x0 < right.x1 and right.x0 < left.x1
            and left.top < right.bottom and right.top < left.bottom)


def document_from_pages(title: str, pages: Sequence[PageResult],
                        page_markdown: Mapping[int, str] | None = None) -> MarkdownDocument:
    """`page_markdown`: la trascrizione strutturata del modello per pagina (RN/RI). Quando c'è,
    la pagina la usa così com'è: titoli, tabelle e righe restano nell'ordine del modello, mentre
    righe e celle del `PageText`, senza posizioni, metterebbero tutte le tabelle prima dei loro
    titoli."""
    sections = []
    limitations = []
    blocking: dict[str, list[int]] = {_NOT_READ: [], _WITHHELD: [], _EMPTY: [],
                                      _FIGURES_NOT_READ: []}
    notes: dict[str, list[int]] = {_CHANGES: [], _CROSS_CHECKED: [], _FIGURES_TO_CHECK: []}
    technical: dict[str, list[int]] = {_NO_POSITIONS: []}
    if [p.page_number for p in pages] != list(range(1, len(pages) + 1)) or not pages:
        limitations.append("Mancano delle pagine, o non sono in ordine.")
    for page in pages:
        locator = f"Pagina PDF {page.page_number}"
        blocks: list[tuple[BBox | None, MarkdownBlock]] = []
        headers: list[MarkdownBlock] = []
        text = page.text
        if text is None or page.outcome in {PageOutcome.failed, PageOutcome.needs_review}:
            blocking[_NOT_READ].append(page.page_number)
        if page.outcome is PageOutcome.cross_checked:  # provata, ma non sul testo nativo
            notes[_CROSS_CHECKED].append(page.page_number)
        if page.figures_unread:
            blocking[_FIGURES_NOT_READ].append(page.page_number)
        if any(not d.confirmed for figure in page.figures for d in figure.dimensions) or any(
                figure.text and not figure.text_confirmed for figure in page.figures):
            notes[_FIGURES_TO_CHECK].append(page.page_number)
        figures = ((MarkdownBlock("markdown", text="\n".join(figure_lines(page.figures))),)
                   if page.figures else ())
        structured = (page_markdown or {}).get(page.page_number)
        if text is not None and structured and structured.strip():
            sections.append(MarkdownSection(locator, (MarkdownBlock("markdown",
                                                                    text=structured), *figures)))
            continue
        if text is not None:
            regions = []
            for index in sorted({cell.table_index for cell in text.cells}):
                cells = [cell for cell in text.cells if cell.table_index == index]
                height = max(c.row for c in cells) + 1
                width = max(c.col for c in cells) + 1
                rows = [[""] * width for _ in range(height)]
                for cell in cells:
                    rows[cell.row][cell.col] = cell.text
                rows = _trim_table(rows)
                boxes = [c.bbox for c in cells if c.bbox is not None]
                region = None
                if len(boxes) == len(cells):
                    region = BBox(x0=min(b.x0 for b in boxes), top=min(b.top for b in boxes),
                                  x1=max(b.x1 for b in boxes),
                                  bottom=max(b.bottom for b in boxes))
                    regions.append(region)
                unsafe_deletion = any(
                    region is None or span.bbox is None or _overlaps(region, span.bbox)
                    for span in text.deleted_text)
                if unsafe_deletion:
                    blocking[_WITHHELD].append(page.page_number)
                    blocks.append((region, MarkdownBlock(
                        "paragraph", text="Tabella con testo annullato non rappresentata.")))
                else:
                    blocks.append((region, MarkdownBlock(
                        "table", rows=tuple(map(tuple, rows)))))
            blocks.extend(_paragraphs(text, regions))
            blocks.extend((span.bbox, MarkdownBlock("deleted", text=span.text))
                          for span in text.deleted_text)
            # Intestazioni in una riga sola, in fondo alla pagina: il Markdown non dichiara
            # dove stavano, quindi la loro posizione mancante non è un limite.
            if text.header_footer:
                headers = [MarkdownBlock("aside", text=f"{HEADERS_LABEL}: " + " · ".join(
                    value.replace("\n", " ") for value in text.header_footer))]
            if any(box is None for box, _ in blocks):
                technical[_NO_POSITIONS].append(page.page_number)
            if text.changed_in_issue:
                notes[_CHANGES].append(page.page_number)
        if text is not None and not blocks and not headers:
            blocking[_EMPTY].append(page.page_number)
        blocks.sort(key=lambda item: (
            item[0].top if item[0] is not None else float("inf"),
            item[0].x0 if item[0] is not None else 0))
        sections.append(MarkdownSection(
            locator, tuple(block for _, block in blocks) + figures + tuple(headers)))
    limitations.extend(_grouped(blocking))
    return MarkdownDocument(title, tuple(sections), not limitations, tuple(limitations),
                            notes=_grouped(notes), technical=_grouped(technical))


def _paragraphs(text: PageText, regions: Sequence[BBox]
                ) -> list[tuple[BBox | None, MarkdownBlock]]:
    """Le righe fuori dalle tabelle: quelle vicine stanno nello stesso paragrafo, una sotto
    l'altra; la riga che apre un task diventa un titolo."""
    found: list[tuple[BBox | None, MarkdownBlock]] = []
    last: BBox | None = None  # last line of the open paragraph; None = no open paragraph
    before = ""
    usual = _usual_space(text)
    for line in text.lines:
        box = line.bbox
        if any(_inside(box, region) for region in regions):
            last = None
            continue
        title = _TASKS.opening(line.text) is not None and not leaves_open(before)
        if title:
            found.append((box, MarkdownBlock("heading", text=line.text.strip())))
        elif last is not None and box is not None and _close(last, box, usual):
            first, block = found[-1]
            found[-1] = (first, MarkdownBlock("paragraph", text=f"{block.text}\n{line.text}"))
        else:
            found.append((box, MarkdownBlock("paragraph", text=line.text)))
        last = None if title else box
        before = line.text
    return found


def _usual_space(text: PageText) -> float:
    """Lo spazio più comune tra una riga e la prossima in questa pagina."""
    boxes = [line.bbox for line in text.lines if line.bbox is not None]
    gaps = [below.top - above.bottom for above, below in pairwise(boxes)]
    return median([gap for gap in gaps if gap > 0] or [0.0])


def _close(above: BBox, below: BBox, usual: float) -> bool:
    """La riga sotto continua il paragrafo: stessa colonna e poco spazio in mezzo."""
    height = max(above.bottom - above.top, below.bottom - below.top)
    gap = below.top - above.bottom
    allowed = max(_SAME_PARAGRAPH * height, min(usual * 1.2, _WIDE_SPACING * height))
    return -height < gap < allowed and below.x0 < above.x1 and above.x0 < below.x1


def _keep_lines(text: str) -> str:
    """Il Markdown del modello con gli a capo della pagina: senza, chi lo apre vede le righe
    una attaccata all'altra."""
    lines = text.split("\n")
    return "\n".join(
        line.rstrip() + "  " if not _SHAPED_LINE.match(line)
        and not _SHAPED_LINE.match(following) else line
        for line, following in zip(lines, [*lines[1:], ""], strict=True))


def _title(title: str) -> str:
    """Il nome del file senza l'estensione, che sta già nella tabella."""
    path = PurePosixPath(title)
    return path.stem if path.suffix.casefold() in {".pdf", ".doc", ".docx"} else title


def render_document_markdown(document: MarkdownDocument) -> str:
    """Trasforma il documento in testo markdown, con gli avvisi se è incompleto."""
    chunks = [f"# {_escape(_title(document.title))}"]
    facts = [("File di partenza", document.title), *document.facts]
    chunks.append("\n".join(["| | |", "|---|---|", *(
        f"| **{name}** | {_escape(value)} |" for name, value in facts)]))
    if not document.complete or document.limitations or not document.sections:
        chunks.append("\n".join([
            "> ⚠️ **Incompleto: da non usare da solo, guardare anche il documento originale.**", ">",
            *(f"> - {_escape(item)}" for item in document.limitations)]).removesuffix("\n>"))
    if document.notes:
        chunks.append("\n".join(["> Da sapere:", ">",
                                 *(f"> - {_escape(item)}" for item in document.notes)]))
    for section in document.sections:
        chunks.append(f"## {_escape(section.locator)}")
        for block in section.blocks:
            match block.kind:
                case "heading":
                    chunks.append(f"### {_escape(block.text)}")
                case "markdown":  # trascrizione del modello: già Markdown, titoli sotto la pagina
                    chunks.append(_HEADING_RE.sub(
                        lambda m: "#" * min(6, len(m.group(1)) + 2) + " ",
                        _keep_lines(block.text.strip())))
                case "paragraph":
                    chunks.append(_escape(block.text))
                case "aside":
                    chunks.append(f"*{_escape(block.text)}*")
                case "deleted":
                    chunks.append(f"~~{_escape(block.text)}~~")
                case "table":
                    if not block.rows:
                        raise ValueError("table requires rows")
                    width = max(map(len, block.rows))
                    rows = ["| " + " | ".join(
                        _escape(value).replace("\n", "<br>")
                        for value in (*row, *("" for _ in range(width - len(row)))))
                        + " |" for row in block.rows]
                    rows.insert(1, "| " + " | ".join("---" for _ in range(width)) + " |")
                    chunks.append("\n".join(rows))
                case "asset":
                    path = PurePosixPath(block.asset or "")
                    if (not block.asset or path.is_absolute() or ".." in path.parts
                            or ":" in block.asset or "\\" in block.asset):
                        raise ValueError("asset must be a relative local path")
                    chunks.append(f"![{_escape(block.text)}]({quote(block.asset, safe='/')})")
                case _:
                    raise ValueError("unsupported Markdown block")
    return "\n\n".join(chunks) + "\n"
