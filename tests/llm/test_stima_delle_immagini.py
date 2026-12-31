"""La spesa prenotata segue la grandezza delle immagini; una chiamata caduta si vede a parte."""

import io
import json
from pathlib import Path

from PIL import Image

from ingestion.llm import _TOKENS_PER_IMAGE, _image_tokens, ledger_totals


def _png(width: int, height: int) -> bytes:
    buffer = io.BytesIO()
    Image.new("L", (width, height), 255).save(buffer, format="PNG")
    return buffer.getvalue()


def test_un_immagine_piccola_prenota_poco_e_mai_meno_del_vero() -> None:
    assert 1200 * 1100 / 750 < _image_tokens(_png(1200, 1100)) < 2100
    assert _image_tokens(_png(4000, 4000)) == _TOKENS_PER_IMAGE
    assert _image_tokens(b"rotta") == _TOKENS_PER_IMAGE


def test_le_chiamate_senza_risposta_si_contano_a_parte(tmp_path: Path) -> None:
    rows = [("reserve", "a", 0.2), ("settle", "a", 0.01), ("reserve", "b", 0.2),
            ("settle", "b", 0.2), ("reserve", "c", 0.2), ("settle", "c", 0.0)]
    book = tmp_path / "spesa.jsonl"
    book.write_text("".join(json.dumps({"type": t, "id": i, "usd": u}) + "\n"
                            for t, i, u in rows))
    total = ledger_totals(book)
    assert (total.calls, total.refused, total.guessed, total.guessed_usd) == (3, 1, 1, 0.2)
