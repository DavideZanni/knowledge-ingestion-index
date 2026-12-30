"""Una pagina in dubbio si guarda da vicino, un valore alla volta e senza dire che cosa si crede."""

import re
from difflib import SequenceMatcher

import pytest
from extractors.test_rilettura_dei_dubbi import BETTER, Reads
from fakes import giro
from fixtures.sintetici.pdf.builder import Img, Page, Run, make_pdf

from ingestion import documents
from ingestion.extractors.repair_doubts import GapAnswers, LineEdits
from ingestion.llm import ModelPermanentError, ModelResult, ModelSettings, ModelUsage
from ingestion.models import DocType, PageOutcome, Program
from ingestion.verify.cross_read import compare

SHEET = ["2.1 Inspect the bore of the housing", "Maximum wear 0,05 mm at the flange",
         "Reject if over 0,20 mm at the edge", "Code AB12345 on the plate"]
TRUE = "\n\n".join(SHEET)
GOOD = {PageOutcome.visual, PageOutcome.cross_checked}


class Looks(Reads):
    """Legge la pagina come dice `markdown`; da vicino vede il foglio `sheet`."""

    def __init__(self, markdown="", lines="", sheet=SHEET, edits=(), broken=False) -> None:
        super().__init__(markdown, lines)
        self.sheet, self.edits, self.broken = sheet, list(edits), broken
        self.questions: list[str] = []
        self.images: list[int] = []

    def call_json(self, request, schema) -> ModelResult:
        if schema not in (GapAnswers, LineEdits):
            return super().call_json(request, schema)
        if self.broken:
            raise ModelPermanentError("max_tokens", 1)
        *images, text = request.messages[0].blocks
        self.questions.append(text.text)
        self.images.append(len(images))
        value = (schema(edits=self.edits) if schema is LineEdits
                 else schema(answers=list(self.answers(text.text))))
        return ModelResult(value=value, usage=ModelUsage(input_tokens=1, output_tokens=1, calls=1))

    def answers(self, question: str):
        for line in re.findall(r"^- (.*\[\?\d+\].*)$", question, re.M):
            there = max(self.sheet, key=lambda s, line=line: SequenceMatcher(None, s, line).ratio())
            parts = re.split(r"\[\?(\d+)\]", line)
            pattern = "(.+?)".join(re.escape(p).replace("0,", "0,") for p in parts[::2])
            found = re.fullmatch(pattern, there)
            for n, gap in enumerate(parts[1::2], 1):
                yield {"gap": int(gap), "value": found and found[n], "image": 1 if found else None}


def read(first, second, better, scan=True, lines=SHEET):
    runs = [Run(40, 700 - 20 * i, 10, line) for i, line in enumerate(lines)]
    page = Page(images=[Img(0, 0, 612, 792)]) if scan else Page(runs=runs)
    settings = ModelSettings(model_id=giro.MODEL)
    backend = documents.ModelBackend(
        first, settings, dpi=20, cross_client=second, cross_settings=second and settings,
        third_client=better, third_settings=better and ModelSettings(model_id=BETTER))
    record, _reasons = documents._repair_record(documents.DocumentInput(
        "x/RN_1.pdf", "RN_1.pdf", DocType.RN, Program.ej200, make_pdf([page])), backend)
    page = record.extraction.pages[0]
    return page.outcome in GOOD, record.extraction.page_markdown.get(1, "")


def wrong(number: str) -> str:
    return TRUE.replace("0,20", number)


def test_three_different_readings_are_settled_by_a_close_look():
    first, better = Looks(wrong("0,90")), Looks(wrong("0,70"))
    good, text = read(first, Reads(lines=wrong("0,29")), better)
    assert good and "over 0,20 mm" in text and "0,70" not in text
    asked = first.questions + better.questions
    assert len(asked) == 2 and "[?1]" in asked[0]
    assert not re.search(r"0,[279]", "".join(asked))     # non si dice che cosa era stato letto
    assert better.images[0] < first.images[0]             # il secondo solo dove serve


def test_when_the_two_close_looks_differ_the_page_stays_to_check():
    other = [line.replace("0,20", "0,26") for line in SHEET]
    good, text = read(Looks(wrong("0,90")), Reads(lines=wrong("0,29")),
                      Looks(wrong("0,70"), sheet=other))
    assert not good and "0,70" in text


def test_a_value_seen_by_neither_is_not_confirmed():
    lines = [line for line in SHEET if "over" not in line]
    assert not read(Looks(wrong("0,90"), sheet=lines), Reads(lines=wrong("0,29")),
                    Looks(wrong("0,70"), sheet=lines))[0]


def test_a_value_of_another_reading_that_is_not_on_the_sheet_is_dropped():
    """La prima e la seconda lettura (lo stesso modello) hanno una riga scritta a mano."""
    more = f"{TRUE}\n\nChecked 12.05.1998"
    first, better = Looks(more), Looks(TRUE)
    good, text = read(first, Reads(lines=more.replace("AB12345", "AB12346")), better)
    assert good and "AB12345" in text and "1998" not in text


@pytest.mark.parametrize("scan", [True, False])
def test_a_skipped_row_is_put_back_where_it_stands(scan):
    short = "\n\n".join([SHEET[0], SHEET[1], SHEET[3]])
    put = {"line": 3, "action": "insert_after", "text": f"\n{SHEET[2]}"}
    first, better = Looks(TRUE if scan else short, edits=[put]), Looks(short)
    good, text = read(first, Reads(lines=TRUE.replace("AB12345", "AB12346")), better, scan=scan)
    assert good and text.index("0,05") < text.index("0,20") < text.index("AB12345")
    assert "missing" in first.questions[-1] and "0,20" in first.questions[-1]


@pytest.mark.parametrize("edit", [
    {"line": 3, "action": "replace", "text": SHEET[2]},               # perde la riga di prima
    {"line": 3, "action": "insert_after", "text": "Reject if over 0,25 mm at the edge"},
    {"line": 99, "action": "insert_after", "text": SHEET[2]},         # fuori dalla pagina
])
def test_a_bad_edit_changes_nothing(edit):
    short = "\n\n".join([SHEET[0], SHEET[1], SHEET[3]])
    good, text = read(Looks(short, edits=[edit]), None, Looks(short, edits=[edit]), scan=False)
    assert not good and "0,05" in text and "0,25" not in text


def test_a_drawn_value_is_confirmed_or_corrected():
    sheet = [*SHEET, "Drawn bore 12,5 mm by the arrow"]
    for seen, kept in (("12,5", "12,5"), ("12,6", "12,5")):
        read_first = f"{TRUE}\n\nDrawn bore {seen} mm by the arrow"
        good, text = read(Looks(read_first, sheet=sheet), None, Looks(TRUE, sheet=sheet),
                          scan=False)
        assert good and (kept in text or "12," not in text)


def test_a_value_the_pdf_has_cannot_be_talked_away():
    """Il PDF dice 0,20: se i due modelli insistono su un altro numero, il dubbio resta."""
    other = [line.replace("0,20", "0,90") for line in SHEET]
    assert not read(Looks(wrong("0,90"), sheet=other), None, Looks(wrong("0,90"), sheet=other),
                    scan=False)[0]


def test_a_row_already_there_is_corrected_and_never_written_twice():
    """Il PDF ha 0,20 e la trascrizione no: una seconda riga uguale, con il numero giusto, no."""
    add = {"line": 5, "action": "insert_after", "text": SHEET[2]}
    fix = {"line": 5, "action": "replace", "text": SHEET[2]}
    bad = TRUE.replace(" 0,20 mm", "")
    good, text = read(Looks(bad, edits=[add]), None, Looks(bad, edits=[add]), scan=False)
    assert not good and text.count("Reject") == 1
    good, text = read(Looks(bad, edits=[add]), None, Looks(bad, edits=[fix]), scan=False)
    assert good and text.count("Reject") == 1 and "0,20" in text


def test_a_value_only_one_reading_has_is_looked_for_on_the_sheet():
    """Il modello più bravo salta una riga che una sola delle altre due letture ha: era «buona»."""
    short = "\n\n".join([SHEET[0], SHEET[1], SHEET[3]])
    put = {"line": 3, "action": "insert_after", "text": f"\n{SHEET[2]}"}
    good, text = read(Looks(TRUE, edits=[put]), Reads(lines=short), Looks(short))
    assert good and "0,20" in text
    good, text = read(Looks(TRUE), Reads(lines=short), Looks(short))   # nessuno la rimette
    assert not good
    good, _ = read(Looks(TRUE, broken=True), Reads(lines=short), Looks(short))
    assert good   # senza risposta resta il giudizio di prima


@pytest.mark.parametrize("other,agree", [
    ("Wear 2.9 mm, depth 12.96", True), ("Wear 7.1 mm, depth 12.96", False),
    ("Wear 2,9 mm, depth 12.96", True), ("Wear mm, depth 12.96 2.9", True)])
def test_a_decimal_inside_another_number_is_not_that_decimal(other, agree):
    verdict = compare("Wear 2.9 mm, depth 12.96", other)
    assert ("2.9" not in verdict.missing_in_second) is agree


def test_nobody_looks_closer_at_a_good_page_or_with_one_model_only():
    first, better = Looks(TRUE), Looks(TRUE)
    assert read(first, Reads(lines=TRUE), better)[0] and not first.questions + better.questions
    alone = Looks(wrong("0,90"))
    assert not read(alone, Reads(lines=wrong("0,29")), None)[0] and not alone.questions


def test_a_model_that_does_not_answer_leaves_the_page_as_it_was():
    good, text = read(Looks(wrong("0,90"), broken=True), Reads(lines=wrong("0,29")),
                      Looks(wrong("0,70")))
    assert not good and "0,70" in text


def test_a_value_alone_in_its_line_is_shown_with_the_lines_around():
    sheet = ["Bore of the housing in mm", "0,20", "Plate with the code AB12345"]
    first = Looks("\n\n".join(sheet).replace("0,20", "0,90"), sheet=sheet)
    read(first, Reads(lines="\n\n".join(sheet).replace("0,20", "0,29")),
         Looks("\n\n".join(sheet).replace("0,20", "0,70"), sheet=sheet))
    assert "line before: Bore of the housing" in first.questions[0]
    assert "line after: Plate with the code" in first.questions[0]


def test_the_header_of_a_table_goes_with_its_row():
    rows = ["| Zone | Limit |", "|---|---|", "| Edge of the bore | 0,20 |"]
    first = Looks("\n".join(rows).replace("0,20", "0,90"), sheet=rows)
    good, text = read(first, Reads(lines="Zone | Limit\n\nEdge of the bore | 0,29"),
                      Looks("\n".join(rows).replace("0,20", "0,70"), sheet=rows))
    assert good and "| Edge of the bore | 0,20 |" in text
    assert "(table header: | Zone | Limit |)" in first.questions[0]
