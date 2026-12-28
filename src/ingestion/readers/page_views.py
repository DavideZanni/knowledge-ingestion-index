"""Una pagina per leggerne i disegni: intera, poi sei riquadri ingranditi che si sovrappongono.
Le stesse misure che usa la validazione (con la sola pagina intera le quote piccole si perdono)."""

import io
from collections.abc import Callable
from typing import TYPE_CHECKING

from ingestion.llm import ModelImage

if TYPE_CHECKING:
    from PIL import Image

VIEW_PX = 1568
VIEW_AREA = 1_150_000
VIEW_BYTES = 1_000_000  # sette immagini devono stare in una richiesta
OVERLAP = 0.12


def page_views(size: tuple[float, float], render: "Callable[[float], Image.Image]"
               ) -> list[ModelImage]:
    """`size`: larghezza e altezza in punti; `render` disegna la pagina a una scala."""
    width, height = size
    columns, rows = (2, 3) if height >= width else (3, 2)
    box = width / columns * (1 + OVERLAP), height / rows * (1 + OVERLAP)
    scale = min(VIEW_PX / max(*box, 1.0), (VIEW_AREA / max(box[0] * box[1], 1)) ** 0.5)
    page = render(scale)
    wide, high = page.size
    tile = min(wide, round(box[0] * scale)), min(high, round(box[1] * scale))
    tiles = []
    for row in range(rows):
        for column in range(columns):
            left = (wide - tile[0]) * column // (columns - 1)
            top = (high - tile[1]) * row // (rows - 1)
            tiles.append(page.crop((left, top, left + tile[0], top + tile[1])))
    shrink = min(1.0, VIEW_PX / max(wide, high), (VIEW_AREA / (wide * high)) ** 0.5)
    whole = page.resize((max(1, round(wide * shrink)), max(1, round(high * shrink))))
    return [_encode(view) for view in (whole, *tiles)]


def _encode(image: "Image.Image") -> ModelImage:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    if buffer.tell() <= VIEW_BYTES:
        return ModelImage(format="png", data=buffer.getvalue())
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=90)
    return ModelImage(format="jpeg", data=buffer.getvalue())
