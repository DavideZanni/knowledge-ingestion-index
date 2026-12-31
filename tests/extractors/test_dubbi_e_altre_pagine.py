"""Un dubbio che le altre pagine del documento chiariscono non resta da guardare."""

import pytest

from ingestion.extractors.repair_context import settled_by_document
from ingestion.extractors.repair_reader import RepairPageReport
from ingestion.models import PageOutcome, PageResult, ReasonCode

CODE = "AB1-C2-D3"
FIRST, SECOND = f"4.1 Scope\n\n4.1.1 Clean\n\n{CODE}", f"4.1.2 Inspect\n\n- {CODE}"
LAST = "4.2 Repair"


def _report(number: int, text: str, *doubts: str) -> RepairPageReport:
    return RepairPageReport(markdown=text, result=PageResult(
        page_number=number, text=None, in_doubt=list(doubts),
        outcome=PageOutcome.needs_review if doubts else PageOutcome.cross_checked,
        reasons=[ReasonCode.fidelity_check_failed] if doubts else []))


def _good(third: str, *doubts: str, second: str = SECOND) -> bool:
    before = [_report(1, FIRST), _report(2, second), _report(3, third, *doubts), _report(4, LAST)]
    after = settled_by_document(before)
    assert [a.markdown for a in after] == [b.markdown for b in before]
    page = after[2].result
    assert (page.in_doubt == []) is (page.outcome is PageOutcome.cross_checked)
    return page.outcome is PageOutcome.cross_checked


@pytest.mark.parametrize(("third", "doubt"), [
    ("4.1.3 Measure", f"manca: {CODE}"),               # la scritta nel margine
    ("4.1.3 Measure", f"non confermato: -{CODE}"),
    ("4.1.3 Measure", "non confermato: 4.1.3"),        # il paragrafo è al suo posto
    ("**4.1.3** Measure\n\n4.1.4 Record", "non confermato: 4.1.3")])
def test_il_resto_del_documento_chiarisce_il_dubbio(third: str, doubt: str) -> None:
    assert _good(third, doubt)


@pytest.mark.parametrize(("third", "doubts"), [
    ("4.1.8 Measure", ["non confermato: 4.1.8"]),      # salta dei numeri: letto male
    ("4.1.3 Measure\n\n4.1.9 Record", ["non confermato: 4.1.3"]),
    ("4.1.3 Measure", ["manca: 4.1.3"]),               # un paragrafo che manca, manca
    ("4.1.3 Measure", ["non confermato: 0,35"]),       # una misura la dice solo il foglio
    ("4.1.3 Measure", ["manca: AB1-C2-D9"]),
    ("4.1.3 Measure", [f"manca: {CODE}", "manca: 0,35"]),
    ("4.1.3 Measure", ["riga che manca: A1 | A2"]),
    ("Measure as in 4.1.3", ["non confermato: 4.1.3"])])
def test_un_dubbio_vero_resta_da_guardare(third: str, doubts: list[str]) -> None:
    assert not _good(third, *doubts)


def test_un_codice_di_una_sola_altra_pagina_puo_mancare_davvero() -> None:
    assert not _good("4.1.3 Measure", f"manca: {CODE}", second="4.1.2 Inspect")
