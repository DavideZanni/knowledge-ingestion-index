"""Ogni pagina si analizza una volta sola, e un disegno pieno di linee non blocca il giro."""

import time

import pytest
from fixtures.sintetici.pdf.builder import Page, Run, Seg, make_pdf

from ingestion import documents
from ingestion.models import DocType, GlyphHealth, Program
from ingestion.pipeline import read_pages
from ingestion.readers import pdf
from ingestion.readers.pdf import PdfReader


def grid(lines: int, step: float) -> Page:
    size, marks = lines * step, [40 + i * step for i in range(lines + 1)]
    return Page(runs=[Run(40, 770 - 15 * i, 10, f"testo della pagina, riga {i}") for i in range(4)],
                segs=[*(Seg(x, 40, x, 40 + size) for x in marks),
                      *(Seg(40, y, 40 + size, y) for y in marks)])


def test_a_drawing_full_of_lines_keeps_its_text_without_searching_tables(caplog):
    data = make_pdf([grid(120, 4)])
    started = time.monotonic()
    page = read_pages(PdfReader(), data)[0]
    assert time.monotonic() - started < 10
    assert len(page.text.lines) == 4 and not page.text.cells
    assert "too many lines" in caplog.text


def test_a_real_table_is_still_searched(monkeypatch):
    searched = []
    real = pdf._find_tables
    monkeypatch.setattr(pdf, "_find_tables",
                        lambda page, n: searched.append(n) or real(page, n))
    data = make_pdf([grid(20, 20), Page(runs=[Run(40, 700 - 20 * i, 10, "solo testo, niente")
                                                for i in range(5)]), grid(10, 30)])
    profiles = PdfReader().open(data).analyze_pages()
    assert [p.ruled_tables for p in profiles] == [1, 0, 1]
    searched.clear()
    read_pages(PdfReader(), data)
    assert searched == [1, 3]  # una volta per pagina, e mai senza linee


def logo() -> list[Seg]:
    """Trattini di 2 punti fitti fitti, accanto alla tabella: come un logo o un timbro disegnato."""
    return [*(Seg(460 + 2 * i, 470, 460 + 2 * i, 472) for i in range(65)),
            *(Seg(470, 460 + 2 * i, 472, 460 + 2 * i) for i in range(160))]


def test_a_table_beside_a_logo_full_of_small_strokes_is_still_read(caplog):
    page = grid(10, 40)
    page.segs.extend(logo())
    page.runs.append(Run(50, 50, 10, "A9-11"))
    read = read_pages(PdfReader(), make_pdf([page]))[0]
    assert "too many lines" not in caplog.text
    assert "A9-11" in [cell.text for cell in read.text.cells]


def test_counting_the_lines_of_a_dense_drawing_stops_early(monkeypatch, caplog):
    monkeypatch.setattr(pdf, "MAX_LINE_PAIRS", 50)
    monkeypatch.setattr(pdf, "edges_to_intersections", lambda _lines: pytest.fail("contati"))
    assert not read_pages(PdfReader(), make_pdf([grid(10, 40)]))[0].text.cells
    assert "too many lines" in caplog.text


def test_the_document_is_not_read_again_for_its_markdown(monkeypatch):
    data = make_pdf([Page(runs=[Run(40, 700 - 20 * i, 10, f"TASK 72-00-0{i + 1}-100-801 testo")
                                for i in range(5)])])
    opened = []
    real = PdfReader.open
    monkeypatch.setattr(PdfReader, "open",
                        lambda self, data: opened.append(1) or real(self, data))
    made = documents.build_artifacts(documents.DocumentInput(
        "x/RM_1.pdf", "RM_1.pdf", DocType.RM, Program.civil, data))
    assert opened == [1] and "TASK 72-00-01-100-801" in str(made.markdown)


class Letters:
    """Livello testo finto: una lettera matematica vale due posti, come in PDFium."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.asked: list[int] = []

    def get_text_range(self) -> str:
        return self.text

    def get_charbox(self, index: int):
        self.asked.append(index)
        return index * 10, 10, index * 10 + 8, 20

    def close(self) -> None:
        pass


def test_letters_after_a_special_one_keep_their_place(monkeypatch):
    session = PdfReader().open(make_pdf([Page(runs=[Run(40, 700, 10, "x")])]))
    letters = Letters("a\U0001d434 bc")

    class FakePage:
        def get_textpage(self):
            return letters

        def get_mediabox(self):
            return 0, 0, 600, 800

        def get_rotation(self):
            return 0

    monkeypatch.setattr(session, "_doc", [FakePage()])
    assert "".join(c.text for c in session._chars(1)) == "a\U0001d434 bc"
    assert letters.asked == [0, 1, 4, 5]


@pytest.mark.parametrize("broken", ["_page_words", "_cells"])
def test_a_page_that_cannot_be_read_still_has_its_profile(monkeypatch, broken):
    def fail(*_args):
        raise ValueError

    data = make_pdf([grid(10, 30)])
    monkeypatch.setattr(pdf, broken, fail)
    session = PdfReader().open(data)
    profile = session.analyze_pages()[0]
    assert profile.ruled_tables == 1 and profile.glyph_health is GlyphHealth.ok
    if broken == "_cells":
        assert read_pages(PdfReader(), data)[0].text is None
