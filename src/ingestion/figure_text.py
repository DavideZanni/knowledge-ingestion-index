"""Le figure di una pagina scritte come testo, per il documento e per l'indice.

Ogni riga comincia con `>`: non apre mai un task. La quota ha la stessa forma che usa la
validazione quando guarda lei un disegno («diametro: 12,5 mm»).
"""

from collections.abc import Sequence

from ingestion.models import FigureDimension, PageFigure

TO_CHECK = "da verificare sul PDF"
_NAMES = {"drawing": "DISEGNO", "photo": "FOTO", "text": "TESTO IN UN'IMMAGINE"}


def _flat(text: str | None) -> str:
    return " ".join((text or "").split())


def _dimension(dimension: FigureDimension, only_confirmed: bool) -> str:
    quantity = _flat(dimension.quantity)
    label = f" (sigla {_flat(dimension.label)})" if dimension.label else ""
    if only_confirmed and not dimension.confirmed:
        return f"> - {quantity}{label}, {TO_CHECK}"
    value = " ".join(filter(None, (_flat(dimension.value), _flat(dimension.tolerance))))
    return f"> - {quantity}: {value}{label}" + ("" if dimension.confirmed else f", {TO_CHECK}")


def figure_lines(figures: Sequence[PageFigure], *, only_confirmed: bool = False) -> list[str]:
    """`only_confirmed`: per l'indice. Una quota letta da un solo modello c'è, ma senza il numero:
    un numero sbagliato non deve poter confermare un ciclo."""
    lines: list[str] = []
    for figure in figures:
        title = " ".join(filter(None, (f"> [{_NAMES[figure.kind]}]", _flat(figure.number),
                                       _flat(figure.description))))
        rows = [row for row in (figure.text or "").splitlines() if row.strip()]
        if rows and not figure.text_confirmed:
            title += f", {TO_CHECK}"
            rows = [] if only_confirmed else rows
        lines += ([""] if lines else []) + [title]
        lines += [">", *(f"> {row.strip()}" for row in rows)] if rows else []
        lines += [_dimension(dimension, only_confirmed) for dimension in figure.dimensions]
    return lines
