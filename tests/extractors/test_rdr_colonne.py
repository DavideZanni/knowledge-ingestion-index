"""Due scritte sulla stessa riga, in colonne diverse, non diventano un codice solo. Inventati."""

from fixtures.sintetici.pdf.builder import Page, Run, make_pdf

from ingestion.extractors.rdr import _split_columns, _Word, read_layout


def words(*items: tuple[str, float, float]) -> list[_Word]:
    return [_Word(text, x0, 100, x1, 108) for text, x0, x1 in items]


def test_far_words_joined_by_pdfium_are_split():
    row = words(("AB12345P07", 52, 99), ("ZZZ00001", 165, 202), ("ZZZ00002", 225, 262))
    assert _split_columns("AB12345P07ZZZ00001 ZZZ00002", row) == "AB12345P07 ZZZ00001 ZZZ00002"
    good = "AB12345P07 ZZZ00001 ZZZ00002"
    assert _split_columns(good, row) == good


def test_near_or_different_words_stay_as_pdfium_wrote_them():
    near = words(("RN-10", 50, 70), ("00-07", 72, 92))  # lettere larghe, non due colonne
    assert _split_columns("RN-1000-07", near) == "RN-1000-07"
    far = words(("AB1", 50, 60), ("ZZ1", 90, 100))
    assert _split_columns("AB1ZZ2", far) == "AB1ZZ2"


def test_the_page_is_read_by_row():
    page = Page(runs=[Run(52, 500, 8, "AB12345P07"), Run(52, 487, 8, "Part description:"),
                      Run(165, 500, 8, "ZZZ00001")])
    layout = read_layout(make_pdf([page]), None)[0]
    assert [line.text for line in layout.lines] == ["AB12345P07 ZZZ00001", "Part description:"]
