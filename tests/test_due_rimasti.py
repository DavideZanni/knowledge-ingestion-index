"""Gli ultimi casi della prova da 60: il nome del motore, le quote con due nomi, le foto lette tre
volte."""

import pytest
from extractors.test_rdr_con_foto import CAPTION
from extractors.test_testata_ricopiata import BODY, judge, layer, text
from test_disegni_nel_giro import Eyes, dimension, drawing, shown_on_the_page
from test_rdr_in_dubbio import Answers, read

from ingestion.models import RecordStatus


@pytest.mark.parametrize("written,cells,good", [
    ("RI31 for the engine", ["RI31", "EJ200"], True),
    ("Other words", ["EJ200"], True),
    ("Other words", ["RI31", "EJ200"], False),                # manca un dato vero
    ("Zone X12\n\nLimit 7,25", ["X12", "7,25", "EJ200"], False)])   # due dati: stessa riga?
def test_a_row_that_only_lacks_the_engine_is_there(written, cells, good):
    found = judge(text(written, *BODY), layer(cells=cells))
    assert (not found.findings) is good


def names(*quantities: str) -> dict:
    return drawing(*(dimension(name, "7.25") for name in quantities))


def test_the_same_number_seen_as_often_by_two_models_is_confirmed_without_its_name():
    first, second = names("diametro", "raggio"), names("altezza", "angolo")
    assert shown_on_the_page(Eyes(first), Eyes(second)) == [("7.25", True)] * 2
    more = names("altezza", "angolo", "altro")     # una in più: quale, non si sa
    assert not any(sure for _, sure in shown_on_the_page(Eyes(first), Eyes(more)))


def test_a_number_that_cannot_be_read_is_never_confirmed():
    first = drawing(dimension("diametro", "7.2[?]"), dimension("raggio", "7.2[?]"))
    second = drawing(dimension("altezza", "7.2[?]"), dimension("angolo", "7.2[?]"))
    assert not any(sure for _, sure in shown_on_the_page(Eyes(first), Eyes(second)))


def test_a_photo_is_good_when_each_value_was_read_by_two_models():
    right, wrong = CAPTION, CAPTION.replace("0.35", "0.85")
    made = read(Answers(photo=right), Answers(photo=right), photo=True,
                second=Answers(second=wrong))
    assert made.status is RecordStatus.ok


def test_what_is_left_in_doubt_on_a_photo_is_said():
    made = read(Answers(), Answers(photo=CAPTION.replace("0.35", "0.55")), photo=True,
                second=Answers(second=CAPTION.replace("0.35", "0.85")))
    assert made.status is RecordStatus.needs_review
    assert any("0.55" in doubt for doubt in made.extraction.pages[2].in_doubt)
