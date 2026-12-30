"""Estrattore e controlli di RN e RI (spec I09 §2.4; DI09-10 A: tipo di estrazione locale).

`extract_repair` e `check_repair` sono funzioni pure, come `extract_manual`: ricevono i
`RepairPageReport` del lettore (`repair_reader`), uno per pagina, e producono metadati per voto di
maggioranza (copertina per prima), tipo dal codice, sezioni e riferimenti alle figure. Il
tipo `RepairExtraction` resta qui finché la persona non decide dove sta (I15): non entra in
`ExtractionRecord`. Nessun log; i messaggi d'errore contengono solo il numero di pagina.
"""

import re
from collections import Counter
from collections.abc import Sequence
from typing import Literal

from pydantic import Field

from ingestion.extractors.repair_completeness import issue_consistency, numbering_gaps
from ingestion.extractors.repair_reader import RepairPageReport
from ingestion.models import (
    CheckLevel,
    CheckResult,
    Contract,
    DocType,
    DocumentRef,
    PageOutcome,
    PageResult,
    ReasonCode,
    StepVersion,
)

EXTRACTOR = StepVersion(name="repair", version="0.1.0")
CHECKS = StepVersion(name="repair_checks", version="0.1.0")

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_FIGURE_RE = re.compile(r"^>\s*\[FIGURE\]\s*(.*\S)?\s*$")
_LABELS_RE = re.compile(r"^>\s*Labels:\s*(.*)$", re.I)
_CODE_TYPES = ((DocType.RN, re.compile(r"^RN[-−\s]", re.I)),
               (DocType.RI, re.compile(r"^EF\d", re.I)))
_FRONT = "(front matter)"


# --- Tipi (locali, DI09-10 A) -------------------------------------------------------------------


class RepairSection(Contract):
    """Sezione di un documento di riparazione: titolo, percorso e pagine."""
    title: str
    path: list[str]
    pages: list[int]


class RepairFigure(Contract):
    """Figura di una pagina di riparazione: pagina, didascalia e numero di etichette."""
    page_number: int = Field(ge=1)
    caption: str
    label_count: int = Field(ge=0)


class RepairExtraction(Contract):
    """Estrazione completa di un documento RN o RI: pagine, markdown, sezioni e figure."""
    doc_type: DocType
    pages: list[PageResult] = Field(repr=False)
    page_markdown: dict[int, str] = Field(repr=False)
    document_code: str | None
    issue: str | None
    title: str | None = Field(repr=False)
    issuer: str | None = Field(repr=False)
    detected_type: Literal["RN", "RI", "OTHER"] | None
    part_numbers: list[str]
    sections: list[RepairSection] = Field(repr=False)
    figures: list[RepairFigure] = Field(repr=False)
    handwriting_pages: list[int]
    illegible_marks: int
    schema_invalid_pages: list[int]
    complete: bool
    extractor: StepVersion
    model: str | None
    prompt_version: str | None


# --- Metadati -----------------------------------------------------------------------------------


def type_from_code(code: str | None) -> DocType | None:
    """Deduce il tipo di documento dal codice; restituisce None se non lo riconosce."""
    if not code:
        return None
    return next((t for t, pattern in _CODE_TYPES if pattern.match(code.strip())), None)


def _most_common(values: Sequence[str | None]) -> str | None:
    cleaned = [v.strip() for v in values if isinstance(v, str) and v.strip()
               and v.strip().lower() != "null"]
    return Counter(cleaned).most_common(1)[0][0] if cleaned else None


def _detected_type(code: str | None, cover_types: Sequence[str | None],
                   all_types: Sequence[str | None]) -> Literal["RN", "RI", "OTHER"] | None:
    from_code = type_from_code(code)
    if from_code is not None:
        return from_code.value  # type: ignore[return-value]
    printed = _most_common(cover_types) or _most_common(all_types)
    return {"RN": "RN", "EF": "RI", "OTHER": "OTHER"}.get(printed or "")  # type: ignore[return-value]


# --- Sezioni e figure ---------------------------------------------------------------------------


def build_sections(page_markdown: dict[int, str]) -> list[RepairSection]:
    """Scorre le pagine in ordine con uno stack di titoli che attraversa i cambi pagina."""
    sections: list[dict] = []
    stack: list[tuple[int, str]] = []
    current: dict | None = None

    def open_section(number: int) -> dict:
        section = {"title": stack[-1][1] if stack else _FRONT,
                   "path": [t for _, t in stack] or [_FRONT], "pages": [number],
                   "lines": [], "figure": False}
        sections.append(section)
        return section

    for number in sorted(page_markdown):
        for line in page_markdown[number].splitlines():
            figure = _FIGURE_RE.match(line)
            if figure:
                caption = (figure.group(1) or "no caption").replace("<br>", " ")
                current = open_section(number)
                current["title"] = f"Figure: {caption}"
                current["path"] = ([stack[0][1]] if stack else []) + [current["title"]]
                current["figure"] = True
                current["lines"].append(line)
                continue
            heading = _HEADING_RE.match(line)
            if heading:
                level = len(heading.group(1))
                while stack and stack[-1][0] >= level:
                    stack.pop()
                stack.append((level, heading.group(2)))
                current = open_section(number)
                current["lines"].append(line)
                continue
            if (current is not None and current["figure"] and line.strip()
                    and not line.lstrip().startswith(">")):
                current = open_section(number)
            if current is None:
                current = open_section(number)
            if number not in current["pages"]:
                current["pages"].append(number)
            current["lines"].append(line)
    return [RepairSection(title=s["title"], path=s["path"], pages=s["pages"])
            for s in sections if "\n".join(s["lines"]).strip()]


def build_figures(page_markdown: dict[int, str]) -> list[RepairFigure]:
    """Ricava l'elenco delle figure dal markdown delle pagine."""
    figures: list[RepairFigure] = []
    for number in sorted(page_markdown):
        lines = page_markdown[number].splitlines()
        for i, line in enumerate(lines):
            match = _FIGURE_RE.match(line)
            if not match:
                continue
            labels = _LABELS_RE.match(lines[i + 1]) if i + 1 < len(lines) else None
            count = (sum(1 for part in labels.group(1).split(",") if part.strip())
                     if labels else 0)
            figures.append(RepairFigure(
                page_number=number, caption=(match.group(1) or "no caption").replace("<br>", " "),
                label_count=count))
    return figures


# --- Estrazione e controlli ---------------------------------------------------------------------


def extract_repair(document: DocumentRef, pages: Sequence[RepairPageReport]) -> RepairExtraction:
    """Costruisce l'estrazione di un RN o RI dalle pagine lette; altri tipi danno errore."""
    if document.doc_type not in {DocType.RN, DocType.RI}:
        raise ValueError("RepairExtraction is only for RN and RI")
    if not pages:
        raise ValueError("no pages")
    for expected, report in enumerate(pages, start=1):
        if report.result.page_number != expected:
            raise ValueError(f"page {report.result.page_number}")  # fuori ordine, doppio, buco
    metas = [r.meta for r in pages if r.meta is not None]
    cover = [m for m in metas if m.page_role == "cover"]
    ordered = cover + metas
    part_numbers: list[str] = []
    for meta in ordered:
        for value in meta.part_numbers:
            if value.strip() and value.strip() not in part_numbers:
                part_numbers.append(value.strip())
    code = _most_common([m.document_code for m in metas])
    page_markdown = {r.result.page_number: r.markdown for r in pages if r.markdown is not None}
    texts = [r.result.text for r in pages if r.result.text is not None]
    results = [r.result for r in pages]
    return RepairExtraction(
        doc_type=document.doc_type, pages=results, page_markdown=page_markdown,
        document_code=code,
        issue=_most_common([m.issue for m in cover]) or _most_common([m.issue for m in metas]),
        title=_most_common([m.title for m in cover]) or _most_common([m.title for m in metas]),
        issuer=_most_common([m.issuer for m in metas]),
        detected_type=_detected_type(code, [m.document_type for m in cover],
                                     [m.document_type for m in metas]),
        part_numbers=part_numbers,
        sections=build_sections(page_markdown), figures=build_figures(page_markdown),
        handwriting_pages=[r.result.page_number for r in pages
                           if r.meta is not None and r.meta.handwriting_present],
        illegible_marks=sum(m.illegible_count for m in metas),
        schema_invalid_pages=[r.result.page_number for r in pages
                              if ReasonCode.schema_invalid in r.result.reasons],
        complete=not any(p.outcome == PageOutcome.failed for p in results),
        extractor=EXTRACTOR,
        model=_most_common([t.model for t in texts]),
        prompt_version=next((t.prompt_version for t in texts if t.prompt_version), None))


def check_repair(document: DocumentRef, extraction: RepairExtraction) -> list[CheckResult]:
    """Controlla l'estrazione di un documento di riparazione e restituisce i risultati."""
    failed = [p.page_number for p in extraction.pages if p.outcome == PageOutcome.failed]
    review = [p.page_number for p in extraction.pages if p.outcome == PageOutcome.needs_review]
    checks = [
        CheckResult(name="pages_failed", level=CheckLevel.block, reason=ReasonCode.pages_failed,
                    pages=failed) if failed else
        CheckResult(name="pages_failed", level=CheckLevel.ok, reason=None),
        CheckResult(name="pages_needs_review", level=CheckLevel.needs_review,
                    reason=ReasonCode.fidelity_check_failed, pages=review) if review else
        CheckResult(name="pages_needs_review", level=CheckLevel.ok, reason=None),
    ]
    if extraction.detected_type is not None and extraction.detected_type != document.doc_type:
        checks.append(CheckResult(name="folder_type_mismatch", level=CheckLevel.warning,
                                  reason=None))
    markdowns = [extraction.page_markdown[n] for n in sorted(extraction.page_markdown)]
    if numbering_gaps(markdowns):
        checks.append(CheckResult(name="numbering_gaps", level=CheckLevel.warning, reason=None))
    if issue_consistency(extraction.document_code, extraction.issue, markdowns):
        checks.append(CheckResult(name="issue_consistency", level=CheckLevel.warning,
                                  reason=None))
    return checks


__all__ = [
    "RepairExtraction", "RepairFigure", "RepairSection", "check_repair", "extract_repair",
    "type_from_code",
]
