"""Dai controlli allo stato di un documento: la stessa regola per tutti i tipi."""

from collections.abc import Iterable, Sequence

from ingestion.models import (
    CheckLevel,
    CheckResult,
    PageOutcome,
    PageResult,
    ReasonCode,
    RecordStatus,
)


def check_completeness(page_count: int, pages: Sequence[PageResult]) -> list[CheckResult]:
    """Controlla che le pagine siano tutte lette e numerate; restituisce i controlli falliti."""
    failed = [p.page_number for p in pages if p.outcome is PageOutcome.failed]
    numbered = [p.page_number for p in pages] == list(range(1, page_count + 1))
    if failed or not numbered:
        return [CheckResult(name="completeness", level=CheckLevel.block,
                            reason=ReasonCode.pages_failed, pages=failed)]
    return [CheckResult(name="completeness", level=CheckLevel.ok, reason=None)]


def record_status(checks: Iterable[CheckResult], pages: Iterable[PageResult] = ()) -> RecordStatus:
    """Bloccato se un controllo blocca o una pagina non è letta; da rivedere se un controllo o una
    pagina lo chiede; altrimenti a posto."""
    levels = {c.level for c in checks}
    outcomes = {p.outcome for p in pages}
    if CheckLevel.block in levels or PageOutcome.failed in outcomes:
        return RecordStatus.blocked
    if CheckLevel.needs_review in levels or PageOutcome.needs_review in outcomes:
        return RecordStatus.needs_review
    return RecordStatus.ok


def check_reasons(checks: Iterable[CheckResult]) -> list[ReasonCode]:
    """I motivi dei controlli non superati, senza ripetizioni."""
    return list(dict.fromkeys(
        c.reason for c in checks if c.reason is not None and c.level is not CheckLevel.ok))
