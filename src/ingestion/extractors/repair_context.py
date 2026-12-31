"""I dubbi di una pagina che il resto del documento chiarisce, senza chiedere niente al modello.

Chi legge un foglio usa anche gli altri: il codice stampato nel margine è lo stesso su tutte le
pagine, e dopo il 4.1.2 viene il 4.1.3. Una misura non si chiarisce mai così: la dice solo il
foglio.
"""

import re
from collections.abc import Sequence
from itertools import pairwise

from ingestion.extractors.repair_reader import RepairPageReport
from ingestion.models import PageOutcome

Number = tuple[int, ...]

_CODE_RE = re.compile(r"\w+(?:-\w+){2,}")
_PARAGRAPH_RE = re.compile(r"[#|>*\s]*(\d{1,2}(?:\.\d{1,2})+)\.?(?=[\s|*<]|$)")
_EDGES = " |#*>-–—"
_REPEATED = 2      # su quante altre pagine una scritta si ripete per essere del margine


def settled_by_document(reports: Sequence[RepairPageReport]) -> list[RepairPageReport]:
    """Le pagine; quella con solo dubbi che il resto del documento chiarisce diventa buona."""
    paragraphs = _paragraphs(reports)

    def clear(page: int, doubt: str) -> bool:
        kind, _, value = doubt.partition(": ")
        if kind not in {"manca", "non confermato"}:
            return False
        return _elsewhere(value, page, reports) or (
            kind == "non confermato" and _in_order(value, page, paragraphs))

    out = []
    for report in reports:
        result = report.result
        if (result.outcome is PageOutcome.needs_review and result.in_doubt
                and all(clear(result.page_number, doubt) for doubt in result.in_doubt)):
            report = report.model_copy(update={
                "detail": {**report.detail, "document": "settled"},
                "result": result.model_copy(update={
                    "outcome": PageOutcome.cross_checked, "reasons": [], "in_doubt": []})})
        out.append(report)
    return out


def _elsewhere(value: str, page: int, reports: Sequence[RepairPageReport]) -> bool:
    """Un codice che da solo fa una riga intera di almeno due altre pagine buone: una scritta del
    margine o della testata. Il documento ce l'ha già. Un codice che sta su un'altra pagina sola
    può essere una parte di un elenco, e qui può mancare davvero."""
    code = value.strip(_EDGES)
    return _CODE_RE.fullmatch(code) is not None and _REPEATED <= sum(
        any(line.strip(_EDGES) == code for line in (report.markdown or "").splitlines())
        for report in reports if report.result.page_number != page
        and report.result.outcome not in {PageOutcome.needs_review, PageOutcome.failed})


def _paragraphs(reports: Sequence[RepairPageReport]) -> list[tuple[int, Number]]:
    """I numeri di paragrafo del documento, in ordine, con la loro pagina."""
    found: list[tuple[int, Number]] = []
    for report in reports:
        for line in (report.markdown or "").splitlines():
            if match := _PARAGRAPH_RE.match(line):
                number = tuple(int(part) for part in match[1].split("."))
                if not found or found[-1][1] != number:
                    found.append((report.result.page_number, number))
    return found


def _in_order(value: str, page: int, paragraphs: Sequence[tuple[int, Number]]) -> bool:
    """Un numero di paragrafo con almeno tre parti, tutte le volte al suo posto: viene subito dopo
    quello di prima, e quello dopo viene subito dopo di lui."""
    if not re.fullmatch(r"\d{1,2}(?:\.\d{1,2}){2,}", value):
        return False
    number = tuple(int(part) for part in value.split("."))
    here = [at for at, found in enumerate(paragraphs) if found == (page, number)]
    return bool(here) and all(
        at > 0 and all(_follows(one[1], two[1]) for one, two in pairwise(paragraphs[at - 1:at + 2]))
        for at in here)


def _follows(one: Number, two: Number) -> bool:
    """4.1.2 → 4.1.3, 4.1.2.1, 4.2, 4.2.1 oppure 5."""
    if two == (*one, 1):
        return True
    return any(two in {(*one[:k], one[k] + 1), (*one[:k], one[k] + 1, 1)}
               for k in range(len(one)))
