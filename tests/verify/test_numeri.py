"""Un numero sbagliato si vede sempre; lo stesso numero scritto in un altro modo va bene."""

import pytest
from fixtures.sintetici.pdf.builder import Page, Run, Seg, make_pdf

from ingestion.extractors.repair_verify import judge_page, page_frame
from ingestion.models import (
    GlyphHealth,
    PageOutcome,
    PageProfile,
    PageSource,
    PageText,
    StepVersion,
    TextLine,
)
from ingestion.readers.pdf import PdfReader
from ingestion.verify.cross_read import compare
from ingestion.verify.numbers import plain_numbers

STEP = StepVersion(name="prova", version="0")


def passes(printed: list[str], markdown: str) -> bool:
    proof = PageText(page_number=1, source=PageSource.native, reader=STEP,
                     lines=[TextLine(text=t, bbox=None) for t in printed])
    profile = PageProfile(page_number=1, has_text=True, glyph_health=GlyphHealth.ok, image_cover=0,
                          vector_text=False, ruled_tables=0, rotation=0, repeated_lines=[])
    return judge_page(1, profile, proof, proof, markdown, step=STEP, model="m",
                      prompt_version="v").result.outcome is PageOutcome.visual


@pytest.mark.parametrize(("printed", "written"), [
    ("Fillet R0.5 min", "Fillet R0.8 min"), ("Thread M1.5", "Thread M1.6"),
    ("Max length 12 mm", "Max length 15 mm"), ("Chamfer 45°", "Chamfer 40°"),
    ("Max .020 in", "Max .030 in"), ("Blend 0.5-0.8 mm", "Blend 0.5-0.9 mm"),
    ("Bore Ø12.5 mm", "Bore Ø12.6 mm"), ("Bore 12.5 +0.1/-0.2", "Bore 12.5 +0.1/-0.3"),
    ("Depth 0.5 and bore 10.5", "Depth and bore 10.5")])
def test_a_wrong_number_is_seen(printed, written):
    assert not passes([printed], written)


@pytest.mark.parametrize(("printed", "written"), [
    ("Blend 0.5-0.8 mm", "Blend 0.5 - 0.8 mm"), ("Blend 0.5 - 0.8 mm", "Blend 0.5–0.8 mm"),
    ("Bore 12.5 +0.1/-0.2 mm", "Bore 12.5 +0.1 / -0.2 mm"), ("Bore Ø12.5 mm", "Bore Ø 12.5 mm"),
    ("Bore ø12.5 mm", "Bore Ø12.5 mm"), ("Fillet R0.5 min", "Fillet R 0.5 min"),
    ("Depth <=0.5 mm", "Depth ≤ 0.5 mm"), ("Max .020 in", "Max 0.020 in"),
    ("Chamfer 1.2x45°", "Chamfer 1.2 x 45°"), ("Max length 12mm", "Max length 12 mm"),
    ("Max length 12 mm", "Max length (mm): 12")])
def test_the_same_number_written_in_another_way_is_fine(printed, written):
    assert passes([printed], written)


@pytest.mark.parametrize("text", [
    "TASK 72-00-01-200-801", "RN-EJ-000-0001-01", "12/10/2030", "12.10.2030", "3.1.2 Title",
    "SHEET 1/2", "AB12-3.4", "10-32 UNF-3A", "2-3 mm", "senza numeri", ""])
def test_codes_dates_and_whole_numbers_do_not_change(text):
    assert plain_numbers(text) == text


def test_a_table_that_continues_from_the_page_before():
    assert passes(["A1 dent 0.5"], "(continued) Limits Table 4.2\n\nA1 dent 0.5")


def table() -> Page:
    """Colonna Limit con una cella unita su tre righe."""
    runs = [Run(60, 705, 10, "Item"), Run(210, 705, 10, "Limit"), Run(60, 685, 10, "Dent"),
            Run(60, 665, 10, "Nick"), Run(60, 645, 10, "Scratch"), Run(210, 665, 10, "0.5")]
    segs = [Seg(x, 640, x, 720) for x in (50, 200, 300)]
    segs += [Seg(50, y, 300, y) for y in (720, 700, 640)]
    segs += [Seg(50, y, 200, y) for y in (680, 660)]
    return Page(runs=runs, segs=segs)


def judge_table(rows: str):
    with PdfReader().open(make_pdf([table()])) as session:
        [profile] = session.analyze_pages()
        layer = session.read_native(1)
    assert len([c for c in layer.cells if c.text == "0.5"]) == 1
    return judge_page(1, profile, layer, layer, f"| Item | Limit |\n|---|---|\n{rows}", step=STEP,
                      model="m", prompt_version="v")


def test_a_merged_cell_may_be_written_on_every_row_it_covers():
    judged = judge_table("| Dent | 0.5 |\n| Nick | 0.5 |\n| Scratch | 0.5 |")
    assert not judged.findings and not judged.omitted


def test_a_merged_cell_does_not_cover_more_rows_than_it_has():
    judged = judge_table("| Dent | 0.5 |\n| Nick | 0.5 |\n| Scratch | 0.5 |\n| Burn | 0.5 |")
    assert [f.value for f in judged.findings] == ["0.5"]


@pytest.mark.parametrize(("pages", "height"), [(2, 712), (6, 655)])
def test_the_date_of_the_header_is_not_a_skipped_number(pages, height):
    data = make_pdf([Page(runs=[Run(60, height, 9, "Issue 02 Date 12/10/2030"), *(
        Run(60, 560 - 14 * i, 9, f"Blend row {'abcdef'[i]} area to 0.{p}{i + 1} mm maximum")
        for i in range(6))]) for p in range(1, pages + 1)])
    with PdfReader().open(data) as session:
        found = [(p, session.read_native(p.page_number)) for p in session.analyze_pages()]
    frame = page_frame([layer for _profile, layer in found])
    for profile, layer in found:
        rows = [ln.text for ln in layer.lines if ln.text.startswith("Blend")]
        for kept, omitted in ((rows, []), (rows[1:], [f"0.{profile.page_number}1"])):
            judged = judge_page(profile.page_number, profile, layer, layer, "\n\n".join(kept),
                                step=STEP, model="m", prompt_version="v", frame=frame)
            assert judged.omitted == omitted


def test_two_readings_of_a_scan_disagree_on_a_different_measure():
    page = ("Max length {} on the outer face of the vane, fillet {} on the edge. Inspect every "
            "blade with care and write each damage found in the report before the assembly.")
    first = page.format("12 mm", "R0.5")
    assert compare(first, page.format("12mm", "R 0.5")).agree
    assert not compare(first, page.format("15 mm", "R0.5")).agree
    assert not compare(first, page.format("12 mm", "R0.8")).agree
