"""Il conto delle spese: si leggono solo le righe nuove, e il totale resta quello del registro."""

import pytest

from ingestion import llm
from ingestion.llm import _SpendLedger, ledger_totals


@pytest.fixture
def path(tmp_path):
    return str(tmp_path / "spese.jsonl")


def test_two_processes_see_the_same_total(path):
    one, two = _SpendLedger(path), _SpendLedger(path)
    first = one.reserve(5.0, 10.0)
    assert two.reserve(6.0, 10.0) is None
    one.settle(first, 1.0)
    second = two.reserve(6.0, 10.0)
    assert second is not None
    two.settle(second, 2.5)
    assert one.spent() == two.spent() == pytest.approx(3.5) == ledger_totals(path).usd


def test_only_the_new_lines_are_read(path, monkeypatch):
    ledger = _SpendLedger(path)
    for _ in range(50):
        ledger.settle(ledger.reserve(1.0, 1000.0), 0.5)
    ledger.spent()
    read = []
    real = llm.ledger_entries
    monkeypatch.setattr(llm, "ledger_entries", lambda text: read.append(text) or real(text))
    ledger.settle(ledger.reserve(1.0, 1000.0), 0.5)
    assert ledger.spent() == pytest.approx(25.5)
    assert sum(len(text.splitlines()) for text in read) == 2


def test_a_line_cut_by_a_crash_is_skipped(path):
    ledger = _SpendLedger(path)
    ledger.settle(ledger.reserve(1.0, 10.0), 0.5)
    ledger.spent()
    with open(path, "a", encoding="utf-8") as file:
        file.write('{"type": "reserve", "id": "x", "us')
    assert ledger.spent() == pytest.approx(0.5)
    ledger.settle(ledger.reserve(1.0, 10.0), 0.25)
    assert ledger.spent() == pytest.approx(0.75) == ledger_totals(path).usd


def test_a_new_ledger_starts_from_zero(path):
    ledger = _SpendLedger(path)
    for _ in range(3):
        ledger.settle(ledger.reserve(1.0, 10.0), 0.5)
    ledger.spent()
    with open(path, "w", encoding="utf-8"):
        pass
    assert ledger.spent() == 0
    ledger.reserve(2.0, 10.0)
    assert ledger.spent() == 2
