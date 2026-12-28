"""Estrattore e controlli del tipo per SPM e RM (spec I01 §2.4; DI01-12 a, c)."""

import re

from ingestion.models import (
    CheckLevel,
    CheckResult,
    DocumentRef,
    ManualExtraction,
    PageOutcome,
    PageResult,
    ReasonCode,
    StepVersion,
)

EXTRACTOR = StepVersion(name="manual", version="0")
CHECKS = StepVersion(name="manual_checks", version="0")
# Forma provvisoria dei task code: 99-99-99 e 99-99-99-999-999 (DI01-12c).
TASK_CODE_RE = re.compile(r"(?<![\d-])\d{2}-\d{2}-\d{2}(?:-\d{3}-\d{3})?(?![\d-])")


def extract_manual(document: DocumentRef, pages: list[PageResult]) -> ManualExtraction:
    """Estrae dalle pagine di un manuale i codici dei task e le loro pagine."""
    task_codes: dict[str, list[int]] = {}
    for page in pages:
        if page.text is None:
            continue
        # Solo il testo valido: il barrato sta in deleted_text e non entra (D-03).
        for line in page.text.lines:
            for code in TASK_CODE_RE.findall(line.text):
                on_pages = task_codes.setdefault(code, [])
                if page.page_number not in on_pages:
                    on_pages.append(page.page_number)
    return ManualExtraction(doc_type=document.doc_type, pages=pages, task_codes=task_codes,
                            extractor=EXTRACTOR)


def check_manual(document: DocumentRef, extraction: ManualExtraction) -> list[CheckResult]:
    """Controlla l'estrazione di un manuale e restituisce i risultati dei controlli."""
    has_text = any(p.outcome in {PageOutcome.native, PageOutcome.visual}
                   and p.text is not None and p.text.lines for p in extraction.pages)
    checks = [
        CheckResult(name="text", level=CheckLevel.ok if has_text else CheckLevel.block,
                    reason=None if has_text else ReasonCode.no_text),
        # Testo nativo copiato dal livello testo: per 02 §6 la prova non serve (spec §2.5).
        CheckResult(name="evidence", level=CheckLevel.ok,
                    reason=ReasonCode.evidence_not_required),
    ]
    if document.family is None:
        checks.append(CheckResult(name="family", level=CheckLevel.warning,
                                  reason=ReasonCode.family_unknown))
    return checks
