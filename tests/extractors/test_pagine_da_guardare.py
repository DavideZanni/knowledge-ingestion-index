"""I gruppi di pagine «da guardare» visti nella prova vera: quelle giuste passano, le altre no."""

import pytest
from extractors.test_righe_di_tabella_altrove import BAD, GOOD, judge
from extractors.test_rilettura_dei_dubbi import PAGE, Reads
from fakes import giro
from fixtures.sintetici.pdf.builder import Img, Page, Run, make_pdf

from ingestion import documents
from ingestion.llm import ModelSettings
from ingestion.models import DocType, PageOutcome, Program

JUNK = ["l1sp3ct tne o0re qf ths hcus1ng rn4 :;9 b0re", "M4x1mum wesr 9.8 rnm /(3/4a",
        "R3ject 1f cvcr"]
FULL = Img(0, 0, 612, 792)


def read(layer, first, second, image=FULL):
    runs = [Run(40, 700 - 20 * i, 10, line) for i, line in enumerate(layer)]
    settings = ModelSettings(model_id=giro.MODEL)
    backend = documents.ModelBackend(Reads(first), settings, dpi=20, cross_client=second,
                                     cross_settings=settings)
    record, _reasons = documents._repair_record(documents.DocumentInput(
        "x/RN_1.pdf", "RN_1.pdf", DocType.RN, Program.ej200,
        make_pdf([Page(runs=runs, images=[image] if image else [])])), backend)
    return record.extraction.pages[0].outcome


def test_bad_text_over_a_scan_is_no_proof_and_two_readings_decide():
    assert read(JUNK, PAGE, Reads(lines=PAGE)) is PageOutcome.cross_checked
    wrong = PAGE.replace("12,5", "12,6")
    assert read(JUNK, wrong, Reads(lines=PAGE)) is PageOutcome.needs_review


@pytest.mark.parametrize("image", [None, FULL])
def test_a_good_text_is_always_the_proof(image):
    """Due letture uguali non bastano contro il testo buono del PDF, anche sopra una scansione."""
    second = Reads(lines=PAGE.replace("12,5", "12,6"))
    wrong = PAGE.replace("12,5", "12,6")
    assert read(PAGE.split("\n\n"), wrong, second, image) is PageOutcome.needs_review
    assert second.calls == 0


@pytest.mark.parametrize("printed,written", [
    ("Area 25mm2 max", "Area 25mm² max"), ("Area 25 mm2 max", "Area 25 mm<sup>2</sup> max"),
    ("Use CO2 only", "Use CO₂ only")])
def test_a_raised_digit_of_a_unit_is_the_same_digit(printed, written):
    assert judge([["D1", "12,55"]], f"| D1 | 12,55 |\n\n{written}", [printed]) is GOOD


@pytest.mark.parametrize("printed,written", [
    ("Area 25mm2 max", "Area 25mm³ max"), ("Load 1052 N/mm", "Load 105² N/mm")])
def test_a_different_power_is_still_told(printed, written):
    assert judge([["D1", "12,55"]], f"| D1 | 12,55 |\n\n{written}", [printed]) is BAD


@pytest.mark.parametrize("rows", [
    [["B1"], ["B2"]], [["B1", "B2", "B3"]], [["B1 (TYP)"], ["B1 (TYP)"]]])
def test_the_letters_of_a_drawing_are_not_a_lost_table(rows):
    written = "> [FIGURE] Figure 2\n> Labels: B1 (TYP), B2, B3"
    assert judge(rows, written, ["B1", "B2"]) is GOOD


@pytest.mark.parametrize("rows", [
    [["B1", "no crack allowed"]], [["B1", "5 mm"]], [["B1", "12,55"]]])
def test_a_row_with_something_more_is_still_lost(rows):
    written = "> [FIGURE] Figure 2\n> Labels: B1, B2, B3, 5 mm, 12,55, 7,25"
    assert judge(rows, written, ["B1 B2", "12,55"]) is BAD


def test_a_letter_the_model_skipped_is_taken_from_the_pdf_text():
    """Solo una sigla, e solo dove c'è un disegno: il testo del PDF la sa, non serve chiederla."""
    written = "> [FIGURE] Figure 2\n> Labels: B1, B2"
    assert judge([["B4"]], written, ["B1 B2"]) is GOOD
    assert judge([["B4"]], "Labels B1, B2", ["B1 B2"]) is BAD    # nessun disegno: è un dato perso


def test_the_name_of_the_engine_left_out_is_not_a_lost_value():
    table = "| D1 | 12,55 |"
    assert judge([["D1", "12,55"]], table, ["EJ200"]) is GOOD
    assert judge([["D1", "12,55"]], table, ["AB200"]) is BAD
