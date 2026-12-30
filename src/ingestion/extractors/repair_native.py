"""Una pagina RN o RI presa dal testo del PDF, senza modello: stessa forma, esatta e a costo zero.

Vale solo per le pagine semplici: ogni dubbio la rimanda al modello, con il motivo. La copertina e
le pagine con i part number vanno sempre al modello, perché lì si legge che documento è. Un disegno
con la sua didascalia non ferma la pagina: il testo si prende dal PDF, il disegno si guarda a parte
(`figures`).
"""

import re
from collections.abc import Sequence

from ingestion.extractors.repair_reader import RepairPageInput, RepairPageReport, text_layer_is_good
from ingestion.extractors.repair_verify import judge_page
from ingestion.models import (
    BBox,
    PageOutcome,
    PageResult,
    PageText,
    StepVersion,
    TableCell,
    center_inside,
)
from ingestion.readers.cross_check import PageCrossCheck
from ingestion.readers.page_layout import BULLETS, PageLayout
from ingestion.readers.visual import norm

NATIVE_VERSION = "pdf_first.v1"
_STEP = StepVersion(name="read_repair_native", version="0.1.0")
# Le pagine da cui il modello ricava i part number a cui vale il documento.
_ABOUT_PARTS = re.compile(r"applicab(?:ility|ilit[àa]|le\s+(?:to|for)|ile\s+a)|effectivity"
                          r"|teile-?nummer|teile-?nr|\bp/n\b|part\s*(?:no\b|number)"
                          r"|numer[oi]\s+(?:di\s+)?parte", re.I)
_CAPTION = re.compile(r"\W*(?:fig(?:ur[ae]|ure)?|abb(?:ildung)?|bild|photo|foto|sketch)"
                      r"\b\.?\s*(?:n\w?\.?\s*)?[A-Z]?\d", re.I)
_CAPTION_NEAR = 45.0  # punti tra il disegno e la sua didascalia
_NUMBERED = re.compile(r"(\d+(?:\.\d+)*)\.?\s+\S")
_BULLET = re.compile(rf"^[•▪◦‣{BULLETS}]\s*")
_TITLE_MAX = 90
_SAME_PARAGRAPH = 0.8  # spazio tra due righe dello stesso paragrafo, in altezze di riga


def native_page(item: RepairPageInput, layout: PageLayout, check: PageCrossCheck
                ) -> tuple[RepairPageReport | None, str]:
    """La pagina letta dal PDF, oppure niente e il motivo per cui serve il modello."""
    layer = item.native_text
    if layer is None or not text_layer_is_good(item):
        return None, "no_text"
    if layer.deleted_text:
        return None, "struck_text"
    if layout.why_model is not None:
        return None, layout.why_model
    if check.missing_in_pdfplumber or check.only_in_pdfplumber or check.suspect_tables:
        return None, "two_readers_differ"
    if any(_ABOUT_PARTS.search(t) for t in [*(ln.text for ln in layer.lines),
                                            *(c.text for c in layer.cells)]):
        return None, "part_numbers"
    markdown = page_markdown(layer, layout, item.frame)
    if markdown is None:
        return None, "figure_without_caption"
    judged = judge_page(item.page_number, item.profile, layer, layer, markdown, step=_STEP,
                        model="none", prompt_version=NATIVE_VERSION, frame=item.frame)
    if judged.result.outcome is not PageOutcome.visual or not judged.markdown.strip():
        return None, "self_check"
    result = PageResult(page_number=item.page_number, outcome=PageOutcome.native, text=layer)
    return RepairPageReport(result=result, markdown=judged.markdown,
                            detail={"read_from": "pdf"}), ""


def page_markdown(layer: PageText, layout: PageLayout, frame: frozenset[str]) -> str | None:
    """Righe, tabelle e didascalie nell'ordine in cui si vedono. None se c'è un disegno senza una
    didascalia: può essere una tabella incollata come immagine, la guarda il modello."""
    tables: dict[int, list[TableCell]] = {}
    for cell in layer.cells:
        tables.setdefault(cell.table_index, []).append(cell)
    header = " ".join(norm(text) for text in [*layer.header_footer, *frame])
    zones, blocks = [], []
    for cells in tables.values():
        zones.append(_around(cells))
        if not all(norm(line) in header for cell in cells for line in cell.text.splitlines()):
            blocks.append((zones[-1].top, _table(cells)))  # il riquadro della testata non si copia
    lines: list[tuple[BBox, str]] = []
    labels: list[tuple[BBox, str]] = []
    captions: list[tuple[BBox, str]] = []
    for line in layer.lines:
        box = line.bbox
        if box is None:
            return None
        if layout.figure is not None and center_inside(box, _wider(layout.figure)):
            (captions if _CAPTION.match(line.text) else labels).append((box, line.text))
        elif any(center_inside(box, zone) for zone in zones) or norm(line.text) in frame:
            continue
        elif layout.figure is not None and _is_caption(box, line.text, layout.figure, layer):
            captions.append((box, line.text))
        else:
            lines.append((box, line.text))
    if layout.figure is not None:
        if not captions:
            return None
        shown = [f"> [FIGURE] {' - '.join(' '.join(text.split()) for _box, text in captions)}"]
        if labels:
            shown.append("> Labels: " + ", ".join(" ".join(t.split()) for _box, t in labels))
        blocks.append((layout.figure.top, "\n".join(shown)))
    blocks += _paragraphs(_joined(lines), layout.bold)
    return "\n\n".join(text for _top, text in sorted(blocks, key=lambda block: block[0]))


def _is_caption(box: BBox, text: str, figure: BBox, layer: PageText) -> bool:
    """«Figura 2 …» subito sopra o sotto il disegno. La riga di un paragrafo che comincia così, e
    una frase che finisce con il punto, restano testo."""
    if not _CAPTION.match(text) or len(text) > _TITLE_MAX or text.rstrip().endswith("."):
        return False
    if not (0 <= box.top - figure.bottom + 5 <= _CAPTION_NEAR
            or 0 <= figure.top - box.bottom + 5 <= _CAPTION_NEAR):
        return False
    tall = box.bottom - box.top
    return not any(
        other.bbox is not None and other.bbox != box
        and other.bbox.x0 < box.x1 and box.x0 < other.bbox.x1
        and -tall < box.top - other.bbox.bottom < _SAME_PARAGRAPH * tall
        and not center_inside(other.bbox, _wider(figure)) for other in layer.lines)


def _wider(box: BBox) -> BBox:
    return BBox(x0=box.x0 - 5, top=box.top - 5, x1=box.x1 + 5, bottom=box.bottom + 5)


def _around(cells: Sequence[TableCell]) -> BBox:
    boxes = [cell.bbox for cell in cells if cell.bbox is not None]
    return BBox(x0=min(b.x0 for b in boxes), top=min(b.top for b in boxes),
                x1=max(b.x1 for b in boxes), bottom=max(b.bottom for b in boxes))


def _table(cells: Sequence[TableCell]) -> str:
    """La tabella in Markdown. Il valore di una cella unita si ripete in ogni riga e colonna che
    copre, come chiedono le regole date al modello; un riquadro di una cella sola è testo."""
    if len(cells) == 1:
        return cells[0].text
    tops, lefts = _starts(cells, "top"), _starts(cells, "x0")
    grid = {(r, c): "" for r in range(len(tops)) for c in range(len(lefts))}
    for cell in cells:
        box = cell.bbox
        if box is None:
            continue
        for r, top in enumerate(tops):
            for c, left in enumerate(lefts):
                if box.top - 1 <= top < box.bottom - 1 and box.x0 - 1 <= left < box.x1 - 1:
                    grid[r, c] = "<br>".join(cell.text.replace("|", "\\|").splitlines())
    rows = ["| " + " | ".join(grid[r, c] for c in range(len(lefts))) + " |"
            for r in range(len(tops))]
    rows.insert(1, "|" + "---|" * len(lefts))
    return "\n".join(rows)


def _starts(cells: Sequence[TableCell], side: str) -> list[float]:
    """Dove cominciano le righe (o le colonne): differenze di un punto sono la stessa linea."""
    found: list[float] = []
    for value in sorted(getattr(cell.bbox, side) for cell in cells if cell.bbox is not None):
        if not found or value - found[-1] > 1:
            found.append(value)
    return found


def _joined(lines: Sequence[tuple[BBox, str]]) -> list[tuple[BBox, str]]:
    """Il numero di un punto e il suo testo, che il PDF può dare staccati, sulla stessa riga."""
    out: list[tuple[BBox, str]] = []
    for box, text in sorted(lines, key=lambda line: (line[0].top + line[0].bottom) / 2):
        middle = (box.top + box.bottom) / 2
        if out and out[-1][0].top < middle < out[-1][0].bottom:
            before, said = out[-1]
            text = f"{said} {text}" if before.x0 <= box.x0 else f"{text} {said}"
            box = BBox(x0=min(before.x0, box.x0), top=min(before.top, box.top),
                       x1=max(before.x1, box.x1), bottom=max(before.bottom, box.bottom))
            out.pop()
        out.append((box, text))
    return out


def _paragraphs(lines: Sequence[tuple[BBox, str]], bold: frozenset[str]
                ) -> list[tuple[float, str]]:
    found: list[tuple[float, str]] = []
    titles = [_title(text, bold) for _box, text in lines]
    for at, (box, text) in enumerate(lines):
        written = titles[at] or re.sub(r"^([#>|])", r"\\\1", _BULLET.sub("- ", text))
        if at and titles[at] is None and titles[at - 1] is None:
            above = lines[at - 1][0]
            if box.top - above.bottom < _SAME_PARAGRAPH * (box.bottom - box.top):
                found[-1] = (found[-1][0], f"{found[-1][1]}\n{written}")
                continue
        found.append((box.top, written))
    return found


def _title(text: str, bold: frozenset[str]) -> str | None:
    """Un titolo numerato, in grassetto o tutto maiuscolo, con il livello della sua numerazione."""
    number = _NUMBERED.match(text)
    if number is None or len(text) > _TITLE_MAX or text.rstrip().endswith((".", ";", ",")):
        return None
    letters = [ch for ch in text if ch.isalpha()]
    if not letters or not (" ".join(text.split()) in bold or all(ch.isupper() for ch in letters)):
        return None
    return "#" * min(6, number.group(1).count(".") + 2) + f" {text}"

