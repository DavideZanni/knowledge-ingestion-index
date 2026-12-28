"""Document content rendering, independent of structured extraction records."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Literal
from urllib.parse import quote

from ingestion.models import BBox, PageOutcome, PageResult

_HEADING_RE = re.compile(r"(?m)^(#{1,6})\s+")


@dataclass(frozen=True)
class MarkdownBlock:
    """Un blocco di un documento markdown: paragrafo, tabella, titolo o altro."""

    kind: Literal["paragraph", "table", "deleted", "asset", "heading", "markdown"]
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


HEADERS_LABEL = "Intestazioni e piè di pagina"
_WITHHELD = "tables withheld because deleted text overlaps or cannot be located safely."
_CROSS_CHECKED = "no text layer; read by the model and confirmed by a second reading (D-115)."


def page_ranges(numbers: Sequence[int]) -> str:
    """«1–3, 5»: pagine in intervalli, per un avviso per documento invece di uno per pagina."""
    parts: list[str] = []
    ordered = sorted(set(numbers))
    start = prev = ordered[0] if ordered else 0
    for n in [*ordered[1:], None]:
        if n is not None and n == prev + 1:
            prev = n
            continue
        parts.append(str(start) if start == prev else f"{start}–{prev}")
        if n is not None:
            start = prev = n
    return ", ".join(parts) if ordered else ""


def _grouped(pages: dict[str, list[int]]) -> tuple[str, ...]:
    return tuple(f"Pagine PDF {page_ranges(numbers)}: {message}"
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
    blocking: dict[str, list[int]] = {"unavailable or unverified content.": [],
                                      _WITHHELD: [], "empty content.": []}
    notes: dict[str, list[int]] = {"revision highlighting not rendered.": [],
                                   _CROSS_CHECKED: []}
    technical: dict[str, list[int]] = {"content positions unavailable.": []}
    if [p.page_number for p in pages] != list(range(1, len(pages) + 1)) or not pages:
        limitations.append("Missing or unordered PDF pages.")
    for page in pages:
        locator = f"Pagina PDF {page.page_number}"
        blocks: list[tuple[BBox | None, MarkdownBlock]] = []
        headers: list[MarkdownBlock] = []
        text = page.text
        if text is None or page.outcome in {PageOutcome.failed, PageOutcome.needs_review}:
            blocking["unavailable or unverified content."].append(page.page_number)
        if page.outcome is PageOutcome.cross_checked:  # provata, ma non sul testo nativo
            notes[_CROSS_CHECKED].append(page.page_number)
        structured = (page_markdown or {}).get(page.page_number)
        if text is not None and structured and structured.strip():
            sections.append(MarkdownSection(locator, (MarkdownBlock("markdown",
                                                                    text=structured),)))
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
            blocks.extend(
                (line.bbox, MarkdownBlock("paragraph", text=line.text))
                for line in text.lines if not any(_inside(line.bbox, r) for r in regions))
            blocks.extend((span.bbox, MarkdownBlock("deleted", text=span.text))
                          for span in text.deleted_text)
            # Intestazioni in un blocco a parte, in fondo alla pagina: il Markdown non dichiara
            # dove stavano, quindi la loro posizione mancante non è un limite.
            if text.header_footer:
                headers = [MarkdownBlock("heading", text=HEADERS_LABEL),
                           *(MarkdownBlock("paragraph", text=value)
                             for value in text.header_footer)]
            if any(box is None for box, _ in blocks):
                technical["content positions unavailable."].append(page.page_number)
            if text.changed_in_issue:
                notes["revision highlighting not rendered."].append(page.page_number)
        if text is not None and not blocks and not headers:
            blocking["empty content."].append(page.page_number)
        blocks.sort(key=lambda item: (
            item[0].top if item[0] is not None else float("inf"),
            item[0].x0 if item[0] is not None else 0))
        sections.append(MarkdownSection(
            locator, tuple(block for _, block in blocks) + tuple(headers)))
    limitations.extend(_grouped(blocking))
    return MarkdownDocument(title, tuple(sections), not limitations, tuple(limitations),
                            notes=_grouped(notes), technical=_grouped(technical))


def render_document_markdown(document: MarkdownDocument) -> str:
    """Trasforma il documento in testo markdown, con gli avvisi se è incompleto."""
    chunks = [f"# {_escape(document.title)}"]
    if not document.complete or document.limitations or not document.sections:
        chunks.append("> INCOMPLETO - non usare come documento completo.")
    chunks.extend(f"> {_escape(item)}" for item in document.limitations)
    if document.notes:
        chunks.append(f"> Note: {_escape(' '.join(document.notes))}")
    for section in document.sections:
        chunks.append(f"## {_escape(section.locator)}")
        for block in section.blocks:
            match block.kind:
                case "heading":
                    chunks.append(f"### {_escape(block.text)}")
                case "markdown":  # trascrizione del modello: già Markdown, titoli sotto la pagina
                    chunks.append(_HEADING_RE.sub(
                        lambda m: "#" * min(6, len(m.group(1)) + 2) + " ", block.text.strip()))
                case "paragraph":
                    chunks.append(_escape(block.text))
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
