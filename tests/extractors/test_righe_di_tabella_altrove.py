"""Una riga di tabella del PDF i cui dati stanno insieme altrove nella trascrizione non è persa."""

import pytest

from ingestion.extractors.repair_verify import judge_page
from ingestion.models import (
    BBox,
    GlyphHealth,
    PageOutcome,
    PageProfile,
    PageSource,
    PageText,
    StepVersion,
    TableCell,
    TextLine,
)

STEP = StepVersion(name="t", version="1")
GOOD, BAD = PageOutcome.visual, PageOutcome.needs_review


def judge(rows, markdown, lines=()):
    """`rows`: la tabella vista nel PDF; `lines`: il testo fuori dalla tabella."""
    def box(row, col=0):
        return BBox(x0=100 * col, top=20 * row, x1=100 * col + 90, bottom=20 * row + 10)

    proof = PageText(
        page_number=2, source=PageSource.native, reader=STEP, header_footer=[],
        cells=[TableCell(table_index=0, row=r, col=c, text=text, bbox=box(r, c))
               for r, row in enumerate(rows) for c, text in enumerate(row)],
        lines=[TextLine(text=text, bbox=box(50 + i)) for i, text in enumerate(lines)])
    profile = PageProfile(page_number=2, has_text=True, glyph_health=GlyphHealth.ok,
                          image_cover=0.0, vector_text=False, ruled_tables=1, rotation=0,
                          repeated_lines=[])
    return judge_page(2, profile, proof, proof, markdown, step=STEP, model="m",
                      prompt_version="v").result.outcome


@pytest.mark.parametrize("rows,markdown", [
    ([["D1", "12,55"]], "D1 12,55"),                                  # scritta come testo
    ([["D1"], ["F2"]], "> [FIGURE] Fig. A\n> Labels: D1, F2"),        # le scritte di un disegno
    ([["D1", "12,55"], ["", "7,25"]], "| D1 | 12,55<br>7,25 |"),       # una riga che va a capo
])
def test_the_data_of_the_row_are_together(rows, markdown):
    assert judge(rows, markdown) is GOOD


@pytest.mark.parametrize("rows,lines,markdown", [
    ([["D1", "12,55"]], [], "D1\n\n12,55"),                           # il valore non è più di D1
    ([["D1", "12,55"], ["F2", "7,25"]], [], "| D1 | 7,25 |\n| F2 | 12,55 |"),     # scambiati
    ([["D1", "12,55"], ["F2", "7,25"]], [], "| D1 F2 | 7,25 12,55 |"),  # di chi è il valore?
    ([["D1", "12,55"], ["D1", "12,55"]], [], "| D1 | 12,55 |"),       # una delle due manca
    ([["D1", "12,55"]], ["See D1 12,55"], "See D1 12,55"),            # c'è solo il testo intorno
])
def test_a_row_really_lost_or_mixed_is_still_told(rows, lines, markdown):
    assert judge(rows, markdown, lines) is BAD
