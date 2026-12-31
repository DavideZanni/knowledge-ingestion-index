"""Una pagina che resta in dubbio dice quali dati guardare; una buona non dice niente."""

from extractors.test_rilettura_dei_dubbi import BETTER, Reads
from extractors.test_secondo_sguardo import SHEET, TRUE, Looks
from fakes import giro
from fixtures.sintetici.pdf.builder import Img, Page, Run, make_pdf

from ingestion import documents
from ingestion.llm import ModelSettings
from ingestion.models import DocType, PageOutcome, Program


def page_of(sheet):
    settings = ModelSettings(model_id=giro.MODEL)
    backend = documents.ModelBackend(
        Looks(TRUE.replace("0,20", "0,90")), settings, dpi=20,
        cross_client=Reads(lines=TRUE.replace("0,20", "0,29")), cross_settings=settings,
        third_client=Looks(TRUE.replace("0,20", "0,70"), sheet=sheet),
        third_settings=ModelSettings(model_id=BETTER))
    record, _reasons = documents._repair_record(documents.DocumentInput(
        "x/RN_1.pdf", "RN_1.pdf", DocType.RN, Program.ej200,
        make_pdf([Page(images=[Img(0, 0, 612, 792)])])), backend)
    return record.extraction.pages[0], record.extraction.page_markdown[1]


def test_the_values_left_are_named_only_in_the_json():
    page, text = page_of([line.replace("0,20", "0,26") for line in SHEET])
    assert page.outcome is PageOutcome.needs_review
    assert "non confermato: 0,70" in " ".join(page.in_doubt) and "in_doubt" in page.model_dump()
    assert "non confermato" not in text


def test_a_good_page_is_written_as_always():
    page, _text = page_of(SHEET)
    assert page.outcome is not PageOutcome.needs_review and "in_doubt" not in page.model_dump()


def test_sotto_una_fotografia_si_dice_il_dubbio_vero_e_non_le_scritte_rovinate() -> None:
    junk = ["7A9B1 x1y2 3-c4", "K9 44/2a 8b-77", "9ZZ81 q3-5"]
    runs = [Run(40, 700 - 20 * i, 10, line) for i, line in enumerate([*SHEET, *junk])]
    settings = ModelSettings(model_id="eu.anthropic.primo")
    record, _reasons = documents._repair_record(
        documents.DocumentInput("x/RN_1.pdf", "RN_1.pdf", DocType.RN, Program.ej200, make_pdf(
            [Page(runs=runs, images=[Img(0, 0, 612, 792)])])),
        documents.ModelBackend(
            Looks(TRUE.replace("AB12345", "AB12845"), sheet=["-"]), settings, dpi=20,
            third_client=Looks(TRUE, sheet=["-"]),
            third_settings=ModelSettings(model_id="eu.anthropic.altro")))
    page = record.extraction.pages[0]
    assert page.outcome is PageOutcome.needs_review
    assert page.in_doubt and all("AB12" in doubt for doubt in page.in_doubt)
