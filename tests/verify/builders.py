"""Costruttori di PageText sintetici per i test di I03 (nessun documento reale)."""

from collections.abc import Sequence

from ingestion.models import BBox, PageSource, PageText, StepVersion, TableCell, TextLine


def line(text: str, top: float, bbox: BBox | None = None) -> TextLine:
    """Riga con bbox inventata; i `top` dei test stanno da 5000 in su, lontani dalle celle."""
    return TextLine(text=text, bbox=bbox or BBox(x0=0, top=top, x1=400, bottom=top + 15))


def cell(table: int, row: int, col: int, text: str) -> TableCell:
    top = table * 1000 + row * 20
    return TableCell(table_index=table, row=row, col=col, text=text,
                     bbox=BBox(x0=col * 100, top=top, x1=col * 100 + 90, bottom=top + 15))


def proof_page(n: int, lines: Sequence[TextLine] = (), cells: Sequence[TableCell] = ()) -> PageText:
    return PageText(page_number=n, source=PageSource.native,
                    reader=StepVersion(name="pdf_native", version="0.1.0"),
                    lines=list(lines), cells=list(cells))


def model_page(n: int, lines: Sequence[TextLine] = (), cells: Sequence[TableCell] = ()) -> PageText:
    return PageText(page_number=n, source=PageSource.visual,
                    reader=StepVersion(name="visual_reader", version="0.1.0"),
                    lines=list(lines), cells=list(cells), model="finto", prompt_version="finto")
