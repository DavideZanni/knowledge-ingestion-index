"""Una pagina, o una sua zona, per leggerne i disegni: intera, poi in riquadri ingranditi che si
sovrappongono. Le stesse misure che usa la validazione: con la sola pagina intera le quote piccole
si perdono. Un riquadro bianco non si manda: costerebbe e non dice niente."""

import io
from collections.abc import Callable
from math import ceil
from typing import TYPE_CHECKING, cast

from ingestion.llm import ModelImage
from ingestion.models import BBox

if TYPE_CHECKING:
    from PIL import Image

VIEW_PX = 1568
ZOOM = 2
VIEW_AREA = 1_150_000
VIEW_BYTES = 1_000_000  # sette immagini devono stare in una richiesta
OVERLAP = 0.12
TILE_POINTS = 560  # un riquadro più largo di così non è più ingrandito: fogli A2 e più grandi
MAX_TILES = 19  # con la pagina intera fanno venti immagini, il massimo di una richiesta
ZONE_EDGE = 12.0  # punti intorno alla zona: le quote stanno spesso sul bordo
_SLACK = 0.1  # una zona appena più grande di un riquadro non se ne prende un altro
_INK = 200  # più chiaro di così è carta


def page_views(size: tuple[float, float], render: "Callable[[float], Image.Image]",
               zone: BBox | None = None, turn: int = 0) -> list[ModelImage]:
    """`size`: larghezza e altezza in punti; `render` disegna la pagina a una scala. Una zona si
    divide in meno riquadri, ingranditi come quelli della pagina intera. `turn`: di quanti gradi si
    gira ogni riquadro, se la pagina è di lato."""
    width, height = size
    columns, rows = _grid(width, height)
    box = width / columns * (1 + OVERLAP), height / rows * (1 + OVERLAP)
    scale = min(VIEW_PX / max(*box, 1.0), (VIEW_AREA / max(box[0] * box[1], 1)) ** 0.5)
    page = render(scale)
    if zone is not None:
        page = page.crop((max(0, round((zone.x0 - ZONE_EDGE) * scale)),
                          max(0, round((zone.top - ZONE_EDGE) * scale)),
                          min(page.width, round((zone.x1 + ZONE_EDGE) * scale)),
                          min(page.height, round((zone.bottom + ZONE_EDGE) * scale))))
        columns = max(1, ceil(page.width / (box[0] * scale) - _SLACK))
        rows = max(1, ceil(page.height / (box[1] * scale) - _SLACK))
    if columns * rows == 1:
        return [_encode(page.rotate(turn, expand=True))]
    wide, high = page.size
    tile = (wide if columns == 1 else round(box[0] * scale),
            high if rows == 1 else round(box[1] * scale))
    tiles = []
    for row in range(rows):
        for column in range(columns):
            left = (wide - tile[0]) * column // max(1, columns - 1)
            top = (high - tile[1]) * row // max(1, rows - 1)
            view = page.crop((left, top, left + tile[0], top + tile[1]))
            if not _blank(view):
                tiles.append(view)
    shrink = min(1.0, VIEW_PX / max(wide, high), (VIEW_AREA / (wide * high)) ** 0.5)
    whole = page.resize((max(1, round(wide * shrink)), max(1, round(high * shrink))))
    return [_encode(view.rotate(turn, expand=True)) for view in (whole, *tiles)]


def enlarged(view: ModelImage) -> list[ModelImage]:
    """Un riquadro diviso in quattro, ognuno grande il doppio: per un valore solo, l'ultima volta
    che si guarda."""
    from PIL import Image

    with Image.open(io.BytesIO(view.data)) as sheet:
        page = sheet.convert("RGB")
    wide, high = (max(1, round(side / 2 * (1 + OVERLAP))) for side in page.size)
    parts = [page.crop((left, top, left + wide, top + high))
             for top in (0, page.height - high) for left in (0, page.width - wide)]
    return [_encode(part.resize((part.width * ZOOM, part.height * ZOOM), Image.Resampling.LANCZOS))
            for part in parts if not _blank(part)] or [view]


def _grid(width: float, height: float) -> tuple[int, int]:
    columns, rows = (2, 3) if height >= width else (3, 2)
    columns = max(columns, ceil(width / TILE_POINTS))
    rows = max(rows, ceil(height / TILE_POINTS))
    while columns * rows > MAX_TILES:
        columns, rows = ((columns - 1, rows) if width / columns < height / rows
                         else (columns, rows - 1))
    return columns, rows


def _blank(image: "Image.Image") -> bool:
    return cast("tuple[int, int]", image.convert("L").getextrema())[0] >= _INK


def _encode(image: "Image.Image") -> ModelImage:
    from ingestion.readers.pdf import without_colours  # pdf usa già questo modulo

    image, buffer = without_colours(image), io.BytesIO()
    image.save(buffer, format="PNG", compress_level=3)
    if buffer.tell() <= VIEW_BYTES:
        return ModelImage(format="png", data=buffer.getvalue())
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=90)
    return ModelImage(format="jpeg", data=buffer.getvalue())
