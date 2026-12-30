"""Le copertine: date scritte male nel testo del PDF, scritte a mano, testate, nomi."""

import re

import pytest
from extractors.test_rilettura_dei_dubbi import Reads
from extractors.test_secondo_sguardo import SHEET, TRUE, Looks, read

from ingestion.extractors.repair_doubts import GapAnswers
from ingestion.extractors.repair_verify import _dates_as_printed
from ingestion.models import PageSource, PageText, StepVersion, TextLine


class Hand(Looks):
    """Vede il foglio `sheet`; quello che sta in `hand` è scritto a mano."""

    def __init__(self, *args, hand=(), later=None, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.hand, self.later = hand, later

    def call_json(self, request, schema):
        if schema is GapAnswers and self.questions and self.later:
            self.sheet = self.later
        return super().call_json(request, schema)

    def answers(self, question):
        for answer in super().answers(question):
            yield {**answer, "handwritten": answer["value"] in self.hand}


class Names(Looks):
    """Trova una riga tutta nascosta da quella che le sta prima, come fa chi legge il foglio."""

    def answers(self, question):
        after = question.partition("line before: ")[2].partition(")")[0]
        there = self.sheet[self.sheet.index(after) + 1] if after in self.sheet else None
        for alone, gap in re.findall(r"^- (.*?)\[\?(\d+)\]", question, re.M):
            yield {"gap": int(gap), "value": None if alone else there, "image": 1}


def sheet(old: str, new: str) -> list[str]:
    return [line.replace(old, new) for line in SHEET]


def test_the_cheap_model_looks_again_only_where_the_two_differ():
    first = Hand(TRUE.replace("0,20", "0,90"), sheet=sheet("0,20", "0,26"), later=SHEET)
    better = Looks(TRUE.replace("0,20", "0,70"))
    good, text = read(first, Reads(lines=TRUE.replace("0,20", "0,29")), better)
    assert good and "0,20" in text
    assert len(first.questions) == 2 and len(better.questions) == 1
    assert "0,2" not in "".join(first.questions)     # non si dice che cosa ha letto l'altro


def test_a_number_written_by_hand_and_read_in_two_ways_is_left_out():
    first = Hand(TRUE.replace("0,20", "0,90"), sheet=sheet("0,20", "0,31"), hand=("0,31",))
    better = Hand(TRUE.replace("0,20", "0,70"), sheet=sheet("0,20", "0,37"), hand=("0,37",))
    good, text = read(first, Reads(lines=TRUE.replace("0,20", "0,29")), better)
    assert good and "over  mm at the edge" in text


def test_a_printed_number_for_one_of_the_two_stays_to_check():
    first = Hand(TRUE.replace("0,20", "0,90"), sheet=sheet("0,20", "0,31"), hand=("0,31",))
    better = Looks(TRUE.replace("0,20", "0,70"), sheet=sheet("0,20", "0,37"))
    assert not read(first, Reads(lines=TRUE.replace("0,20", "0,29")), better)[0]


NAMES = "Prepared Alfa Bravo Checked Charlie Delta Approved Echo Foxtrot Golf Hotel India Juliet"


@pytest.mark.parametrize("on_the_sheet", [NAMES, "Prepared by nobody"])
def test_words_only_one_model_has_read_are_looked_for_on_the_sheet(on_the_sheet):
    there = [*SHEET, on_the_sheet]
    other = Reads(lines=TRUE.replace("AB12345", "AB12346"))
    found, text = read(Names(TRUE, sheet=there), other, Names(f"{TRUE}\n\n{NAMES}", sheet=there))
    assert found and "AB12345" in text and text.endswith(on_the_sheet)


def test_words_the_two_do_not_read_alike_stay_to_check():
    other = Reads(lines=TRUE.replace("AB12345", "AB12346"))
    assert not read(Names(TRUE, sheet=[*SHEET, "Prepared by nobody"]), other,
                    Names(f"{TRUE}\n\n{NAMES}", sheet=[*SHEET, "Drawn by somebody"]))[0]


STEP = StepVersion(name="t", version="1")


@pytest.mark.parametrize(("written", "seen", "becomes"), [
    ("X1 12/031 /1999", {"12/03/1999"}, "X1 12/03/1999"),     # una cifra di troppo
    ("X1 12/031 /999", {"12/03/1999"}, "X1 12/03/1999"),      # la barra fuori posto
    ("X1 12/031 /1999", {"14/03/1999"}, "X1 12/031 /1999"),   # un'altra data: non si tocca
    ("X1 12/031 /1999", {"12/03/1999", "12/01/1999"}, "X1 12/031 /1999"),   # due possibili
    ("X1 12/03/1999", {"12/03/1998"}, "X1 12/03/1999"),       # è già una data
])
def test_a_broken_date_of_the_pdf_becomes_the_one_two_models_saw(written, seen, becomes):
    proof = PageText(page_number=1, source=PageSource.native, reader=STEP, lines=[
        TextLine(text=written, bbox=None)], cells=[])
    assert _dates_as_printed(proof, seen).lines[0].text == becomes


def test_a_page_with_a_broken_date_is_good_only_if_the_date_is_seen():
    printed = [*SHEET, "Issue date 12/03/1999"]
    pdf = [*SHEET, "Issue date 12/031 /1999"]
    whole = "\n\n".join(printed)
    good, text = read(Looks(whole, sheet=printed), None, Looks(whole, sheet=printed),
                      scan=False, lines=pdf)
    assert good and "12/03/1999" in text
    wrong = whole.replace("12/03/1999", "15/03/1999")
    assert not read(Looks(wrong, sheet=printed), None, Looks(wrong, sheet=pdf),
                    scan=False, lines=pdf)[0]


@pytest.mark.parametrize(("scan", "reread"), [(False, 0), (True, 1)])
def test_a_page_with_its_text_is_read_again_only_if_the_close_look_is_not_enough(scan, reread):
    """Il numero 0,31 è nel disegno: nel testo del PDF non c'è. Una scansione si rilegge sempre."""
    sheet = [*SHEET, "Drawn 0,31 mm"]
    whole = "\n\n".join(sheet)
    first, better = Looks(whole, sheet=sheet), Looks(whole, sheet=sheet)
    other = Reads(lines=whole.replace("0,20", "0,29"))
    assert read(first, other, better, scan=scan)[0]
    assert better.calls == reread
