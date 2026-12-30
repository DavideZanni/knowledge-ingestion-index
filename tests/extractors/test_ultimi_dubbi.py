"""Le pagine rimaste da guardare nella prova da 60: quelle giuste passano, le altre no."""

import re

import pytest
from extractors.test_rilettura_dei_dubbi import Reads
from extractors.test_secondo_sguardo import SHEET, TRUE, Looks, read, wrong
from extractors.test_testata_ricopiata import BODY, judge, layer, text
from fixtures.sintetici.pdf.builder import Img, Page, Run, make_pdf

from ingestion import documents
from ingestion.extractors.repair_verify import _dates_as_printed, value_key
from ingestion.llm import ModelSettings
from ingestion.models import DocType, PageOutcome, Program
from ingestion.verify.cross_read import CrossPageOutput


class Zoomed(Looks):
    """Sbaglia il numero finché il riquadro non è diviso in quattro."""

    def answers(self, question):
        small = len(self.questions) >= 2 + (self.sheet is not SHEET)
        sheet, self.sheet = self.sheet, SHEET if small else self.sheet
        yield from super().answers(question)
        self.sheet = sheet


def test_the_last_look_is_on_the_enlarged_view():
    """I due non sono d'accordo nemmeno la seconda volta: si guarda lo stesso posto ingrandito."""
    other = [line.replace("0,20", "0,26") for line in SHEET]
    first, better = Looks(wrong("0,90")), Zoomed(wrong("0,70"), sheet=other)
    better.questions.append("")   # la sua seconda domanda è già quella ingrandita
    good, page = read(first, Reads(lines=wrong("0,29")), better)
    assert good and "over 0,20 mm" in page


def judged(line: str, pages: int):
    found = judge(text(line, *BODY), layer(header=["EXP0RT RE5TR"]), pages=pages)
    return found.result.outcome is not PageOutcome.needs_review


def test_the_number_of_this_page_is_always_right():
    assert judged("SHEET 3/7", 7) and judged("SHEET 3 OF 7", 7)
    assert not judged("SHEET 3/9", 7) and not judged("SHEET 4/7", 7)


def test_a_row_that_does_not_match_is_good_only_if_every_value_was_seen_in_its_place():
    written = text("| 12,55 | D1 |\n|---|---|\n| 7,25 | D2 |", *BODY)
    proof = layer([*BODY, "D1", "D2"], cells=["12,55", "7,25"])
    assert judge(written, proof).result.outcome is PageOutcome.needs_review
    assert judge(written, proof, confirmed={"12,55"}).result.outcome is PageOutcome.needs_review
    seen = {value_key(value) for value in ("12,55", "7,25")}
    assert judge(written, proof, confirmed=seen).result.outcome is not PageOutcome.needs_review


def test_a_list_closed_too_late_is_not_text_of_the_page():
    broken = CrossPageOutput.model_validate({
        "lines": ["Bore 12,5 mm", 'last line."],"SHEET 8/8', "AB-1"], "header_footer": None})
    assert broken.lines == ["Bore 12,5 mm", "last line."]
    assert broken.header_footer == ["SHEET 8/8", "AB-1"]
    fine = {"lines": ['Use "A", then "B"'], "header_footer": ["x"]}
    assert CrossPageOutput.model_validate(fine).lines == fine["lines"]


def under_a_photo(sheet, first, better):
    """Il foglio è una fotografia, e il testo sotto l'ha scritto un programma."""
    runs = [Run(40, 700 - 20 * i, 10, line) for i, line in enumerate(sheet)]
    settings = ModelSettings(model_id="eu.anthropic.primo")
    made = documents.ModelBackend(
        first, settings, dpi=20, third_client=better,
        third_settings=ModelSettings(model_id="eu.anthropic.altro"))
    record, _reasons = documents._repair_record(documents.DocumentInput(
        "x/RN_1.pdf", "RN_1.pdf", DocType.RN, Program.ej200,
        make_pdf([Page(runs=runs, images=[Img(0, 0, 612, 792)])])), made)
    return record.extraction.pages[0].outcome is not PageOutcome.needs_review


def test_a_wrong_letter_of_the_recognised_text_does_not_stop_the_page():
    recognised = [*SHEET[:3], "Code AB1Z345 on the plate"]
    assert under_a_photo(recognised, Looks(TRUE), Looks(TRUE))
    # I due modelli leggono cose diverse: non decide nessuno.
    assert not under_a_photo(recognised, Looks(TRUE.replace("AB12345", "AB12845"), sheet=["-"]),
                             Looks(TRUE, sheet=["-"]))


@pytest.mark.parametrize("found,date", [("12/03/199 ", "12/03/1999"), ("14/12/200 ", "14/12/2001")])
def test_a_date_without_its_last_digit_is_the_one_two_models_saw(found, date):

    fixed = _dates_as_printed(layer([f"Issued {found}by us"]), {date})
    assert re.search(date, " ".join(line.text for line in fixed.lines))
    other = _dates_as_printed(layer([f"Issued {found}by us"]), {"15/11/1987"})
    assert "1987" not in " ".join(line.text for line in other.lines)
