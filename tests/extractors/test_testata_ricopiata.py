"""La testata del foglio ricopiata dal modello si toglie: non è un errore e non è un dato."""

import pytest
from fakes import giro
from fixtures.sintetici.pdf.builder import Img, Page, Run, make_pdf

from ingestion import documents
from ingestion.extractors.repair_reader import RepairReader
from ingestion.extractors.repair_verify import judge_page, without_running_header
from ingestion.models import (
    DocType,
    GlyphHealth,
    PageOutcome,
    PageProfile,
    PageSource,
    PageText,
    Program,
    StepVersion,
    TableCell,
    TextLine,
)
from ingestion.readers.pdf import line_key
from ingestion.verify.cross_read import CrossVerdict

HEADER = ["EXPORT RESTRICTED", "AB-CD-123-4567", "SHEET 3/7"]
BODY = ["2.1 Inspect the bore", "Maximum wear 0,05 mm"]
STEP = StepVersion(name="t", version="1")


def layer(lines=BODY, header=HEADER, cells=(), page=3) -> PageText:
    return PageText(
        page_number=page, source=PageSource.native, reader=STEP, header_footer=list(header),
        lines=[TextLine(text=t, bbox=None) for t in lines],
        cells=[TableCell(table_index=0, row=0, col=i, text=t, bbox=None)
               for i, t in enumerate(cells)])


def judge(markdown, proof=None, page=3, repeated=HEADER, **more):
    profile = PageProfile(page_number=page, has_text=True, glyph_health=GlyphHealth.ok,
                          image_cover=0.0, vector_text=False, ruled_tables=0, rotation=0,
                          repeated_lines=[line_key(t) for t in repeated])
    return judge_page(page, profile, proof, proof, markdown, step=STEP, model="m",
                      prompt_version="v", **more)


def text(*lines) -> str:
    return "\n\n".join(lines)


def test_a_copied_header_leaves_the_text_and_the_page_is_good():
    found = judge(text("**EXPORT RESTRICTED**", "# AB-CD-123-4567", "Sheet 3/7", *BODY), layer())
    assert found.result.outcome is PageOutcome.visual and not found.findings
    assert found.markdown == text(*BODY)
    assert [line.text for line in found.result.text.lines] == BODY


def test_one_line_on_the_sheet_and_more_lines_in_the_reading_are_the_same_header():
    proof = layer(header=["AB-CD-123-4567 EXPORT RESTRICTED Sheet 3/7"])
    found = judge(text(*HEADER, *BODY), proof)
    assert found.result.outcome is PageOutcome.visual and found.markdown == text(*BODY)
    wrong = judge(text("SHEET 3/7", *BODY), layer(header=["AB-CD-123-4567 SHEET 3/70"]))
    assert wrong.result.outcome is PageOutcome.needs_review


def test_a_header_printed_in_a_box_is_not_an_error():
    found = judge(text("SHEET 3/7", *BODY), layer(header=[], cells=["SHEET 3/7", "ISSUE A"]),
                  repeated=HEADER)
    assert not [f for f in found.findings if f.kind.value == "header_out_of_place"]


def test_the_first_page_keeps_its_header():
    markdown = text("AB-CD-123-4567", *BODY)
    found = judge(markdown, layer(page=1), page=1)
    assert found.markdown == markdown and found.result.outcome is PageOutcome.visual


@pytest.mark.parametrize("wrong", ["SHEET 8/7", "AB-CD-123-4568"])
def test_a_header_read_wrong_is_still_told(wrong):
    found = judge(text(wrong, *BODY), layer())
    assert found.result.outcome is PageOutcome.needs_review and wrong in found.markdown


def test_wrong_data_are_still_told_beside_a_copied_header():
    found = judge(text(*HEADER, BODY[0], "Maximum wear 0,08 mm"), layer())
    assert found.result.outcome is PageOutcome.needs_review
    assert any("0,08" in f.value for f in found.findings) and found.omitted


@pytest.mark.parametrize("proof", [
    layer(lines=["AB-CD-123-4567", *BODY]),              # nel corpo c'è davvero
    layer(cells=["AB-CD-123-4567", "x"]),                # è in una cella
    layer(header=["7", "3/7"]),                          # troppo corta: può essere un dato
])
def test_a_line_that_can_be_content_stays(proof):
    markdown = text("AB-CD-123-4567", "7", "3/7", *BODY)
    assert without_running_header(3, markdown, proof) == markdown


def test_a_page_made_only_of_its_header_is_not_emptied():
    assert without_running_header(3, text(*HEADER), layer()) == text(*HEADER)


def test_tables_and_drawings_are_not_touched():
    markdown = "| AB-CD-123-4567 | 1 |\n|---|---|\n> AB-CD-123-4567\n" + text(*BODY)
    assert without_running_header(3, markdown, layer()) == text(markdown)


def test_on_a_scan_the_header_written_over_it_is_not_an_error():
    agree, markdown = CrossVerdict(agree=True), text("AB-CD-123-4567", *BODY)
    assert judge(markdown, cross=agree).result.outcome is PageOutcome.needs_review
    found = judge(markdown, cross=agree, stamped=HEADER)
    assert found.result.outcome is PageOutcome.cross_checked
    assert judge(markdown, cross=CrossVerdict(agree=False), stamped=HEADER
                 ).result.outcome is PageOutcome.needs_review


def test_the_text_over_a_scan_reaches_the_check(monkeypatch):
    seen = {}

    def read_pages(self, items):
        seen.update({item.page_number: (item.proof, item.stamped) for item in items})
        return []

    monkeypatch.setattr(RepairReader, "read_pages", read_pages)
    scan = Page(images=[Img(0, 0, 612, 792)], runs=[Run(40, 760, 10, HEADER[1])])
    digital = Page(runs=[Run(40, 700 - 20 * i, 10, f"{BODY[0]} riga {i}") for i in range(5)])
    documents._repair_record(documents.DocumentInput(
        "x/RN_1.pdf", "RN_1.pdf", DocType.RN, Program.ej200, make_pdf([scan, digital])),
        giro.model_backend(giro.Model())())
    assert seen[1] == (None, [HEADER[1]])
    assert seen[2][0] is not None and seen[2][1] == []


@pytest.mark.parametrize(("line", "good"), [
    ("EXPORT RESTRICTED", True), ("SHEET 3/7", True),
    ("SHEET 8/7", False), ("AB-CD-123-4567", True)])
def test_the_header_of_the_other_pages_is_right_when_this_text_lacks_it(line, good):
    """Il testo di questa pagina ha la testata rovinata e un altro modello legge lo stesso: va bene
    solo il numero di un'altra pagina resta un errore."""
    found = judge(text(line, *BODY), layer(header=["EXP0RT RE5TR"]), others=[line])
    assert (found.result.outcome is not PageOutcome.needs_review) is good
