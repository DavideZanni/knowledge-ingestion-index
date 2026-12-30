"""Una RDR non resta indietro per una virgola o per una foto che il primo modello non legge."""

import threading

import pytest
from extractors.test_rdr_con_foto import CAPTION, Model, text_page
from fakes import giro
from fixtures.sintetici.pdf.builder import Img, Page

from ingestion.documents import DocumentInput, ModelBackend, build_artifacts
from ingestion.extractors.rdr import slice_decision
from ingestion.llm import ModelPermanentError, ModelSettings
from ingestion.models import DocType, PageOutcome, Program, RecordStatus
from ingestion.pages import remembered, together

SECTION = "Intro.\nThe part, once checked, is ap-\nproved as is after the\ncheck of area 3.\nEnd"


@pytest.mark.parametrize("start,end,found", [
    ("The part once checked is approved", "check of area 3", True),
    ("The part, once checked", "after the check of area3.", True),
    ("The part is refused", "check of area 3", False),
    ("after the check of area", "The part once checked", False)])
def test_the_decision_is_found_without_its_commas(start, end, found):
    cut = slice_decision(SECTION, start, end)
    assert (cut is not None) is found
    assert not found or cut.startswith("The part, once") and "area 3" in cut


class Answers(Model):
    """Come `Model`, con le ancore date e, se si vuole, senza leggere le foto."""

    def __init__(self, start="The part is approved", blind=False, **more) -> None:
        super().__init__(**more)
        self.start, self.blind = start, blind

    def call_json(self, request, schema):
        if self.blind and "tables" in schema.model_fields:
            self.asked.append(("page", 1))
            raise ModelPermanentError("max_tokens", 1)
        made = super().call_json(request, schema)
        if "decision_start_anchor" in schema.model_fields:
            made = type(made)(usage=made.usage, value=made.value.model_copy(
                update={"decision_start_anchor": self.start}))
        return made


def read(first, better, photo=False, second=None):
    pages = [text_page(*(f"The damage on the part is on row {i} of the sheet" for i in range(6))),
             text_page("Decision of approval nominee 1 of 1",
                       "RDR No. EJ9901R-01 Submission No. S99/00001",
                       "The part is approved as is after the", "check of area three")]
    if photo:
        pages.append(Page(images=[Img(40, 100, 520, 600)]))
    settings, other = (ModelSettings(model_id=m) for m in (giro.MODEL, "eu.anthropic.altro"))
    from fixtures.sintetici.pdf.builder import make_pdf
    return build_artifacts(DocumentInput(
        "x/RDR.pdf", "RDR.pdf", DocType.RDR, Program.ej200, make_pdf(pages)), ModelBackend(
            first, settings, dpi=20, rdr_text_only=True, cross_client=second or first,
            cross_settings=settings, third_client=better, third_settings=better and other)).record


def test_the_better_model_finds_the_decision_the_first_one_quotes_badly():
    first, better = Answers(start="Something never written there"), Answers()
    assert read(first, None).status is RecordStatus.needs_review
    made = read(first, better)
    assert made.status is RecordStatus.ok and "approved as is" in made.extraction.decision_text
    assert better.asked == [("fields", 0)]
    assert read(Answers(), better) and len(better.asked) == 1     # se si trova, non si chiede


def test_a_photo_the_first_model_cannot_read_is_read_by_the_better_one():
    made = read(Answers(blind=True), Answers(), photo=True, second=Answers())
    assert made.status is RecordStatus.ok
    assert made.extraction.pages[2].outcome is PageOutcome.cross_checked


def test_two_readings_of_a_photo_still_different_go_to_a_person():
    other = CAPTION.replace("0.35", "0.85")
    made = read(Answers(), Answers(photo=CAPTION.replace("0.35", "0.55")), photo=True,
                second=Answers(second=other))
    assert made.status is RecordStatus.needs_review


def test_a_page_is_drawn_once_even_by_two_readings_together():
    drawn: list[tuple] = []
    ready = threading.Barrier(2)

    def draw(what: str, number: int) -> int:
        drawn.append((what, number))
        return number

    pages = remembered(draw, 2, {"png"})

    def ask() -> int:
        ready.wait(5)
        return pages("png", 1)

    other = together(ask)
    assert ask() == other() == 1 and drawn == [("png", 1)]
    assert [pages("text", 1), pages("text", 1)] == [1, 1] and drawn.count(("text", 1)) == 2
    for number in (2, 3, 1):     # ne ricorda due: la prima è uscita
        pages("png", number)
    assert drawn.count(("png", 1)) == 2
