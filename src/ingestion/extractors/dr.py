"""Estrattore del DR e della procedura (spec I06, approvata col gate_design D-54).

DR: prima il codice, poi il modello (02 §5.3). Il codice trova serial, task e allegati e controlla
ogni valore restituito dal modello contro il livello testo; il modello compone le righe
(S/N x condizione) e propone le decisioni. La prova è `same_source` (DI06-5 B): dimostra che un
valore sta nel testo, non che l'associazione S/N-condizione-decisione sia giusta.
Procedura: nessun modello, testo certo dal file DOCX (R-P5). Il testo dei documenti non entra mai
in log o repr (R-D14)."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Literal

from pydantic import Field

from ingestion.llm import (
    ModelClient,
    ModelMessage,
    ModelPermanentError,
    ModelRequest,
    ModelSchemaError,
    ModelSettings,
    ModelTemporaryError,
    ModelText,
)
from ingestion.models import (
    INDEPENDENCE_FOR_TEXT_LAYER,
    CheckLevel,
    CheckResult,
    Contract,
    DocumentRef,
    DrAttachment,
    DrDecision,
    DrDoc,
    DrHeader,
    DrRecommendation,
    Evidence,
    EvidenceSource,
    EvidenceStatus,
    EvidenceSubject,
    FileStatus,
    Location,
    PageOutcome,
    PageResult,
    PageSource,
    PageText,
    ProcedureDoc,
    ProcedureFigure,
    ProcedureSection,
    ProcedureTable,
    ReasonCode,
    StepVersion,
    TextLine,
)
from ingestion.readers.doc import READER as DOC_READER
from ingestion.readers.doc import LegacyDoc
from ingestion.readers.docx import READER as DOCX_READER
from ingestion.readers.docx import DocxContent, DocxParagraph, is_heading_style
from ingestion.verify.numbers import DASH_RE

EXTRACTOR = StepVersion(name="dr", version="0")
PROCEDURE_EXTRACTOR = StepVersion(name="dr_procedure", version="1")
PROMPT_VERSION = "dr-3"
PROMPT_FILE = Path(__file__).resolve().parents[3] / "prompts" / "dr" / f"system_{PROMPT_VERSION}.md"

# Forme provvisorie (R-D3, R-D7, R-P2): campione di 6 DR e 4 DOCX.
SERIAL_RE = re.compile(r"(?=[A-Z0-9]*[A-Z])(?=[A-Z0-9]*\d)[A-Z0-9]{8}")
ATTACHMENT_RE = re.compile(r"[\w\-.]+\.(?:pdf|docx?|xlsx?|zip)(?![\w])", re.IGNORECASE)
MIN_QUOTE_CHARS = 3  # una citazione più corta non prova nulla (provvisorio)
TITLE_MAX_CHARS = 120
TITLE_MATCH_RATIO = 0.85
MIN_TITLE_CHARS = 8
_EDGE = ".,;:()[]{}\"'!?"
_SPACES_RE = re.compile(r"[\s   ]+")
_KEYWORDS: tuple[tuple[re.Pattern[str], DrDecision], ...] = (
    (re.compile(r"\breject\b", re.I), DrDecision.reject),
    (re.compile(r"\baccept[\s\-]+as[\s\-]+is\b", re.I), DrDecision.accept_as_is),
    (re.compile(r"\brepair\b", re.I), DrDecision.repair),
    (re.compile(r"\breplace\b", re.I), DrDecision.repair),  # DI06-4 A: replace -> repair
)
_LABELS = (("warning:", "warning"), ("caution:", "caution"), ("note:", "note"))


def load_prompt() -> str:
    """Legge e restituisce il testo del prompt DR dal file."""
    return PROMPT_FILE.read_text(encoding="utf-8")


# --- Normalizzazione ----------------------------------------------------------------------------


def _canon(text: str) -> str:
    return _SPACES_RE.sub(" ", DASH_RE.sub("-", text)).strip().casefold()


def _normalize_serial(value: str) -> str:
    return _SPACES_RE.sub("", value).upper()


def _alnum(text: str) -> str:
    return re.sub(r"[\W_]+", "", text).casefold()


def _quoted(value: str, full: str) -> bool:
    """La citazione sta nel testo ed è abbastanza lunga da provare qualcosa."""
    needle = _canon(value)
    return len(needle) >= MIN_QUOTE_CHARS and needle in full


def _serial_in_words(serial: str, words: Sequence[str]) -> bool:
    """Il S/N coincide con una o più parole consecutive intere (spazi interni ammessi), mai con un
    pezzo di parola o con un tratto a cavallo di due S/N."""
    for start in range(len(words)):
        joined = ""
        for word in words[start:start + 4]:
            joined += word
            if joined == serial:
                return True
            if not serial.startswith(joined):
                break
    return False


def _page_text(page: PageResult) -> str:
    if page.text is None:
        return ""
    return " ".join(line.text for line in page.text.lines)


# --- Risultato ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class DrFinding:
    """Valore da verificare a mano. Contiene testo del documento: mai in log né in repr."""

    check: str
    value: str = field(repr=False)
    page: int | None = None


@dataclass(frozen=True)
class DrResult:
    """Esito dell'estrazione di un DR: documento, controlli ed evidenze."""
    doc: DrDoc | None = field(repr=False)
    checks: list[CheckResult]
    evidence: list[Evidence] = field(repr=False)
    findings: list[DrFinding] = field(repr=False)
    file_status: FileStatus
    reasons: list[ReasonCode]


# --- Uscita del modello -------------------------------------------------------------------------


class _ModelHeader(Contract):
    engine_model: str | None = None
    part: str | None = None
    ata: str | None = None
    serials: list[str] = Field(default_factory=list)


class _ModelRow(Contract):
    serial_original: str | None = None
    condition_no: int | None = None
    condition_quote: str
    decision: Literal["reject", "accept_as_is", "repair", "replace"] | None = None
    decision_quote: str | None = None
    task_refs: list[str] = Field(default_factory=list)
    page_number: int = Field(ge=1)


class _ModelDr(Contract):
    header: _ModelHeader
    rows: list[_ModelRow]


def _model_input(pages: Sequence[PageResult]) -> str:
    parts: list[str] = []
    for page in pages:
        if page.text is None:
            continue
        parts.append(f"=== PAGE {page.page_number} ===")
        parts.extend(line.text for line in page.text.lines)
        if page.text.header_footer:
            parts.append(f"--- PAGE {page.page_number} HEADER/FOOTER ---")
            parts.extend(page.text.header_footer)
    return "\n".join(parts)


# --- Estrazione del DR --------------------------------------------------------------------------


def _fail(status: FileStatus, reason: ReasonCode, level: CheckLevel) -> DrResult:
    return DrResult(doc=None, checks=[CheckResult(name="model", level=level, reason=reason)],
                    evidence=[], findings=[], file_status=status, reasons=[reason])


def _keyword_decision(quote: str) -> DrDecision | None:
    for pattern, decision in _KEYWORDS:
        if pattern.search(quote):
            return decision
    return None


def _page_of_quote(quote: str, pages: Sequence[PageResult], model_page: int) -> int:
    """Pagina in cui la citazione sta per intero, preferendo quella dichiarata dal modello."""
    needle = _canon(quote)
    ordered = sorted(pages, key=lambda p: p.page_number != model_page)
    for page in ordered:
        if needle in _canon(_page_text(page)):
            return page.page_number
    return model_page


def _build_recommendation(raw: _ModelRow, pages: Sequence[PageResult], full: str,
                          first_page: int) -> DrRecommendation:
    page_numbers = {p.page_number for p in pages}
    page = raw.page_number if raw.page_number in page_numbers else first_page
    quote_ok = raw.decision_quote is not None and _quoted(raw.decision_quote, full)
    decision: DrDecision | None = None
    source: Literal["keyword", "model", "none"] = "none"
    if quote_ok and raw.decision_quote is not None:
        decision = _keyword_decision(raw.decision_quote)
        if decision is not None:
            source = "keyword"
        page = _page_of_quote(raw.decision_quote, pages, page)
    if decision is None and raw.decision is not None:
        decision = DrDecision.repair if raw.decision == "replace" else DrDecision(raw.decision)
        source = "model"
    serial = _normalize_serial(raw.serial_original) if raw.serial_original is not None else None
    return DrRecommendation(
        serial=serial, serial_original=raw.serial_original, condition_no=raw.condition_no,
        condition_quote=raw.condition_quote, decision=decision, decision_source=source,
        decision_quote=raw.decision_quote, task_refs=list(raw.task_refs), page_number=page)


def _dedupe(rows: list[DrRecommendation]) -> list[DrRecommendation]:
    seen: set[tuple] = set()
    out: list[DrRecommendation] = []
    for rec in rows:
        key = (rec.serial, rec.condition_no, _canon(rec.condition_quote), rec.decision,
               rec.decision_quote and _canon(rec.decision_quote))
        if key not in seen:
            seen.add(key)
            out.append(rec)
    return out


def _attachments(pages: Sequence[PageResult]) -> list[DrAttachment]:
    found: dict[tuple[str, int], DrAttachment] = {}
    for page in pages:
        if page.text is None:
            continue
        for line in page.text.lines:
            for match in ATTACHMENT_RE.findall(line.text):
                found.setdefault((match, page.page_number),
                                 DrAttachment(cited=match, cited_page=page.page_number))
    return list(found.values())


def extract_dr(document: DocumentRef, pages: Sequence[PageResult], client: ModelClient,
               settings: ModelSettings) -> DrResult:
    """Tutti i guasti del modello diventano un esito; solo un errore di programmazione solleva
    (e `ModelSettingsError`, che è un errore di configurazione)."""
    texted = [p for p in pages if p.text is not None and p.text.lines]
    if not texted:
        return _fail(FileStatus.blocked, ReasonCode.no_text, CheckLevel.block)
    request = ModelRequest(
        system=load_prompt(),
        messages=[ModelMessage(role="user", blocks=[ModelText(text=_model_input(pages))])],
        purpose="dr_extract")
    try:
        raw: _ModelDr = client.call_json(request, _ModelDr).value
    except ModelTemporaryError:
        return _fail(FileStatus.failed_technical, ReasonCode.model_unavailable, CheckLevel.block)
    except ModelPermanentError as exc:
        if exc.kind == "refusal":
            return _fail(FileStatus.needs_review, ReasonCode.model_refused,
                         CheckLevel.needs_review)
        return _fail(FileStatus.failed_technical, ReasonCode.model_request_rejected,
                     CheckLevel.block)
    except ModelSchemaError:
        return _fail(FileStatus.blocked, ReasonCode.schema_invalid, CheckLevel.block)

    full = _canon(" ".join(_page_text(p) for p in pages))
    first_page = min(p.page_number for p in texted)
    rows = _dedupe([_build_recommendation(r, pages, full, first_page) for r in raw.rows])
    header = DrHeader(
        engine_model=raw.header.engine_model, part=raw.header.part, ata=raw.header.ata,
        serials=[_normalize_serial(s) for s in raw.header.serials])
    doc = DrDoc(pages=list(pages), header=header, recommendations=rows,
                attachments=_attachments(pages), extractor=EXTRACTOR, model=settings.model_id,
                prompt_version=PROMPT_VERSION)
    checks, findings, evidence = _analyze(document, doc)
    blocking = [c for c in checks if c.level in {CheckLevel.needs_review, CheckLevel.block}]
    reasons = list(dict.fromkeys(c.reason for c in blocking if c.reason is not None))
    status = FileStatus.needs_review if blocking else FileStatus.ok
    return DrResult(doc=doc, checks=checks, evidence=evidence, findings=findings,
                    file_status=status, reasons=reasons)


# --- Controlli del tipo (02 §5.4) ---------------------------------------------------------------


def _code_serials(doc: DrDoc, document: DocumentRef) -> list[str]:
    """S/N che il codice trova nel testo (R-D4): parole di 8 caratteri alfanumerici nel formato."""
    own = _normalize_serial(document.doc_code)
    found: dict[str, None] = {}
    for page in doc.pages:
        for word in _SPACES_RE.split(_page_text(page)):
            candidate = word.strip(_EDGE).upper()
            if SERIAL_RE.fullmatch(candidate) and candidate != own:
                found.setdefault(candidate)
    return list(found)


def _analyze(document: DocumentRef, doc: DrDoc
             ) -> tuple[list[CheckResult], list[DrFinding], list[Evidence]]:
    checks: list[CheckResult] = []
    findings: list[DrFinding] = []
    evidence: list[Evidence] = []
    full = _canon(" ".join(_page_text(p) for p in doc.pages))
    words = [w.strip(_EDGE).upper()
             for p in doc.pages for w in _SPACES_RE.split(_page_text(p)) if w.strip(_EDGE)]
    source = EvidenceSource.text_layer_pdfium
    grade = INDEPENDENCE_FOR_TEXT_LAYER[source]

    def prove(subject: EvidenceSubject, original: str, normalized: str, found: bool, page: int,
              path: str) -> None:
        evidence.append(Evidence(
            subject=subject, value_original=original, value_normalized=normalized,
            status=EvidenceStatus.verified if found else EvidenceStatus.unverified,
            evidence_source=source, independence=grade,
            location=Location(page_number=page, bbox=None, cell=None, field_path=path)))
        if not found:
            findings.append(DrFinding(check=path.rsplit(".", 1)[-1], value=original, page=page))
            checks.append(CheckResult(name=f"fidelity:{path}", level=CheckLevel.needs_review,
                                      reason=ReasonCode.fidelity_check_failed, pages=[page]))

    for i, rec in enumerate(doc.recommendations):
        base = f"recommendations[{i}]"
        if rec.serial_original is not None and rec.serial is not None:
            prove(EvidenceSubject.token, rec.serial_original, rec.serial,
                  _serial_in_words(rec.serial, words), rec.page_number, f"{base}.serial")
        if rec.serial is None or not SERIAL_RE.fullmatch(rec.serial):
            findings.append(DrFinding(check="serial_format", value=rec.serial_original or "",
                                      page=rec.page_number))
            checks.append(CheckResult(name=f"serial_format:{base}", level=CheckLevel.needs_review,
                                      reason=ReasonCode.fidelity_check_failed,
                                      pages=[rec.page_number]))
        prove(EvidenceSubject.field, rec.condition_quote, _canon(rec.condition_quote),
              _quoted(rec.condition_quote, full), rec.page_number,
              f"{base}.condition_quote")
        if rec.decision_quote is not None:
            prove(EvidenceSubject.field, rec.decision_quote, _canon(rec.decision_quote),
                  _quoted(rec.decision_quote, full), rec.page_number,
                  f"{base}.decision_quote")
        for ref in rec.task_refs:
            prove(EvidenceSubject.token, ref, _canon(ref), _quoted(ref, full),
                  rec.page_number, f"{base}.task_ref")
        if rec.decision is None or rec.decision_source == "model":
            checks.append(CheckResult(name=f"decision:{base}", level=CheckLevel.needs_review,
                                      reason=ReasonCode.decision_missing,
                                      pages=[rec.page_number]))
            findings.append(DrFinding(check="decision", value=rec.decision_quote or "",
                                      page=rec.page_number))

    for header_serial in doc.header.serials:
        if not _serial_in_words(header_serial, words):
            findings.append(DrFinding(check="header_serial", value=header_serial))
            checks.append(CheckResult(name="fidelity:header.serials", level=CheckLevel.needs_review,
                                      reason=ReasonCode.fidelity_check_failed))

    # R-D6: stessa condizione dello stesso S/N con decisioni diverse.
    by_condition: dict[tuple, set[DrDecision | None]] = {}
    for rec in doc.recommendations:
        by_condition.setdefault((rec.serial, rec.condition_no, _canon(rec.condition_quote)),
                                set()).add(rec.decision)
    conflicts = [key for key, decisions in by_condition.items() if len(decisions) > 1]
    if conflicts:
        checks.append(CheckResult(name="conflict", level=CheckLevel.needs_review,
                                  reason=ReasonCode.fidelity_check_failed))
        findings.extend(DrFinding(check="conflict", value=str(key[0])) for key in conflicts)

    # R-D4: ogni S/N trovato dal codice deve comparire in almeno una riga.
    covered = {rec.serial for rec in doc.recommendations}
    missing = [s for s in _code_serials(doc, document) if s not in covered]
    if missing:
        checks.append(CheckResult(name="coverage", level=CheckLevel.needs_review,
                                  reason=ReasonCode.fidelity_check_failed))
        findings.extend(DrFinding(check="coverage", value=s) for s in missing)
    else:
        checks.append(CheckResult(name="coverage", level=CheckLevel.ok, reason=None))

    # R-D10: codice del nome contro il titolo (intestazione o corpo); discordanza = avviso.
    haystack = _alnum(" ".join(
        [_page_text(p) for p in doc.pages]
        + [h for p in doc.pages if p.text for h in p.text.header_footer]))
    code_ok = _alnum(document.doc_code) in haystack
    checks.append(CheckResult(name="code", level=CheckLevel.ok if code_ok else CheckLevel.warning,
                              reason=None))
    return checks, findings, evidence


def check_dr(document: DocumentRef, doc: DrDoc,
             inventory: Sequence["ProcedureEntry"] | None = None) -> list[CheckResult]:
    """Esegue i controlli su un DR; con l'inventario verifica anche i link alle procedure."""
    checks, _, _ = _analyze(document, doc)
    if inventory is not None:
        links = link_dr_procedures(doc, inventory)
        missing = [link.cited_page for link in links if link.match == "none"]
        checks.append(CheckResult(
            name="attachments", level=CheckLevel.warning if missing else CheckLevel.ok,
            reason=None, pages=sorted(set(missing))))
    return checks


# --- Collegamento DR - procedura (C6, DI06-8) ---------------------------------------------------


@dataclass(frozen=True)
class ProcedureEntry:
    """Una procedura presente nell'inventario (il chiamante lo fornisce: nessun accesso a S3)."""

    ref: DocumentRef
    title: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class DrLink:
    """Collegamento tra una procedura citata in un DR e la procedura dell'inventario."""
    cited: str = field(repr=False)
    cited_page: int
    match: Literal["code", "title", "none"]
    procedure_key: str | None
    level: CheckLevel


def _stem(name: str) -> str:
    return _alnum(re.sub(r"\.\w{1,5}$", "", name))


def _similar(a: str, b: str) -> bool:
    if min(len(a), len(b)) < MIN_TITLE_CHARS:
        return False
    return SequenceMatcher(None, a, b).ratio() >= TITLE_MATCH_RATIO


def link_dr_procedures(dr: DrDoc, procedures: Sequence[ProcedureEntry]) -> list[DrLink]:
    """Per ogni allegato citato: la procedura collegata. `title` è un legame debole; l'estensione
    citata si ignora."""
    links: list[DrLink] = []
    for attachment in dr.attachments:
        stem = _stem(attachment.cited)
        match: Literal["code", "title", "none"] = "none"
        key: str | None = None
        for entry in procedures:
            code = _alnum(entry.ref.doc_code)
            if code and code in stem:
                match, key = "code", entry.ref.document_key
                break
        if match == "none":
            for entry in procedures:
                names = [_alnum(entry.title)] if entry.title else []
                names.append(_stem(entry.ref.source.key.rsplit("/", 1)[-1]))
                if any(_similar(stem, n) for n in names):
                    match, key = "title", entry.ref.document_key
                    break
        links.append(DrLink(
            cited=attachment.cited, cited_page=attachment.cited_page, match=match,
            procedure_key=key, level=CheckLevel.ok if match == "code" else CheckLevel.warning))
    return links


# --- Procedura DOCX (C4) ------------------------------------------------------------------------


def _label_kind(text: str) -> Literal["warning", "caution", "note"] | None:
    lowered = text.lstrip().casefold()
    for prefix, kind in _LABELS:
        if lowered.startswith(prefix):
            return kind  # type: ignore[return-value]
    return None


def is_procedure_title(par: DocxParagraph, use_styles: bool) -> bool:
    """True se il paragrafo è un titolo di sezione della procedura DR (anche per il Markdown)."""
    text = par.text.strip()
    if not text or _label_kind(text):
        return False
    if use_styles:
        return is_heading_style(par.style)
    if len(text) >= TITLE_MAX_CHARS:
        return False
    return (par.bold or (text.endswith(":") and not text.startswith("("))
            or par.num_level == 0)


def extract_procedure(document: DocumentRef, content: DocxContent, *,
                      reader=DOCX_READER) -> ProcedureDoc:
    """Sezioni da stili di titolo se ci sono; altrimenti da grassetto, due punti o numerazione di
    livello 0 (R-P2, soglie provvisorie). Ricaduta: una sola sezione, mai documento vuoto."""
    use_styles = any(is_heading_style(p.style) and p.text.strip() for p in content.paragraphs)
    sections: list[ProcedureSection] = []
    current: dict | None = None
    sections_at: list[int] = [0]

    def close() -> None:
        nonlocal current
        if current is not None:
            sections.append(ProcedureSection(**current))
            current = None

    for par in content.paragraphs:
        text = par.text.strip()
        if text:
            kind = _label_kind(text)
            if is_procedure_title(par, use_styles):
                close()
                current = {"title": text, "kind": "section", "paragraphs": []}
            elif kind is not None:
                if current is None or current["kind"] != kind:
                    close()
                    current = {"title": None, "kind": kind, "paragraphs": []}
                current["paragraphs"].append(text)
            else:
                if current is None or current["kind"] != "section":
                    close()
                    current = {"title": None, "kind": "section", "paragraphs": []}
                current["paragraphs"].append(text)
        sections_at.append(len(sections) + (1 if current is not None else 0) - 1)
    close()
    if not sections:
        sections.append(ProcedureSection(title=None, kind="section", paragraphs=[]))

    def section_of(after_paragraph: int) -> int:
        index = sections_at[min(after_paragraph, len(sections_at) - 1)]
        return min(max(index, 0), len(sections) - 1)

    tables = [ProcedureTable(section_index=section_of(t.after_paragraph), rows=t.rows)
              for t in content.tables]
    figures = [ProcedureFigure(index=i, format=f.format, size_bytes=f.size_bytes,
                               sha256=f.sha256, after_paragraph=f.after_paragraph)
               for i, f in enumerate(content.figures)]
    extras = [*content.headers, *content.footers]
    pages = []
    for i, section in enumerate(sections, start=1):
        lines = ([section.title] if section.title else []) + section.paragraphs
        page_text = PageText(
            page_number=i, source=PageSource.native, reader=reader,
            lines=[TextLine(text=t, bbox=None) for t in lines],
            header_footer=extras if i == 1 else [])
        pages.append(PageResult(page_number=i, outcome=PageOutcome.native, text=page_text))
    return ProcedureDoc(pages=pages, sections=sections, tables=tables, figures=figures,
                        extractor=PROCEDURE_EXTRACTOR)


def procedure_from_legacy(document: DocumentRef, legacy: LegacyDoc) -> ProcedureDoc:
    """Converte il testo estratto offline dal .doc nello stesso contratto usato per il DOCX."""
    if legacy.paragraphs:
        content = DocxContent(
            paragraphs=[DocxParagraph(text=text, bold=False, style=None, num_level=None)
                        for text in legacy.paragraphs],
            tables=[], figures=[], headers=[], footers=[])
        doc = extract_procedure(document, content, reader=DOC_READER)
        if legacy.incomplete:
            pages = [page.model_copy(update={
                "outcome": PageOutcome.needs_review,
                "reasons": [ReasonCode.conversion_required],
            }) for page in doc.pages]
        else:
            pages = doc.pages
        return doc.model_copy(update={
            "legacy_format": "doc",
            "legacy_incomplete": legacy.incomplete,
            "pages": pages,
        })
    reason = legacy.reason or ReasonCode.no_text
    page = PageResult(page_number=1, outcome=PageOutcome.failed, reasons=[reason], text=None)
    return ProcedureDoc(pages=[page], sections=[], tables=[], figures=[], legacy_format="doc",
                        extractor=PROCEDURE_EXTRACTOR)


def check_procedure(doc: ProcedureDoc) -> list[CheckResult]:
    """Esegue i controlli su una procedura e restituisce l'elenco dei risultati."""
    if doc.legacy_format == "doc" and any(page.text is None for page in doc.pages):
        reason = doc.pages[0].reasons[0] if doc.pages and doc.pages[0].reasons else None
        return [CheckResult(name="legacy_doc", level=CheckLevel.block, reason=reason)]
    if doc.legacy_incomplete:
        pages = [page.page_number for page in doc.pages
                 if page.outcome is PageOutcome.needs_review]
        return [CheckResult(name="legacy_doc_incomplete", level=CheckLevel.needs_review,
                            reason=ReasonCode.conversion_required, pages=pages)]
    checks = [CheckResult(name="evidence", level=CheckLevel.ok,
                          reason=ReasonCode.evidence_not_required)]
    if doc.figures:
        # R-P3: il contenuto delle figure non è letto (possibili S/N e misure solo nell'immagine).
        checks.append(CheckResult(name="figure_text_not_read", level=CheckLevel.warning,
                                  reason=None))
    return checks


__all__ = [
    "DrFinding", "DrLink", "DrResult", "ProcedureEntry", "check_dr", "check_procedure",
    "extract_dr", "extract_procedure", "link_dr_procedures", "load_prompt", "procedure_from_legacy",
]
