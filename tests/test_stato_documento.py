"""Lo stato di un documento si ricava dai controlli e dalle pagine, sempre nello stesso modo."""

import pytest

from ingestion.checks import check_completeness, check_reasons, record_status
from ingestion.models import (
    CheckLevel,
    CheckResult,
    PageOutcome,
    PageResult,
    ReasonCode,
    RecordStatus,
)


def _check(level: CheckLevel) -> CheckResult:
    reason = None if level is CheckLevel.ok else ReasonCode.fidelity_check_failed
    return CheckResult(name="prova", level=level, reason=reason)


def _failed(number: int) -> PageResult:
    return PageResult(page_number=number, outcome=PageOutcome.failed,
                      reasons=[ReasonCode.pages_failed], text=None)


@pytest.mark.parametrize(("levels", "status"), [
    ([], RecordStatus.ok),
    ([CheckLevel.ok], RecordStatus.ok),
    ([CheckLevel.ok, CheckLevel.needs_review], RecordStatus.needs_review),
    ([CheckLevel.needs_review, CheckLevel.block], RecordStatus.blocked),
])
def test_vince_il_controllo_piu_grave(levels, status):
    assert record_status([_check(level) for level in levels]) is status


def test_una_pagina_non_letta_blocca_anche_con_i_controlli_a_posto():
    assert record_status([_check(CheckLevel.ok)], [_failed(1)]) is RecordStatus.blocked


def test_una_pagina_non_letta_o_mancante_blocca_la_completezza():
    assert check_completeness(1, [_failed(1)])[0].pages == [1]
    assert check_completeness(1, [])[0].level is CheckLevel.block
    assert check_completeness(0, [])[0].level is CheckLevel.ok


def test_i_motivi_sono_senza_ripetizioni_e_senza_i_controlli_superati():
    checks = [_check(CheckLevel.ok), _check(CheckLevel.block), _check(CheckLevel.needs_review)]
    assert check_reasons(checks) == [ReasonCode.fidelity_check_failed]
