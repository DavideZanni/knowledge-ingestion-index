"""Controlli di completezza di RN e RI (spec I09 §2.6, DI09-8 A): avvisi, senza soglie.

Porting di `indexing/operators/repair/quality.py`. Funzioni pure: restituiscono numeri e codici
(`issue_record_letter`, ...), mai testo del documento.
"""

import re
from collections import defaultdict
from collections.abc import Iterable, Sequence

_WORD_RE = re.compile(r"[^\W_]{2,}")
_MARKUP_RE = re.compile(r"<br\s*/?>|</?u>|</?sup>|\*\*|\[FIGURE\]|\[ILLEGIBLE\]", re.I)
_HYPHEN_BREAK_RE = re.compile(r"(\w)-\s*\n\s*(\w)")
_HEADING_NUM_RE = re.compile(r"^#{1,6}\s+(\d+(?:\.\d+)*)[\s.]")
_ROW_NUM_RE = re.compile(r"^\|\s*(?:\*\*)?(\d+(?:\.\d+)+)(?:\*\*)?(?:\s|<br>|\|)")
_ISSUE_ROW_RE = re.compile(r"^\|\s*([0-9O]{1,2})\s*(?:<br>[^|]*)?\|", re.I)
_ISSUE_HEADER_RE = re.compile(r"issue|edizione|revision|ausgabe", re.I)
_RECORD_TITLE_RE = re.compile(
    r"issue[\s-]*status record|edizione delle registrazioni|revision record", re.I)


def words_of(text: str) -> set[str]:
    """Le parole distinte di un testo, senza i segni del Markdown."""
    text = re.sub(r"<br\s*/?>", "\n", text or "", flags=re.I)
    text = _HYPHEN_BREAK_RE.sub(r"\1\2", text)
    return {w.lower() for w in _WORD_RE.findall(_MARKUP_RE.sub(" ", text))}


def word_coverage(transcription: str, source_texts: Iterable[str]) -> float | None:
    """Quota delle parole distinte del livello testo presenti nella trascrizione. `source_texts`
    è già filtrato (firme e intestazioni tolte). Nessuna soglia: il valore è solo riportato."""
    source: set[str] = set()
    for text in source_texts:
        source |= words_of(text)
    if not source:
        return None
    return round(1 - len(source - words_of(transcription)) / len(source), 4)


def numbering_gaps(markdowns: Iterable[str]) -> list[str]:
    """Fratelli mancanti nella numerazione gerarchica (4.2.1, 4.2.3 → 4.2.2). Nei documenti
    bilingui si usa l'unione delle due copie."""
    children: dict[str, set[int]] = defaultdict(set)
    for markdown in markdowns:
        for line in (markdown or "").splitlines():
            match = _HEADING_NUM_RE.match(line) or _ROW_NUM_RE.match(line.strip())
            if not match:
                continue
            parts = match.group(1).split(".")
            for depth in range(1, len(parts) + 1):
                children[".".join(parts[:depth - 1])].add(int(parts[depth - 1]))
    gaps: list[str] = []
    for parent, numbers in sorted(children.items()):
        if not parent or len(numbers) < 2:
            continue  # il livello più alto è libero (copertina, registro delle issue)
        gaps.extend(f"{parent}.{n}" for n in range(1, max(numbers)) if n not in numbers)
    return gaps


def _issue_records(markdowns: Sequence[str]) -> list[str]:
    issues: list[str] = []
    state = "before"  # before → heading → table → done
    for markdown in markdowns:
        if state == "table":
            first_row = next((ln for ln in (markdown or "").splitlines()
                              if ln.strip().startswith("|")), "")
            if not _ISSUE_HEADER_RE.search(first_row):
                break
        for line in (markdown or "").splitlines():
            stripped = line.strip()
            if state == "before":
                if _RECORD_TITLE_RE.search(line):
                    state = "heading"
                continue
            if state == "heading" and stripped.startswith("|"):
                state = "table"
            if state == "table":
                if not stripped.startswith("|"):
                    if stripped:
                        state = "done"
                    continue
                match = _ISSUE_ROW_RE.match(stripped)
                if match:
                    issues.append(match.group(1))
        if state == "done":
            break
    return issues


def issue_consistency(document_code: str | None, issue: str | None,
                      markdowns: Sequence[str]) -> list[str]:
    """Codici dei rilievi sull'issue: `issue_record_letter`, `issue_record_mismatch`,
    `code_issue_mismatch`."""
    findings: list[str] = []
    records = _issue_records(markdowns)
    if any(not v.isdigit() for v in records):
        findings.append("issue_record_letter")
    if records and issue:
        last = records[-1].upper().replace("O", "0")
        if last.lstrip("0") != str(issue).lstrip("0"):
            findings.append("issue_record_mismatch")
    if document_code and issue and not re.search(
            rf"[-\s]0?{re.escape(str(issue).lstrip('0'))}$", document_code):
        findings.append("code_issue_mismatch")
    return findings


__all__ = ["issue_consistency", "numbering_gaps", "word_coverage"]
