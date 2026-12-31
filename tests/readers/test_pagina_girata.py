"""Una pagina scansionata di lato arriva al modello dritta; una dritta non si tocca."""

import io

import pytest
from PIL import Image, ImageDraw, ImageFont

from ingestion.models import BBox
from ingestion.readers.pdf import PdfReader
from ingestion.readers.upright import turn_of

ROWS = ("Rimuovere il materiale in rilievo e raccordare",
        "Qualsiasi numero, profondità 0,25 mm senza materiale",
        "Clean and demagnetize, then repeat the examination",
        "Non accettabile. Vedere azione correttiva al 4.1.2")


def sheet(rows: int = 40, *, upper: bool = False) -> Image.Image:
    """Un foglio A4 con delle righe di testo e una riga lunga in alto."""
    page = Image.new("RGB", (1240, 1754), "white")
    draw, font = ImageDraw.Draw(page), ImageFont.load_default(24)
    draw.line((90, 100, 1150, 100), fill="black", width=3)
    for n in range(rows):
        text = ROWS[n % len(ROWS)]
        draw.text((100, 130 + 38 * n), text.upper() if upper else text, fill="black", font=font)
    return page


@pytest.mark.parametrize("turned", [90, 270])
def test_una_pagina_di_lato_si_raddrizza(turned: int) -> None:
    assert (turn_of(sheet().rotate(turned, expand=True)) + turned) % 360 == 0


@pytest.mark.parametrize("page", [
    sheet(), sheet(upper=True), sheet(rows=3), sheet(rows=0),
    sheet(rows=3).rotate(90, expand=True), sheet(upper=True).rotate(90, expand=True)])
def test_una_pagina_dritta_o_poco_chiara_resta_com_e(page: Image.Image) -> None:
    assert turn_of(page) == 0


def test_il_modello_vede_dritta_la_pagina_i_riquadri_e_la_zona() -> None:
    scan = io.BytesIO()
    sheet().rotate(90, expand=True).save(scan, format="PDF", resolution=150)
    with PdfReader().open(scan.getvalue()) as session:
        page = Image.open(io.BytesIO(session.render_png(1, 100)))
        whole, *parts = session.render_views(1)
        zone, *_ = session.render_views(1, BBox(x0=0, top=0, x1=200, bottom=590))
    assert page.height > page.width and len(parts) > 1
    for image in (page, Image.open(io.BytesIO(whole.data))):
        top = image.convert("L").resize((1, 100), Image.Resampling.BOX)
        assert image.height > image.width
        assert min(top.getpixel((0, y)) for y in range(4, 8)) < 235     # la riga lunga è in alto
        assert top.getpixel((0, 97)) > 250
    view = Image.open(io.BytesIO(zone.data))
    assert view.width > view.height
