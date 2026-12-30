"""Le pagine semplici di RN e RI si prendono dal testo del PDF: il modello legge solo le altre."""

import pytest
from fakes import giro
from fixtures.sintetici.pdf.builder import Img, Page, Rect, Run, Seg, make_pdf

from ingestion import batch, documents
from ingestion.extractors.repair_native import NATIVE_VERSION
from ingestion.llm import ModelSettings
from ingestion.models import DocType, PageOutcome, Program
from ingestion.readers.pdf import PdfSession
from ingestion.trial_run import try_documents

BODY = ["Blend the edge and check that the surface is free from any mark",
        "Record the value 12.5 mm in the sheet of the work order"]
COVER = Page(runs=[Run(50, 600 - 14 * i, 10, f"RN-1500 cover page of the document, line {i}")
                   for i in range(4)])


def page(*extra: Run, segs=(), images=(), rects=(), lines=BODY) -> Page:
    return Page(runs=[*(Run(50, 600 - 14 * i, 10, line) for i, line in enumerate(lines)), *extra],
                segs=list(segs), images=list(images), rects=list(rects))


def grid(rows: list[list[str]], top: float = 500, wide: float = 120) -> dict:
    """Una tabella con tutti i bordi."""
    right, bottom = 50 + wide * len(rows[0]), top - 20 * len(rows)
    return {"extra": [Run(55 + wide * c, top - 14 - 20 * r, 10, value)
                      for r, row in enumerate(rows) for c, value in enumerate(row)],
            "segs": [*(Seg(50, top - 20 * r, right, top - 20 * r) for r in range(len(rows) + 1)),
                     *(Seg(50 + wide * c, bottom, 50 + wide * c, top)
                       for c in range(len(rows[0]) + 1))]}


def drawing(*labels: Run) -> dict:
    return {"extra": labels, "segs": [Seg(150 + 15 * i, 300, 170 + 15 * i, 400)
                                      for i in range(10)]}


def look(made: Page):
    with PdfSession(make_pdf([COVER, made])) as session:
        item = documents.repair_items(session)[1]
        return documents.page_from_pdf(
            item, lambda what, *args: getattr(session, what)(*args))


def test_a_simple_page_is_copied_exactly():
    report, why = look(page())
    assert why == "" and report.markdown == "\n".join(BODY)
    assert report.result.outcome is PageOutcome.native and report.meta is None


def test_a_table_with_borders_keeps_its_rows_and_columns():
    made = grid([["Zone", "Limit"], ["A", "12.500"], ["B", "13.125"]])
    report, _why = look(page(*made["extra"], segs=made["segs"]))
    assert report.markdown.endswith(
        "| Zone | Limit |\n|---|---|\n| A | 12.500 |\n| B | 13.125 |")


def test_a_numbered_title_in_capitals_is_a_title():
    report, _why = look(page(lines=["3.1 BLENDING OF THE EDGE", *BODY]))
    assert report.markdown.startswith("### 3.1 BLENDING OF THE EDGE\n\nBlend the edge")


def test_the_bullets_of_a_list_become_a_list():
    report, _why = look(page(Run(50, 500, 10, "•"), Run(70, 500, 10, "Clean the part"),
                             Run(50, 480, 10, "• Dry it with air")))
    assert report.markdown.endswith("\n\n- Clean the part\n\n- Dry it with air")


def test_a_box_around_a_note_is_not_a_table():
    box = [Seg(45, 480, 400, 480), Seg(45, 510, 400, 510), Seg(45, 480, 45, 510),
           Seg(400, 480, 400, 510)]
    report, _why = look(page(Run(50, 492, 10, "WARNING: DO NOT EXCEED 120 DEGREES"), segs=box))
    assert report.markdown.endswith("\n\nWARNING: DO NOT EXCEED 120 DEGREES")


def test_a_drawing_with_its_caption_keeps_the_labels_apart():
    made = drawing(Run(200, 350, 8, "R 3.2"), Run(170, 280, 10, "Figure 2 - Zone A"))
    report, _why = look(page(*made["extra"], segs=made["segs"]))
    assert report.markdown.endswith("\n\n> [FIGURE] Figure 2 - Zone A\n> Labels: R 3.2")


def test_a_sentence_that_starts_with_figure_is_not_a_caption():
    made = drawing(Run(50, 280, 10, "Figure 2 shows where to blend the edge."))
    assert look(page(*made["extra"], segs=made["segs"])) == (None, "figure_without_caption")
    wrapped = drawing(Run(50, 294, 10, "Blend the zone that you can see in the"),
                      Run(50, 280, 10, "Figure 2 and in the list of the zones"))
    assert look(page(*wrapped["extra"], segs=wrapped["segs"])) == (None, "figure_without_caption")


BORDERLESS = [Run(50 + 150 * c, 500 - 14 * r, 10, value)
              for r, row in enumerate([["Zone", "Limit"], ["A", "12.500"], ["B", "13.125"]])
              for c, value in enumerate(row)]
TWO_IN_A_ROW = grid([["Zone", "Limit"], ["", ""]])


@pytest.mark.parametrize(("why", "made"), [
    ("columns", page(*BORDERLESS)),
    ("raised_text", page(Run(50, 500, 10, "Area 25 mm"), Run(103, 504, 6, "2"))),
    ("struck_text", page(Run(50, 500, 10, "Diameter 12.500"), segs=[Seg(50, 503, 125, 503)])),
    ("symbols", page(segs=[Seg(300, 500, 320, 515), Seg(320, 515, 330, 495)])),
    ("symbols", page(images=[Img(300, 500, 12, 12)])),
    ("free_rules", page(segs=[Seg(50, 500 - 20 * i, 400, 500 - 20 * i) for i in range(3)])),
    ("overlapping_lines", page(Run(50, 500, 10, "One line of text"),
                               Run(50, 495, 10, "Another line on it"))),
    ("figure_without_caption", page(images=[Img(100, 250, 300, 150)])),
    ("figure_without_caption", page(segs=drawing()["segs"])),
    ("hidden_text", page(Run(105, 505, 10, "Covered"), rects=[Rect(100, 500, 80, 20, (0, 0, 0))])),
    ("unread_marks", page(rects=[Rect(300, 480, 60, 30, (0, 0, 0))])),
    ("part_numbers", page(Run(50, 500, 10, "Applicable to the parts of the list"))),
    ("columns_in_cell", page(*TWO_IN_A_ROW["extra"], Run(55, 466, 10, "A"),
                             Run(90, 466, 10, "9"), Run(140, 466, 10, "7"),
                             segs=TWO_IN_A_ROW["segs"])),
    ("no_text", Page(images=[Img(0, 0, 612, 792)])),
])
def test_everything_that_can_mislead_goes_to_the_model(why, made):
    report, found = look(made)
    assert report is None and found == why


def record(model: giro.Model, pages: list[Page], **changes):
    backend = documents.ModelBackend(model, ModelSettings(model_id=giro.MODEL), dpi=20, **changes)
    made, _reasons = documents._repair_record(documents.DocumentInput(
        key=f"{giro.RN_FOLDER}RN_1.pdf", name="RN_1.pdf", doc_type=DocType.RN,
        program=Program.ej200, data=make_pdf(pages)), backend)
    return made


def test_the_model_reads_only_the_cover_and_the_hard_pages():
    model = giro.Model()
    three, four = (["Limits of page three", *BODY], ["Text", "of page four", *BODY])
    pages = [COVER, page(), page(*BORDERLESS, lines=three), page(lines=four)]
    made = record(model, pages, pdf_first=True)
    assert model.calls == 2
    outcomes = [p.outcome for p in made.extraction.pages]
    assert [o is PageOutcome.native for o in outcomes] == [False, True, False, True]
    assert made.extraction.document_code == "RN-1500"
    assert made.extraction.page_markdown[2] == "\n".join(BODY)
    assert made.extraction.model == giro.MODEL and made.extraction.prompt_version


def test_without_the_switch_every_page_goes_to_the_model():
    model = giro.Model()
    record(model, [COVER, page(), page()])
    assert model.calls == 3


ENV = {"INGESTION_SOURCE_PREFIXES": ",".join(batch.EJ200_FOLDERS), "INGESTION_MODEL_ID": giro.MODEL,
       "INGESTION_CROSS_MODEL_ID": giro.MODEL, "INGESTION_MODEL_REGION": "eu-south-1"}


def test_the_switch_changes_only_the_tag_of_rn_and_ri():
    env = {**ENV, "INGESTION_FIGURES": "0"}
    off = batch.RunConfig.from_env(Program.ej200, {**env, "INGESTION_PDF_FIRST": "0"})
    on = batch.RunConfig.from_env(Program.ej200, env)
    before, after = batch.model_tags(off), batch.model_tags(on)
    assert not off.pdf_first and on.pdf_first
    changed = {kind for kind in before if before[kind] != after[kind]}
    assert changed == {DocType.RN, DocType.RI}
    assert after[DocType.RN] == f"{before[DocType.RN]}+{NATIVE_VERSION}"
    with pytest.raises(batch.RunConfigError, match="INGESTION_PDF_FIRST"):
        batch.RunConfig.from_env(Program.ej200, {**ENV, "INGESTION_PDF_FIRST": "si"})


def test_the_preview_of_a_trial_says_who_would_read_and_asks_nothing():
    model, store = giro.Model(), giro.Store()
    source = giro.Source({f"{giro.RN_FOLDER}RN_1.pdf": make_pdf(
        [COVER, page(), page(*BORDERLESS, lines=["Limits of page three", *BODY])])})
    config = giro.ej200_config(pdf_first=True)
    factory = giro.factory(source, store, giro.model_backend(model))
    said = try_documents(config, factory, name=None, limit=5, confirmed=False).summary()
    assert said["readers"] == {"cover": 1, "pdf": 1, "columns": 1} and model.calls == 0
    assert not store.objects


def test_a_trial_counts_the_pages_taken_from_the_pdf():
    model, store = giro.Model(), giro.Store()
    source = giro.Source({f"{giro.RN_FOLDER}RN_1.pdf": make_pdf([COVER, page()])})
    config = giro.ej200_config(pdf_first=True)

    def backend():
        return documents.ModelBackend(model, ModelSettings(model_id=giro.MODEL), dpi=20,
                                      pdf_first=True)

    said = try_documents(config, giro.factory(source, store, backend), name=None, limit=5,
                         confirmed=True).summary()
    assert (said["kinds"]["RN"]["pages_now"], said["kinds"]["RN"]["from_pdf"]) == (2, 1)
    assert model.calls == 1
