"""Le quote ancora in dubbio le guardano da vicino due modelli diversi (MI-19)."""

from typing import Any

import pytest
from fakes import giro

from ingestion import figures
from ingestion.documents import ModelBackend
from ingestion.llm import ModelImage, ModelPermanentError, ModelResult, ModelSettings, ModelUsage


def _size(value: str, label: str | None = "A", quantity: str = "diametro") -> dict[str, Any]:
    return {"label": label, "quantity": quantity, "value": value, "image": 2}


class _Eyes:
    """Un modello che a ogni domanda dà la risposta dopo."""

    def __init__(self, *answers: list[dict[str, Any]] | None) -> None:
        self.answers, self.looks = list(answers), 0

    def call_json(self, _request: Any, schema: Any) -> ModelResult:
        """Le quote della prossima lettura; None = non risponde."""
        self.looks += 1
        sizes = self.answers.pop(0)
        if sizes is None:
            raise ModelPermanentError("server", 1)
        return ModelResult(value=schema(figures=[{"kind": "drawing", "dimensions": sizes}]),
                           usage=ModelUsage(input_tokens=1, output_tokens=1, calls=1))


def _read(first: _Eyes, other: _Eyes, views: int = 2) -> list[tuple[str, bool]]:
    from PIL import Image, ImageDraw

    from ingestion.readers.page_views import _encode
    sheet = Image.new("RGB", (200, 200), "white")
    ImageDraw.Draw(sheet).rectangle((20, 20, 180, 180), outline="black", width=4)
    images: list[ModelImage] = [_encode(sheet)] * views
    found = figures.read_page(1, images, "", ModelBackend(
        first, ModelSettings(model_id=giro.MODEL), cross_client=other,
        cross_settings=ModelSettings(model_id="eu.anthropic.altro")))
    assert found.failed is None
    return [(d.value, d.confirmed) for f in found.figures for d in f.dimensions]


@pytest.mark.parametrize(("first", "other", "expected"), [
    # Il secondo da vicino dà ragione al primo, e la sua lettura sbagliata va via.
    ((["12.5"], ["12.5"]), (["12.6"], ["12.5"]), [("12.5", True)]),
    # Tutti e due leggono bene solo da vicino.
    ((["12.6"], ["12.5"]), (["12.7"], ["12.5"]), [("12.5", True)]),
    # Restano diverse: si tengono tutte e due, da verificare.
    ((["12.5"], ["12.5"]), (["12.6"], ["12.6"]), [("12.5", False), ("12.6", False)]),
    # Da vicino il secondo non vede niente: non si toglie niente.
    ((["12.5"], ["12.5"]), (["12.6"], []), [("12.5", False), ("12.6", False)])])
def test_serve_il_si_di_due_modelli_diversi(first: Any, other: Any, expected: Any) -> None:
    eyes = [_Eyes(*([_size(v) for v in look] for look in looks)) for looks in (first, other)]
    assert sorted(_read(eyes[0], eyes[1])) == expected
    assert (eyes[0].looks, eyes[1].looks) == (2, 2)


def test_se_non_ci_sono_dubbi_non_si_paga_un_altro_sguardo() -> None:
    first, other = _Eyes([_size("12.5")]), _Eyes([_size("12.5")])
    assert _read(first, other) == [("12.5", True)] and other.looks == 1
    first, other = _Eyes([_size("12.5")], [_size("12.6")]), _Eyes([_size("12.6")])
    assert _read(first, other) == [("12.6", True)] and other.looks == 1


def test_una_quota_giusta_resta_se_da_vicino_non_si_rivede() -> None:
    both = [_size("8.25", "B"), _size("12.5")]
    first, other = _Eyes(both, [_size("12.5")]), _Eyes(
        [_size("8.25", "B"), _size("12.6")], [_size("12.5")])
    assert sorted(_read(first, other)) == [("12.5", True), ("8.25", True)]


def test_se_l_ultimo_sguardo_non_riesce_resta_quello_di_prima() -> None:
    first, other = _Eyes([_size("12.5")], [_size("12.5")]), _Eyes([_size("12.6")], None)
    assert sorted(_read(first, other)) == [("12.5", False), ("12.6", False)]


def test_troppi_riquadri_non_si_guardano_due_volte_uguali() -> None:
    sizes = [[{**_size(value), "image": None}] for value in ("12.5", "12.5", "12.6")]
    first, other = _Eyes(sizes[0], sizes[1]), _Eyes(sizes[2])
    assert len(_read(first, other, views=figures.MAX_ENLARGED + 2)) == 2
    assert other.looks == 1


def test_l_altro_guarda_solo_i_pezzi_con_i_dubbi() -> None:
    """Il modello caro riceve al massimo tre pezzi ingranditi, non tutti e dodici."""
    class _Counting(_Eyes):
        images: list[int]

        def call_json(self, request: Any, schema: Any) -> ModelResult:
            self.images = [*getattr(self, "images", []), len(request.messages[0].blocks) - 1]
            return super().call_json(request, schema)

    def at(image: int | None, value: str, label: str) -> dict[str, Any]:
        return {**_size(value, label), "image": image}

    far = [at(n, f"1{n}.5", "ABC"[n - 1]) for n in (1, 2, 3)]
    first = _Counting(far, [at(n, d["value"], d["label"]) for n, d in enumerate(far, 5)])
    other = _Counting([at(n, f"2{n}.5", "ABC"[n - 1]) for n in (1, 2, 3)], [])
    _read(first, other, views=3)
    assert first.images == [3 - 1, 12] and other.images == [3, 3]
    # Se da vicino il primo non vede più niente, il modello caro non si chiama.
    first, other = _Counting(far, []), _Counting([at(1, "21.5", "A")])
    _read(first, other, views=3)
    assert len(other.images) == 1
