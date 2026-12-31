"""Una pagina scansionata di lato si raddrizza prima di mostrarla al modello: girata si legge male.

Si guarda solo l'inchiostro, senza modello. Da che parte si legge lo dicono le lettere: quelle che
salgono (maiuscole, b, d, t, cifre) sono molte di più di quelle che scendono (g, p, q). Se il testo
è poco, tutto maiuscolo o non è chiaro la pagina resta com'è: girare una pagina dritta sarebbe
peggio."""

from collections.abc import Sequence
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PIL import Image

LONG_SIDE = 1700       # pixel del lato lungo: una lettera è alta una decina
_INK = 150             # più scuro di così è inchiostro
_RUN = 64              # un tratto più lungo è una linea, non una lettera
_SMALL = 850           # per sapere se la pagina è di lato basta la metà
_WORD = 32             # lì un tratto più lungo è una linea o una parola
_LETTER_GAP = 4        # e lo spazio tra due lettere è più piccolo
_PARTS = 6             # la pagina si divide in 6 × 6 pezzi, che votano
_CLEAR = 2.0           # serve il doppio di quello che dice il contrario
_SURE = 4.0            # un verso vince solo con quattro volte più righe dell'altro
_MIN_LINES = 12        # righe di testo che servono per decidere
_LINE = (6, 48)        # altezza di una riga di testo
_BAND = (0.35, 0.8)    # quanta parte della riga prendono le lettere basse
_OUTSIDE = 0.06        # inchiostro minimo delle lettere che escono dalla fascia
_GAP = 0.08            # sotto questa parte del massimo, tra due righe, è carta


def turn_of(page: "Image.Image") -> int:
    """Di quanti gradi girare la pagina, in senso antiorario, per leggerla: 0, 90 o 270."""
    if not _sideways(_letters(page, _SMALL, _WORD)):
        return 0
    up, down = _rising_lines(_letters(page, LONG_SIDE, _RUN).rotate(90, expand=True))
    if max(up, down) < _MIN_LINES or max(up, down) < _SURE * min(up, down):
        return 0
    return 90 if up > down else 270


def _letters(page: "Image.Image", side: int, rule: int) -> "Image.Image":
    """L'inchiostro della pagina, con il lato lungo di `side` pixel e senza le linee più lunghe di
    `rule`: tabelle e disegni."""
    from PIL import Image, ImageChops

    small = page.convert("L")
    small.thumbnail((side, side), Image.Resampling.BOX)
    ink = small.point([255 if value < _INK else 0 for value in range(256)])
    rules = ImageChops.lighter(_long_runs(ink, 1, 0, rule), _long_runs(ink, 0, 1, rule))
    return ImageChops.subtract(ink, rules)


def _long_runs(ink: "Image.Image", x: int, y: int, far: int) -> "Image.Image":
    """Solo i tratti d'inchiostro che in quella direzione continuano per `far` pixel."""
    return _spread(_spread(ink, x, y, far, thin=True), -x, -y, far)


def _spread(ink: "Image.Image", x: int, y: int, far: int, *, thin: bool = False) -> "Image.Image":
    """L'inchiostro allungato in una direzione, o accorciato con `thin`."""
    from PIL import ImageChops

    mix, length = ImageChops.darker if thin else ImageChops.lighter, 1
    while length < far:
        ink = mix(ink, ImageChops.offset(ink, x * length, y * length))
        length *= 2
    return ink


def _profile(ink: "Image.Image", *, rows: bool) -> list[float]:
    """Quanto inchiostro c'è in ogni riga di pixel, o in ogni colonna."""
    from PIL import Image

    size = (1, ink.height) if rows else (ink.width, 1)
    across = ink.width if rows else ink.height
    flat = ink.convert("F").resize(size, Image.Resampling.BOX)
    return [flat.getpixel((0, at) if rows else (at, 0)) * across / 255  # type: ignore[operator]
            for at in range(max(size))]


def _parts(ink: "Image.Image") -> "list[Image.Image]":
    wide, high = ink.width // _PARTS, ink.height // _PARTS
    return [ink.crop((x * wide, y * high, (x + 1) * wide, (y + 1) * high))
            for y in range(_PARTS) for x in range(_PARTS)]


def _sideways(ink: "Image.Image") -> bool:
    """Le parole vanno dall'alto in basso. Tra due lettere c'è meno spazio che tra due righe:
    riempiti gli spazi piccoli, i tratti lunghi vanno nel verso in cui si legge."""
    from PIL import ImageStat

    def words(x: int, y: int) -> float:
        joined = _spread(_spread(ink, x, y, _LETTER_GAP), -x, -y, _LETTER_GAP, thin=True)
        return ImageStat.Stat(_long_runs(joined, x, y, _WORD)).sum[0]

    return words(0, 1) > _CLEAR * words(1, 0)


def _rising_lines(ink: "Image.Image") -> tuple[int, int]:
    """Le righe di testo con più inchiostro sopra la fascia delle lettere basse, e quelle con più
    inchiostro sotto. Una riga tutta maiuscola non ha una fascia: non vota."""
    up = down = 0
    for part in _parts(ink):
        for line in _text_lines(_profile(part, rows=True)):
            level = sorted(line)[len(line) * 3 // 4] / 2
            band = [at for at, value in enumerate(line) if value > level]
            first, last = band[0], band[-1]
            if not _BAND[0] <= (last - first + 1) / len(line) <= _BAND[1]:
                continue
            above, below = sum(line[:first]), sum(line[last + 1:])
            if max(above, below) < _OUTSIDE * sum(line):
                continue
            up += above > _CLEAR * below
            down += below > _CLEAR * above
    return up, down


def _text_lines(profile: Sequence[float]) -> list[list[float]]:
    """Le righe di testo di un pezzo, divise dove l'inchiostro quasi finisce."""
    paper = max(1.0, _GAP * max(profile, default=0.0))
    lines: list[list[float]] = [[]]
    for value in profile:
        if value >= paper:
            lines[-1].append(value)
        elif lines[-1]:
            lines.append([])
    return [line for line in lines if _LINE[0] <= len(line) <= _LINE[1]]
