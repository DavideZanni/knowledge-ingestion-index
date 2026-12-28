"""Controllo di fedeltà di una pagina RN/RI (spec I09 §2.5).

Funzioni pure, senza I/O né log: ricavano un `PageText` dalla trascrizione Markdown, la confrontano
con la prova nativa (`verify_evidence` di I03: inventati, righe saltate, valori spostati) e
aggiungono ciò che I03 non fa: i numeri omessi. Nei risultati compaiono conteggi e codici; i valori
(token omessi o inventati) stanno solo negli oggetti `Finding` e in `omitted`, mai in `detail`.
"""

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from ingestion.extractors.repair_completeness import word_coverage
from ingestion.models import (
    PageOutcome,
    PageProfile,
    PageResult,
    PageSource,
    PageText,
    ReasonCode,
    StepVersion,
    TableCell,
    TextLine,
)
from ingestion.readers.cross_check import normalize_token
from ingestion.readers.pdf import line_key
from ingestion.verify.cross_read import CrossVerdict
from ingestion.verify.evidence import (
    Finding,
    FindingKind,
    extract_candidates,
    verify_evidence,
)

_SEPARATOR_ROW_RE = re.compile(r"^\|[\s:|\-]+\|?$")
_MARKUP_RE = re.compile(
    r"<br\s*/?>|</?u>|</?sup>|</?sub>|\*\*|\[ILLEGIBLE\]|\[FIGURE\]|\[X\]|\[ \]", re.I)
_DECIMAL_RE = re.compile(r"(?<![\w.,])\d+(?:[.,]\d+)+(?!\w)")
_SWAP = str.maketrans({",": ".", ".": ","})
# Testo di aspetto delle firme digitali (firmatario, data, certificato): non è contenuto.
_SIGNATURE_RE = re.compile(
    r"digitally signed|digital unterschrieben|firmato digitalmente|signed by"
    r"|^\s*(datum|date|data)\s*:\s*\d{4}[./-]\d{2}[./-]\d{2}"
    r"|^\s*\d{2}:\d{2}:\d{2}\s*(z|[+-]\d{2}'?\d{2}'?)\s*$"
    r"|\bDN\s*:|\bCN\s*=|\bOU\s*=|@[\w.-]+\.\w+",
    re.I)


def _clean(text: str) -> str:
    text = _MARKUP_RE.sub(" ", text).replace("\\|", "|")
    return " ".join(text.split())


def _squash(text: str) -> str:
    return "".join(normalize_token(text).split()).upper()


def _norm(text: str) -> str:
    return " ".join(text.split()).casefold()


@dataclass
class ParsedMarkdown:
    """Markdown di una pagina scomposto in testo, testo da controllare e righe di figura."""
    text: PageText                 # la trascrizione intera (righe, celle, righe di figura)
    check: PageText                # come `text`, senza le righe di figura (mai provabili)
    figure_lines: list[str]
    body_lines: list[str]
    flat: str = field(repr=False)  # tutto il testo pulito, per i confronti senza spazi


def parse_markdown(page_number: int, markdown: str, *, step: StepVersion, model: str,
                   prompt_version: str) -> ParsedMarkdown:
    """Righe di tabella → `cells`; altre righe → `lines`; righe `>` (figure) a parte."""
    lines: list[TextLine] = []
    body: list[str] = []
    cells: list[TableCell] = []
    figure: list[str] = []
    table_index, row, in_table = -1, 0, False
    for raw in (markdown or "").splitlines():
        s = raw.strip()
        if not s:
            in_table = False
            continue
        if s.startswith("|"):
            if _SEPARATOR_ROW_RE.match(s):
                continue
            if not in_table:
                table_index, row, in_table = table_index + 1, 0, True
            parts = [p for p in re.split(r"(?<!\\)\|", s.strip("|"))]
            for col, part in enumerate(parts):
                cell = _clean(part)
                if cell:
                    cells.append(TableCell(table_index=table_index, row=row, col=col,
                                           text=cell, bbox=None))
            row += 1
            continue
        in_table = False
        if s.startswith(">"):
            text = _clean(s.lstrip(">"))
            if text:
                figure.append(text)
            continue
        text = _clean(s.lstrip("#"))
        if text:
            lines.append(TextLine(text=text, bbox=None))
            body.append(text)

    def make(extra: list[TextLine]) -> PageText:
        return PageText(page_number=page_number, source=PageSource.visual, reader=step,
                        lines=[*lines, *extra], cells=cells, model=model,
                        prompt_version=prompt_version)

    flat = " ".join([*body, *figure, *(c.text for c in cells)])
    return ParsedMarkdown(text=make([TextLine(text=t, bbox=None) for t in figure]),
                          check=make([]), figure_lines=figure, body_lines=body, flat=flat)


# --- Prova ------------------------------------------------------------------------------------


def _proof_texts(proof: PageText, profile: PageProfile) -> tuple[list[str], list[str]]:
    """(testi da provare, testi delle intestazioni): firme e righe ripetute tolte dai primi."""
    repeated = set(profile.repeated_lines)
    boiler = [t for t in proof.header_footer]
    texts: list[str] = []
    for ln in proof.lines:
        if line_key(ln.text) in repeated:
            boiler.append(ln.text)
        elif not _SIGNATURE_RE.search(ln.text):
            texts.append(ln.text)
    texts.extend(c.text for c in proof.cells if not _SIGNATURE_RE.search(c.text))
    return texts, boiler


SCAN_MIN_IMAGE_COVER = 0.5
SCAN_MAX_TEXT_CHARS = 50   # come la soglia di pagina con testo del lettore PDF (DI02-2)


def text_only_over_scan(layer: PageText, profile: PageProfile) -> bool:
    """Scansione con sopra solo il testo di una firma digitale o di un'intestazione: quel testo non
    dice niente della pagina, che va provata con la seconda lettura come ogni scansione."""
    if profile.image_cover < SCAN_MIN_IMAGE_COVER:
        return False
    texts, _boiler = _proof_texts(layer, profile)
    return sum(not ch.isspace() for t in texts for ch in t) < SCAN_MAX_TEXT_CHARS


def _proof_squashed(proof: PageText) -> str:
    parts = [ln.text for ln in proof.lines] + [c.text for c in proof.cells] + proof.header_footer
    return "".join(_squash(p) for p in parts)


def _fix_separators(check: PageText, proof_sq: str) -> tuple[PageText, int]:
    """Comportamento di oggi (`format_changed`): un decimale scritto con l'altro separatore non è
    un rilievo. Si riporta alla forma della prova e si conta."""
    count = 0

    def fix(match: re.Match[str]) -> str:
        nonlocal count
        token = match.group(0)
        if _squash(token) in proof_sq:
            return token
        swapped = token.translate(_SWAP)
        if _squash(swapped) in proof_sq:
            count += 1
            return swapped
        return token

    lines = [TextLine(text=_DECIMAL_RE.sub(fix, ln.text), bbox=None) for ln in check.lines]
    cells = [c.model_copy(update={"text": _DECIMAL_RE.sub(fix, c.text)}) for c in check.cells]
    return check.model_copy(update={"lines": lines, "cells": cells}), count


def find_omitted(texts: Sequence[str], boiler: Sequence[str], flat: str) -> list[str]:
    """Dati critici della prova (candidati di I03, regole D-46) assenti dalla trascrizione, tolte
    le intestazioni ripetute (anche frammenti) e le firme. Confronto senza spazi."""
    flat_sq = _squash(flat)
    boiler_sq = [b for b in (_squash(t) for t in boiler) if b]
    seen: set[str] = set()
    omitted: list[str] = []
    for text in texts:
        for token in extract_candidates(text):
            key = _squash(token)
            if key in seen:
                continue
            seen.add(key)
            if any(key in b for b in boiler_sq):
                continue
            if key in flat_sq or _squash(token.translate(_SWAP)) in flat_sq:
                continue
            omitted.append(token)
    return omitted


def _headers_in_body(page_number: int, body: Sequence[str], known_headers: Sequence[str],
                     repeated: Sequence[str], known: Sequence[Finding]) -> list[Finding]:
    """Regola 2 di I05: una riga del corpo uguale a un'intestazione è un rilievo anche se
    unica. Se I03 ha già un rilievo su quella riga non si raddoppia."""
    real = {k for k in (_norm(t) for t in known_headers) if k}
    keys = set(repeated)

    def covers(f: Finding, line: str) -> bool:
        if not f.value or f.page_number != page_number:
            return False
        value, norm_line = _norm(f.value), _norm(line)
        return value == norm_line or (len(value) >= 4 and value in norm_line.split())

    return [Finding(kind=FindingKind.header_out_of_place, page_number=page_number, value=t,
                    field_path=None, location=None)
            for t in body
            if (_norm(t) in real or line_key(t) in keys) and not any(covers(f, t) for f in known)]


# --- Giudizio sulla pagina ----------------------------------------------------------------------


@dataclass
class PageJudgement:
    """Giudizio su una pagina: risultato, anomalie trovate e valori omessi."""
    result: PageResult
    findings: list[Finding]
    omitted: list[str]
    detail: dict[str, str]


def judge_page(page_number: int, profile: PageProfile, proof: PageText | None,
               native_text: PageText | None, markdown: str, *, step: StepVersion, model: str,
               prompt_version: str, cross: CrossVerdict | None = None) -> PageJudgement:
    """`cross`: la seconda lettura (D-115), usata solo quando manca la prova nativa."""
    parsed = parse_markdown(page_number, markdown, step=step, model=model,
                            prompt_version=prompt_version)
    detail: dict[str, str] = {}
    findings: list[Finding] = []
    omitted: list[str] = []
    reviewed = False
    cross_proven = False
    if not markdown.strip():
        detail["model_text"] = "empty"
        reviewed = True
    known_headers: list[str] = []
    for layer in (proof, native_text):
        if layer is not None:
            known_headers.extend(layer.header_footer)
    if proof is None or (not proof.lines and not proof.cells):
        # Mai `visual` pulita senza prova (RK-07): la seconda lettura concorde è la prova.
        cross_proven = cross is not None and cross.agree
        detail["proof"] = "cross_read" if cross_proven else "unavailable"
        if cross is not None:
            detail.update(cross.detail())
        reviewed = reviewed or not cross_proven
    else:
        proof_sq = _proof_squashed(proof)
        check, changed = _fix_separators(parsed.check, proof_sq)
        if changed:
            detail["format_changed"] = str(changed)
        verdict = verify_evidence(page_number, proof, check, [],
                                  model_saw_text=native_text is not None)
        findings = list(verdict.findings)
        texts, boiler = _proof_texts(proof, profile)
        known_headers.extend(boiler)
        omitted = find_omitted(texts, boiler, parsed.flat)
        if omitted:
            detail["omitted"] = str(len(omitted))
        figure_unverified = sum(
            1 for line in parsed.figure_lines for tok in extract_candidates(line)
            if _squash(tok) not in proof_sq)
        if figure_unverified:
            detail["figure_unverified"] = str(figure_unverified)  # non manda in revisione (DI09-6)
        coverage = word_coverage(parsed.flat, texts)
        if coverage is not None:
            detail["word_coverage"] = f"{coverage:.4f}"
        reviewed = reviewed or bool(findings) or bool(omitted)
    misplaced = _headers_in_body(page_number, parsed.body_lines, known_headers,
                                 profile.repeated_lines, findings)
    if misplaced:
        findings.extend(misplaced)
        detail["header_in_lines"] = str(len(misplaced))
        reviewed = True
    for kind, count in Counter(f.kind.value for f in findings).items():
        detail[f"finding.{kind}"] = str(count)
    if reviewed:
        result = PageResult(page_number=page_number, outcome=PageOutcome.needs_review,
                            reasons=[ReasonCode.fidelity_check_failed], text=parsed.text)
    else:
        result = PageResult(page_number=page_number,
                            outcome=PageOutcome.cross_checked if cross_proven
                            else PageOutcome.visual, reasons=[], text=parsed.text)
    return PageJudgement(result=result, findings=findings, omitted=omitted, detail=detail)


__all__ = ["PageJudgement", "ParsedMarkdown", "find_omitted", "judge_page", "parse_markdown",
           "text_only_over_scan"]
