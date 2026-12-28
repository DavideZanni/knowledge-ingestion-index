"""Una foto in fondo non fa leggere tutta la RDR come una scansione. Testi inventati."""

import pytest
from fakes import giro
from fixtures.sintetici.pdf.builder import Img, Page, Run, make_pdf

from ingestion.documents import DocumentInput, ModelBackend, build_artifacts
from ingestion.llm import ModelImage, ModelResult, ModelSettings, ModelUsage
from ingestion.models import DocType, PageOutcome, Program, RecordStatus
from ingestion.verify.cross_read import CrossPageOutput

TITLE = "Decision of approval nominee"
CAPTION = "Photo of the damaged area with the depth 0.35 mm"


class Model:
    """Risponde alle tre domande: campi della RDR, pagina letta dall'immagine, seconda lettura."""

    def __init__(self, photo: str = CAPTION, second: str = CAPTION) -> None:
        self.photo, self.second = photo, second
        self.asked: list[tuple[str, int]] = []

    def call_json(self, request, schema):
        images = sum(isinstance(b, ModelImage) for b in request.messages[0].blocks)
        if schema is CrossPageOutput:
            kind, value = "second", schema(lines=[self.second])
        elif "rdr_no" in schema.model_fields:
            kind = "fields"
            value = schema(**{**dict.fromkeys(schema.model_fields),
                              "rdr_no": "EJ9901R-01", "submission_no": "S99/00001",
                              "decision_start_anchor": "The part is approved",
                              "decision_end_anchor": "check of area three"})
        else:
            kind = "page"
            value = schema(lines=[self.photo], tables=[], header_footer=[], deleted_text=[])
        self.asked.append((kind, images))
        return ModelResult(value=value, usage=ModelUsage(input_tokens=1, output_tokens=1, calls=1))


def text_page(*rows: str) -> Page:
    return Page(runs=[Run(40, 740 - 20 * i, 10, row) for i, row in enumerate(rows)])


def read(model: Model, *, photo: bool = True, counter: str = "1 of 1"):
    pages = [
        text_page(*(f"The damage on the part is on row {i} of the sheet" for i in range(6))),
        Page(runs=[Run(40, 740, 10, f"{TITLE} {counter}"),
                   *(Run(40, 700 - 20 * i, 10, row) for i, row in enumerate([
                       "RDR No. EJ9901R-01 Submission No. S99/00001",
                       "The part is approved as is after the", "check of area three"]))])]
    if photo:
        pages.append(Page(images=[Img(40, 100, 520, 600)]))
    settings = ModelSettings(model_id=giro.MODEL)
    backend = ModelBackend(model, settings, dpi=20, rdr_text_only=True, cross_client=model,
                           cross_settings=settings)
    return build_artifacts(DocumentInput("x/RDR.pdf", "RDR.pdf", DocType.RDR, Program.ej200,
                                         make_pdf(pages)), backend)


def test_only_the_photo_goes_to_the_model_as_an_image():
    alone, with_photo = Model(), Model()
    first = read(alone, photo=False).record
    made = read(with_photo).record
    assert alone.asked == [("fields", 0)]
    assert sorted(with_photo.asked) == [("fields", 0), ("page", 1), ("second", 1)]
    assert made.extraction.decision_text == first.extraction.decision_text is not None
    assert made.status is first.status is RecordStatus.ok
    assert [p.outcome for p in made.extraction.pages] == [
        PageOutcome.native, PageOutcome.native, PageOutcome.cross_checked]


def test_two_different_readings_of_the_photo_go_to_a_person():
    made = read(Model(second=CAPTION.replace("0.35", "0.85"))).record
    assert made.status is RecordStatus.needs_review
    assert made.extraction.rdr_no == "EJ9901R-01"


@pytest.mark.parametrize(("photo", "counter"), [
    (f"{TITLE} 2 of 2", "1 of 1"), (CAPTION, "1 of 2")])
def test_a_decision_page_in_the_photos_is_read_as_a_scan(photo, counter):
    model = Model(photo=photo, second=photo)
    made = read(model, counter=counter).record
    kinds = [kind for kind, _images in model.asked]
    assert kinds.count("page") == 1  # la foto si chiede una volta sola
    assert next(images for kind, images in model.asked if kind == "fields") > 0
    assert len(made.extraction.pages) == 3
