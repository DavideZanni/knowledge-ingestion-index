"""Codici spezzati a fine riga: PDFium li rovina o li divide, ma la pagina è copiata bene.

Trovato il 28-12-2026 sulle RN: PDFium scrive U+FFFE al posto del trattino di fine riga quando prima
c'è una lettera, e lascia il codice su due righe quando prima c'è una cifra. PDF e codici inventati.
"""

import pytest
from fixtures.sintetici.pdf.builder import Page, Run, make_pdf

from ingestion.extractors.repair_verify import judge_page
from ingestion.models import PageOutcome, StepVersion
from ingestion.readers.pdf import PdfReader

INTRO = "Keep every warning and instruction printed on this page of text."


def read(*rows: str):
    """(profilo, testo nativo) di una pagina con le righe date, una sotto l'altra."""
    runs = [Run(72, 700 - 12 * i, 10, row) for i, row in enumerate([INTRO, *rows])]
    with PdfReader().open(make_pdf([Page(runs=runs)])) as session:
        return session.analyze_pages()[0], session.read_native(1)


def judge(markdown: str, *rows: str):
    profile, native = read(*rows)
    return judge_page(1, profile, native, native, f"{INTRO}\n\n{markdown}",
                      step=StepVersion(name="t", version="1"), model="m", prompt_version="v")


SPLIT = [
    ("See module X9-A-", "11-22-33-44A-555A-D now", "See module X9-A-11-22-33-44A-555A-D now"),
    ("See module X9-A-11-22-", "33-44A-555A-D now", "See module X9-A-11-22-33-44A-555A-D now"),
    ("Refer to TASK 72-00-", "01-200-801 now", "Refer to TASK 72-00-01-200-801 now"),
    ("Tolerance 0.10-", "0.20 mm", "Tolerance 0.10-0.20 mm"),
]


@pytest.mark.parametrize("first,second,markdown", SPLIT)
def test_a_code_split_on_its_hyphen_is_proven(first, second, markdown):
    judged = judge(markdown, first, second)
    assert judged.result.outcome is PageOutcome.visual
    assert judged.findings == [] and judged.omitted == []


@pytest.mark.parametrize("markdown", [
    "See module X9-A-11-22-33-44A-556A-D now",    # una cifra diversa dopo l'a capo
    "See module X8-A-11-22-33-44A-555A-D now",    # una cifra diversa prima dell'a capo
])
def test_a_different_digit_in_a_split_code_is_still_found(markdown):
    for first, second, _ in SPLIT[:2]:
        judged = judge(markdown, first, second)
        assert judged.result.outcome is PageOutcome.needs_review


def test_only_a_line_ending_with_a_hyphen_continues_on_the_next():
    judged = judge("Bore 0.38mm wide", "Bore 0.38", "mm wide")
    assert judged.result.outcome is PageOutcome.needs_review


def test_a_split_code_proves_one_reading_only():
    judged = judge("TASK 72-00-01-200-801 and 72-00-01-200-801", "TASK 72-00-", "01-200-801 and")
    assert [f.value for f in judged.findings] == ["72-00-01-200-801"]


def test_the_native_text_has_no_pdfium_marker():
    _, native = read("Do the inspec-", "tion of the part", "See module X9-A-", "11-22-33 now")
    text = "\n".join(line.text for line in native.lines)
    assert "\ufffe" not in text and "\x02" not in text
    assert "inspection of the part" in text and "X9-A-11-22-33 now" in text
