"""Com'è fatta una pagina, senza modello: dove sono i disegni e se il testo del PDF basta.

Il testo di un PDF digitale è esatto e non costa niente, ma non dice tutto: una tabella senza
bordi, un apice, una riga barrata o una firma si capiscono solo guardando la pagina. Qui si cerca
ogni segno che può ingannare; se ce n'è uno solo, la pagina la legge il modello (`why_model`).
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import TYPE_CHECKING, Any, cast

from ingestion.models import BBox

if TYPE_CHECKING:
    from PIL import Image

BAND = 0.15  # fascia alta e bassa del foglio: loghi e righe della testata
LOGO_MAX_AREA = 0.03
SYMBOL_MAX_AREA = 0.005  # un'immagine così piccola può essere un simbolo dentro il testo
DRAWING_MIN_STROKES = 8  # curve e linee oblique: meno sono segni sparsi, non un disegno
FREE_RULES = 3  # linee dritte fuori dalle tabelle: di più è una tabella senza bordi
SMALLER = 0.85  # un carattere più piccolo di così, attaccato a un altro, è un apice
WIDE_GAP = 1.8  # spazio tra due parole, in altezze di riga: di più sono due colonne
WORD_TOLERANCE = 1.5  # come il testo delle celle
INK_SCALE = 1.5  # la pagina disegnata per guardarne l'inchiostro: 108 punti per pollice
_DARK, _CONTRAST, _STRAY_INK = 150, 40, 15  # pixel scuro; parola visibile; segni ammessi
_THIN = 1.5
_MARGIN = 0.06  # barre di modifica ai lati del foglio
_MARKER = re.compile(r"[(\[]?(?:\d+(?:\.\d+)*|[A-Za-z]|[ivxIVX]+|[-•–·*])[).\]]?|\S*:")
_SYMBOL_FONT = re.compile(r"symbol|wingding|webding|dingbat|gdt|marlett", re.I)
# I pallini degli elenchi di Word: sono caratteri di un font di simboli, ma si sa che cosa sono.
BULLETS = "\uf0b7\uf0a7\uf0d8\uf076"
_LINKS = frozenset({"Link", "Popup"})

Box = tuple[float, float, float, float]  # x0, top, x1, bottom


@dataclass(frozen=True)
class PageLayout:
    """`why_model`: perché serve il modello, None se il testo del PDF basta. `figure`: la zona dei
    disegni e delle foto. `graphics`: c'è qualcosa di disegnato, oltre a loghi e tabelle."""

    why_model: str | None
    figure: BBox | None = None
    graphics: bool = False
    bold: frozenset[str] = frozenset()  # le righe scritte tutte in grassetto


def page_layout(page: Any, tables: Sequence[Any], printed: "Image.Image") -> PageLayout:
    """`page`: la pagina di pdfplumber; `tables`: le sue tabelle con i bordi; `printed`: com'è sul
    foglio, a scala `INK_SCALE`."""
    width, height = float(page.width), float(page.height)
    boxes = [_grown(table.bbox, 2) for table in tables]
    pictures, strokes, rules, symbols = _graphics(page, boxes, width, height)
    figure = _union([*pictures, *(strokes if len(strokes) >= DRAWING_MIN_STROKES else [])])
    drawn = _grown(figure, 5) if figure is not None else None
    if drawn is not None and len(strokes) >= DRAWING_MIN_STROKES:
        # Le linee dritte che toccano il disegno ne fanno parte: quote, assi, cornice.
        near = [rule for rule in rules if _touch(rule, drawn)]
        figure = _union([figure, *near]) if figure is not None else None
        rules = [rule for rule in rules if rule not in near]
        drawn = _grown(figure, 5) if figure is not None else None
    words = page.extract_words(x_tolerance=WORD_TOLERANCE, extra_attrs=["fontname", "upright"])
    outside = [w for w in words if drawn is None or not _inside(_box(w), drawn)]
    rows = _rows([w for w in outside if not any(_inside(_box(w), box) for box in boxes)])
    why = (_why_strange(page, outside, drawn)
           or ("symbols" if symbols or (strokes and figure is None) else None)
           or ("table_in_drawing" if drawn and any(_touch(box, drawn) for box in boxes) else None)
           or ("free_rules" if len(rules) >= FREE_RULES and not _one_box(rules) else None)
           or _why_rows(rows) or _why_tables(tables, words)
           or _why_ink(printed, page, words, drawn))
    return PageLayout(
        why, BBox(x0=figure[0], top=figure[1], x1=figure[2], bottom=figure[3])
        if figure is not None else None, bool(pictures or strokes),
        frozenset(" ".join(w["text"] for w in row) for row in rows
                  if all("bold" in w["fontname"].casefold() for w in row)))


def _graphics(page: Any, tables: Sequence[Box], width: float, height: float
              ) -> tuple[list[Box], list[Box], list[Box], bool]:
    """Immagini; curve e linee oblique; linee dritte fuori dalle tabelle; simboli disegnati."""
    def in_band(box: Box) -> bool:
        return box[3] <= BAND * height or box[1] >= (1 - BAND) * height

    pictures, strokes, rules, symbols = [], [], [], False
    for image in page.images:
        box = _clipped(_box(image), width, height)
        area = (box[2] - box[0]) * (box[3] - box[1]) / (width * height or 1)
        if area <= 0 or (in_band(box) and area <= LOGO_MAX_AREA):
            continue
        if area < SYMBOL_MAX_AREA:
            symbols = True
        else:
            pictures.append(box)
    for shape in [*page.curves, *page.lines, *page.rects]:
        box = _clipped(_box(shape), width, height)
        if in_band(box) or box[2] < _MARGIN * width or box[0] > (1 - _MARGIN) * width:
            continue
        if shape["object_type"] == "curve" or (shape["object_type"] == "line" and min(
                box[2] - box[0], box[3] - box[1]) > _THIN):
            strokes.append(box)
        elif not any(_inside(box, table) for table in tables):
            rules.append(box)
    return pictures, strokes, rules, symbols


def _why_strange(page: Any, words: Sequence[dict], drawn: Box | None) -> str | None:
    """I segni che il testo da solo non racconta."""
    for note in page.annots:
        kind = str((note.get("data") or {}).get("Subtype") or "").strip("/'")
        if kind not in _LINKS:
            return "annotations"  # note, firme e moduli stanno sopra la pagina
    chars = [c for c in page.chars if c["text"].strip()
             and (drawn is None or not _inside(_box(c), drawn))
             and not (c["text"] in BULLETS and _opens_a_line(c, words))]
    if any(not w["upright"] for w in words):
        return "rotated_text"
    if any(_SYMBOL_FONT.search(c["fontname"]) and c["text"].isascii() and c["text"].isalnum()
           for c in chars) or any(not c["text"].isprintable() or c["text"] == "\ufffd"
                                  or "\ue000" <= c["text"] <= "\uf8ff" for c in chars):
        return "symbols"
    if _raised(chars):
        return "raised_text"
    flat = [_box(s) for s in [*page.lines, *page.rects] if s["bottom"] - s["top"] <= _THIN]
    for word in words:
        x0, top, x1, bottom = _box(word)
        tall = bottom - top
        if any(top + 0.3 * tall < (line[1] + line[3]) / 2 < bottom - 0.3 * tall
               and min(x1, line[2]) - max(x0, line[0]) > 0.5 * (x1 - x0) for line in flat):
            return "struck_text"
    return None


def _opens_a_line(char: dict, words: Sequence[dict]) -> bool:
    middle = (char["top"] + char["bottom"]) / 2
    return not any(w["top"] < middle < w["bottom"] and w["x1"] <= char["x0"] + 1
                   and w["text"] != char["text"] for w in words)


def _raised(chars: Sequence[dict]) -> bool:
    """Un carattere più piccolo attaccato a uno grande: apice, pedice, frazione. I caratteri si
    cercano per posizione, perché un PDF può scriverli in qualunque ordine."""
    ends: dict[int, list[dict]] = {}
    for char in chars:
        ends.setdefault(int(char["x1"] // 3), []).append(char)
    return any(
        -3 <= char["x0"] - before["x1"] <= 2 and before["top"] < char["bottom"]
        and char["top"] < before["bottom"]
        and min(char["size"], before["size"]) < SMALLER * max(char["size"], before["size"])
        for char in chars for at in (-1, 0, 1)
        for before in ends.get(int(char["x0"] // 3) + at, ()))


def _why_ink(printed: "Image.Image", page: Any, words: Sequence[dict], drawn: Box | None
             ) -> str | None:
    """Il foglio e il testo dicono la stessa cosa? Una parola che non si vede (bianca, coperta) o
    un segno che il PDF non spiega (timbro, scritta disegnata) si capiscono solo guardando."""
    gray = printed.convert("L")
    width, height = float(page.width), float(page.height)

    def pixels(box: Box) -> tuple[int, int, int, int]:
        x0, top, x1, bottom = _clipped(box, width, height)
        return (int(x0 * INK_SCALE), int(top * INK_SCALE), int(x1 * INK_SCALE) + 1,
                int(bottom * INK_SCALE) + 1)

    for word in words:
        if any(ch.isalnum() for ch in word["text"]) and not (drawn and _inside(_box(word), drawn)):
            low, high = cast("tuple[int, int]", gray.crop(pixels(_box(word))).getextrema())
            if high - low < _CONTRAST:
                return "hidden_text"
    lines = [_box(shape) for shape in [*page.lines, *page.rects]]
    known = [*(_grown(_box(word), 2) for word in words), *([drawn] if drawn else []),
             *(_grown(edge, 1.5) for box in lines for edge in _edges(box))]
    known += [(0, 0, width, BAND * height), (0, (1 - BAND) * height, width, height),
              (0, 0, _MARGIN * width, height), ((1 - _MARGIN) * width, 0, width, height)]
    for box in known:
        gray.paste(255, pixels(box))
    return "unread_marks" if sum(gray.histogram()[:_DARK]) > _STRAY_INK else None


def _edges(box: Box) -> list[Box]:
    x0, top, x1, bottom = box
    return [(x0, top, x1, top), (x0, bottom, x1, bottom), (x0, top, x0, bottom),
            (x1, top, x1, bottom)]


def _rows(words: Iterable[dict]) -> list[list[dict]]:
    """Le parole riga per riga, da sinistra a destra."""
    rows: list[list[dict]] = []
    for word in sorted(words, key=lambda w: (w["top"] + w["bottom"]) / 2):
        middle = (word["top"] + word["bottom"]) / 2
        if rows and middle <= max(w["top"] + 0.7 * (w["bottom"] - w["top"]) for w in rows[-1]):
            rows[-1].append(word)
        else:
            rows.append([word])
    return [sorted(row, key=lambda w: w["x0"]) for row in rows]


def _why_rows(rows: Sequence[Sequence[dict]]) -> str | None:
    """Colonne senza bordi, o righe una sopra l'altra: l'ordine di lettura non è sicuro."""
    for row in rows:
        wide = [at for at, (one, other) in enumerate(pairwise(row), start=1)
                if other["x0"] - one["x1"] > WIDE_GAP * (one["bottom"] - one["top"])]
        if len(wide) > 1 or (wide and not (
                wide[0] == 1 and _MARKER.fullmatch(row[0]["text"])
                or row[wide[0] - 1]["text"].endswith(":"))):
            return "columns"
    for above, below in pairwise(rows):
        tall = min(w["bottom"] - w["top"] for w in [*above, *below])
        if max(w["bottom"] for w in above) - min(w["top"] for w in below) > 0.35 * tall:
            return "overlapping_lines"
    return None


def _why_tables(tables: Sequence[Any], words: Sequence[dict]) -> str | None:
    """Una tabella con i bordi a metà ha più righe, o più colonne, dentro una cella."""
    for table in tables:
        for row in table.rows:
            many = 0
            for cell in row.cells:
                if cell is None:
                    continue
                lines = _rows([w for w in words if _inside(_box(w), cell)])
                if _why_rows(lines) is not None:
                    return "columns_in_cell"
                many += sum(any(ch.isdigit() for w in line for ch in w["text"])
                            for line in lines) > 1
            if many > 1:
                return "rows_in_cell"
    return None


def _one_box(rules: Sequence[Box]) -> bool:
    """Tutte le linee fanno il bordo di un solo riquadro: dentro c'è una nota, non una tabella."""
    around = _union(rules)
    return around is not None and all(
        max(abs(one - other) for one, other in zip(rule, around, strict=True)) <= _THIN
        or (rule[3] - rule[1] <= _THIN and min(rule[1] - around[1], around[3] - rule[3]) <= _THIN)
        or (rule[2] - rule[0] <= _THIN and min(rule[0] - around[0], around[2] - rule[2]) <= _THIN)
        for rule in rules)


def _box(thing: Any) -> Box:
    return (float(thing["x0"]), float(thing["top"]), float(thing["x1"]), float(thing["bottom"]))


def _clipped(box: Box, width: float, height: float) -> Box:
    return max(0.0, box[0]), max(0.0, box[1]), min(width, box[2]), min(height, box[3])


def _grown(box: Sequence[float], by: float) -> Box:
    return box[0] - by, box[1] - by, box[2] + by, box[3] + by


def _union(boxes: Sequence[Box]) -> Box | None:
    if not boxes:
        return None
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def _touch(one: Box, other: Box) -> bool:
    return (one[0] <= other[2] and other[0] <= one[2]
            and one[1] <= other[3] and other[1] <= one[3])


def _inside(box: Box, region: Sequence[float]) -> bool:
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return region[0] <= x <= region[2] and region[1] <= y <= region[3]

