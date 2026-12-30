"""Una linea obliqua, o una pagina che non si analizza, non fa perdere il documento."""

import json

import pytest
from fakes import giro
from fixtures.sintetici.pdf.builder import Page, Run, Seg, make_pdf

from ingestion import batch, documents
from ingestion.models import PageReadError
from ingestion.readers import pdf
from ingestion.readers.pdf import PdfReader, PdfSession

KEY = f"{giro.RN_FOLDER}RN_000.pdf"


def drawing() -> Seg:
    """Una linea sola fatta di due pezzi storti: «m l l», come nei disegni."""
    return Seg(300, 40, "340 90 l 400", 60)  # type: ignore[arg-type]


def pages(count: int = 3) -> bytes:
    marks = [40, 140, 240]
    return make_pdf([Page(
        runs=[*(Run(50, 700 - 20 * i, 10, f"RN-1000 stesura page {p} line {i}") for i in range(8)),
              Run(50, 60, 10, "A9-11")],
        segs=[*(Seg(x, 40, x, 240) for x in marks), *(Seg(40, y, 240, y) for y in marks),
              *([drawing()] if p == 2 else [])]) for p in range(1, count + 1)])


def read(model=None):
    store = giro.Store()
    report = batch.run(giro.ej200_config(), giro.factory(
        giro.Source({KEY: pages()}), store, giro.model_backend(model or giro.Model())))
    outcome = giro.by_name(report)["RN_000.pdf"]
    stored = store.objects.get(f"{outcome.bundle}/RN_000.json")
    return outcome, None if stored is None else json.loads(stored)["extraction"]["pages"]


def test_a_page_with_an_oblique_line_keeps_its_profile_and_its_table():
    session = PdfReader().open(pages())
    assert [(p.page_number, p.ruled_tables) for p in session.analyze_pages()] == [
        (1, 1), (2, 1), (3, 1)]
    assert "A9-11" in [cell.text for cell in session.read_native(2).cells]


def test_a_repair_with_an_oblique_line_is_read_whole():
    outcome, found = read()
    assert outcome.error_type is None
    assert [p["page_number"] for p in found] == [1, 2, 3]


def test_a_page_that_cannot_be_analysed_is_told_and_the_others_stay(monkeypatch):
    real = PdfSession._profile

    def fail(self, n):
        if n == 2:
            raise KeyError("testo")
        return real(self, n)

    monkeypatch.setattr(PdfSession, "_profile", fail)
    outcome, found = read()
    assert outcome.error_type is None and outcome.json == "complete"
    assert outcome.status == "blocked"
    assert [(p["outcome"] == "failed", p["reasons"] == ["page_missing"]) for p in found] == [
        (False, False), (True, True), (False, False)]


def test_a_failed_search_for_tables_does_not_lose_the_page(monkeypatch):
    def fail(*_args):
        raise KeyError

    monkeypatch.setattr(pdf, "_find_tables", fail)
    session = PdfReader().open(pages())
    assert [p.page_number for p in session.analyze_pages()] == [1, 2, 3]
    with pytest.raises(PageReadError):
        session.read_native(1)


def test_a_text_layer_that_cannot_be_read_goes_to_the_model_as_an_image(monkeypatch):
    real, asked = PdfSession.read_native, []

    def fail(self, n):
        if n == 2:
            raise PageReadError("page 2")
        return real(self, n)

    class Model(giro.Model):
        def call_json(self, request, schema):
            asked.append(len(request.messages[0].blocks))
            if len(request.messages[0].blocks) == 1:
                request = request.model_copy(update={"messages": [request.messages[0].model_copy(
                    update={"blocks": [giro.ModelText(text="x\nRN-1000 page 2")]})]})
            return super().call_json(request, schema)

    monkeypatch.setattr(PdfSession, "read_native", fail)
    outcome, found = read(Model())
    assert outcome.error_type is None and asked == [2, 1, 2]
    assert [p["outcome"] == "needs_review" for p in found][1]


def test_a_scanned_rdr_tells_the_page_it_could_not_analyse(monkeypatch):
    real = PdfSession._profile

    def fail(self, n):
        if n == 2:
            raise KeyError
        return real(self, n)

    monkeypatch.setattr(PdfSession, "_profile", fail)
    with documents._RdrPages(pages(), giro.model_backend(giro.Model())()) as rdr:
        assert [p.outcome.value for p in rdr.all()] == ["native", "failed", "native"]
