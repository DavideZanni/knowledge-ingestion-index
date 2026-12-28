"""Politica di pubblicazione EJ200 portata da indexing/operators/ej200/publication.py (I10).

Funzioni pure su un candidato locale (RN, EF, RDR). Differenze dalla politica di oggi: spec §6.2
(E1-E9). In particolare i dettagli dei motivi contengono solo chiavi, etichette di issue e nomi:
mai testo del documento, titoli di sezione o note di revisione (RQ-09).
"""

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from ingestion.publish.corrections import CorrectionRef
from ingestion.publish.policy_civil import NOTE_INVENTORY_INCOMPLETE, Inventory

REPAIR_TYPES = ("RN", "EF")
# Tipi per cui il contenuto riconosciuto deve coincidere con la cartella (RDR: DI08-4).
CONTENT_CHECKED_TYPES = (*REPAIR_TYPES, "RDR")
RDR_TYPE = "RDR"
DOCUMENT_TYPES = ("RN", "EF", "RDR")

RDR_SECTION_TITLE = "Decision of approval nominee"
RDR_TEMPLATE_IN_SCOPE = "new"

REASON_INVALID_EXPORT = "invalid_export"
REASON_SUPERSEDED_EXPORT = "superseded_export"
REASON_MISSING_CODE = "missing_document_code"
REASON_SUPERSEDED_ISSUE = "superseded_issue"
REASON_AMBIGUOUS_ISSUE = "ambiguous_issue"
REASON_DUPLICATE = "duplicate_document"
REASON_TYPE_MISMATCH = "folder_type_mismatch"
REASON_RDR_TEMPLATE = "rdr_template_out_of_scope"
REASON_NEEDS_REVIEW = "needs_review"
REASON_NO_CONTENT = "no_publishable_content"

_ISSUE_SUFFIX_RE = re.compile(r"^(?P<base>.+)-(?P<issue>\d{1,2})$")
_ISSUE_RE = re.compile(r"^\d{1,3}$")


def _clean(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def split_issue(code: str | None) -> tuple[str | None, str | None]:
    """``RN-EJ-000-0001-04`` -> ``("RN-EJ-000-0001", "04")``; senza suffisso -> ``(code, None)``."""
    code = _clean(code)
    if code is None:
        return None, None
    match = _ISSUE_SUFFIX_RE.match(code)
    if not match:
        return code, None
    return match.group("base"), match.group("issue")


def parse_issue_number(issue: str | None) -> int | None:
    """Solo cifre: un 'O1' da OCR non diventa 1."""
    issue = _clean(issue)
    return int(issue) if issue and _ISSUE_RE.match(issue) else None


@dataclass
class Ej200Candidate:
    """Un record di export RN, EF o RDR normalizzato."""

    document_type: str
    document_id: str
    source_key: str
    record_key: str
    content_hash: str
    extracted_at: str
    document_code: str | None
    base_code: str | None
    issue: str | None
    detected_type: str | None = None
    template_type: str | None = None
    chunks: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    correction: CorrectionRef | None = None  # I11: marcatore di correzione umana

    @property
    def issue_number(self) -> int | None:
        """Restituisce il numero di emissione del documento, o None se manca."""
        return parse_issue_number(self.issue)

    @property
    def identity(self) -> str | None:
        """Restituisce il codice base in maiuscolo che identifica il documento, o None."""
        return self.base_code.upper() if self.base_code else None

    @classmethod
    def from_fields(cls, *, document_type: str, document_id: str, source_key: str,
                    record_key: str, content_hash: str, extracted_at: str,
                    document_code: str | None, record_issue: str | None = None,
                    detected_type: str | None = None, template_type: str | None = None,
                    chunks: Iterable[dict[str, Any]] = ()) -> "Ej200Candidate":
        """Crea un candidato EJ200 a partire dai campi del documento; lo restituisce."""
        code = _clean(document_code)
        base_code, code_issue = split_issue(code)
        record_issue = _clean(record_issue)
        notes: list[str] = []
        if (code_issue and record_issue
                and parse_issue_number(record_issue) != parse_issue_number(code_issue)):
            notes.append(f"issue {record_issue} differs from code issue {code_issue}: code used")
        return cls(document_type=document_type, document_id=document_id, source_key=source_key,
                   record_key=record_key, content_hash=content_hash, extracted_at=extracted_at,
                   document_code=code, base_code=base_code, issue=code_issue or record_issue,
                   detected_type=detected_type, template_type=template_type,
                   chunks=list(chunks), notes=notes)


def split_text(text: str, limit: int) -> list[str]:
    """Divide sulle righe vuote, poi sugli a capo; solo una riga troppo lunga si taglia su uno
    spazio."""
    text = text.strip()
    if len(text) <= limit:
        return [text] if text else []

    pieces: list[tuple[str, str]] = []  # (separatore davanti, pezzo)
    for paragraph in re.split(r"\n\s*\n", text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        lines = ([paragraph] if len(paragraph) <= limit
                 else [row.strip() for row in paragraph.splitlines() if row.strip()])
        for line_index, line in enumerate(lines):
            separator = "\n\n" if line_index == 0 else "\n"
            while len(line) > limit:
                cut = line.rfind(" ", 0, limit + 1)
                cut = cut if cut > 0 else limit
                pieces.append((separator, line[:cut].rstrip()))
                separator, line = " ", line[cut:].lstrip()
            if line:
                pieces.append((separator, line))

    parts: list[str] = []
    buffer = ""
    for separator, piece in pieces:
        if buffer and len(buffer) + len(separator) + len(piece) > limit:
            parts.append(buffer)
            buffer = piece
        else:
            buffer = f"{buffer}{separator}{piece}" if buffer else piece
    if buffer:
        parts.append(buffer)
    return parts


def rdr_chunks(*, rdr_no: str | None, base_code: str | None, submission_no: str | None,
               decision_text: str | None, figure_labels: list[str], pages: list[int],
               needs_review: bool, max_chars: int) -> list[dict[str, Any]]:
    """Costruisce i chunk di testo di una decisione RDR; restituisce la lista dei chunk."""
    text = _clean(decision_text)
    if not text:
        return []
    labels = [label for label in figure_labels if label]
    body = text + ("\n\nFigures: " + "; ".join(labels) if labels else "")
    header = (f"[RDR] {rdr_no or base_code or '?'}"
              + (f" | submission {submission_no}" if submission_no else "")
              + f"\nSection: {RDR_SECTION_TITLE}")
    chunks = []
    for index, part in enumerate(split_text(body, max_chars)):
        suffix = f" (part {index + 1})" if index else ""
        chunks.append({
            "chunk_index": index,
            "text": f"{header}{suffix}\n\n{part}",
            "section_title": RDR_SECTION_TITLE,
            "section_path": [RDR_SECTION_TITLE],
            "page_number": pages[0] if pages else None,
            "pages": list(pages),
            "needs_review": needs_review,
        })
    return chunks


# --- Piano --------------------------------------------------------------------------------------


@dataclass
class Ej200Withheld:
    """Candidato EJ200 trattenuto, cioè non pubblicato."""

    candidate: Ej200Candidate
    reason: str
    detail: str = ""


@dataclass
class Ej200Planned:
    """Candidato EJ200 previsto per la pubblicazione."""

    candidate: Ej200Candidate
    chunks: list[dict[str, Any]]
    withheld_chunks: list[dict[str, Any]] = field(default_factory=list)

    @property
    def complete(self) -> bool:
        """Falso se qualche segmento è trattenuto o è pubblicato da rivedere: nella fotografia il
        documento esce con lo stato "needs_review", l'etichetta per chi lo usa."""
        return not self.withheld_chunks and not any(chunk["needs_review"] for chunk in self.chunks)


@dataclass
class Ej200Plan:
    """Piano di pubblicazione EJ200: cosa pubblicare e cosa trattenere."""

    publish: list[Ej200Planned]
    withheld: list[Ej200Withheld]

    @property
    def publish_ids(self) -> set[str]:
        """Restituisce gli identificativi dei documenti da pubblicare."""
        return {p.candidate.document_id for p in self.publish}


def _known(value: str | None, allowed: tuple[str, ...]) -> str:
    return value if value in allowed else "other"


def _type_mismatch(c: Ej200Candidate) -> bool:
    return bool(c.document_type in CONTENT_CHECKED_TYPES and c.detected_type
                and c.detected_type != c.document_type)


def _mismatch_withheld(c: Ej200Candidate) -> Ej200Withheld:
    return Ej200Withheld(
        c, REASON_TYPE_MISMATCH,
        f"folder {c.document_type} but detected {_known(c.detected_type, DOCUMENT_TYPES)}")


def plan_ej200(candidates: Iterable[Ej200Candidate], *,
               include_needs_review: bool = True) -> Ej200Plan:
    """Decide cosa si pubblica. L'ordine conta: un'issue sostituita non esce mai al posto di una
    più nuova trattenuta per un altro motivo.

    I segmenti da rivedere si pubblicano senza revisione umana intermedia (decisione della
    persona): il documento esce con lo stato "needs_review" e resta fuori solo se non ha
    nessun segmento con testo. `include_needs_review=False` ripristina la politica severa, che
    trattiene i segmenti da rivedere finché una correzione non li rilascia."""
    withheld: list[Ej200Withheld] = []

    by_source: dict[str, list[Ej200Candidate]] = defaultdict(list)
    for c in candidates:
        if not c.document_id or not c.source_key or c.document_type not in DOCUMENT_TYPES:
            withheld.append(Ej200Withheld(
                c, REASON_INVALID_EXPORT, "missing document_id, source_key or valid document_type"))
        else:
            by_source[c.source_key].append(c)

    current: list[Ej200Candidate] = []
    for group in by_source.values():
        group.sort(key=lambda c: (c.extracted_at, c.content_hash, c.record_key), reverse=True)
        current.append(group[0])
        withheld.extend(Ej200Withheld(c, REASON_SUPERSEDED_EXPORT,
                                      f"newer export of the same source: {group[0].record_key}")
                        for c in group[1:])

    by_identity: dict[str, list[Ej200Candidate]] = defaultdict(list)
    for c in current:
        if c.identity is None:
            # un file non RDR in cartella RDR non ha codice: il motivo vero è il tipo (DI08-4)
            if c.document_type == RDR_TYPE and _type_mismatch(c):
                withheld.append(_mismatch_withheld(c))
            else:
                withheld.append(Ej200Withheld(c, REASON_MISSING_CODE,
                                              "document code not extracted"))
        else:
            by_identity[c.identity].append(c)

    latest: list[Ej200Candidate] = []
    # raggruppato tra cartelle: una issue più nuova in cartella sbagliata sostituisce comunque
    for group in by_identity.values():
        winner, losers = _latest_issue(group)
        withheld.extend(losers)
        if winner is not None:
            latest.append(winner)

    publish: list[Ej200Planned] = []
    for c in latest:
        if _type_mismatch(c):
            withheld.append(_mismatch_withheld(c))
            continue
        if c.document_type == RDR_TYPE and c.template_type != RDR_TEMPLATE_IN_SCOPE:
            withheld.append(Ej200Withheld(
                c, REASON_RDR_TEMPLATE,
                f"template {_known(c.template_type, ('old', 'new'))}, only 'new' in scope"))
            continue
        released = c.correction is not None and c.correction.released
        include_candidate_review = include_needs_review or released
        with_text = [k for k in c.chunks if _clean(k.get("text"))]
        chunks = [k for k in with_text if include_candidate_review or not k["needs_review"]]
        held = [k for k in with_text if k["needs_review"] and not include_candidate_review]
        if not chunks:
            if held:
                withheld.append(Ej200Withheld(
                    c, REASON_NEEDS_REVIEW, f"all {len(held)} segments need review"))
            else:
                withheld.append(Ej200Withheld(c, REASON_NO_CONTENT, "no segment with text"))
            continue
        publish.append(Ej200Planned(c, chunks, held))

    publish.sort(key=lambda p: (p.candidate.document_type, p.candidate.identity or "",
                                p.candidate.source_key))
    withheld.sort(key=lambda w: (w.candidate.document_type, w.candidate.source_key,
                                 w.candidate.extracted_at, w.candidate.record_key))
    return Ej200Plan(publish=publish, withheld=withheld)


def _latest_issue(group: list[Ej200Candidate]) -> tuple[Ej200Candidate | None, list[Ej200Withheld]]:
    if len(group) == 1:
        return group[0], []
    # un'etichetta che non è un numero di issue è testo del documento: non esce nei dettagli
    listing = ", ".join(sorted(
        f"issue {c.issue if c.issue_number is not None else 'unreadable'} ({c.source_key})"
        for c in group))
    if any(c.issue_number is None for c in group):
        return None, [Ej200Withheld(c, REASON_AMBIGUOUS_ISSUE, f"unreadable issue: {listing}")
                      for c in group]
    top = max(c.issue_number for c in group if c.issue_number is not None)
    newest = sorted((c for c in group if c.issue_number == top), key=lambda c: c.source_key)
    older = [Ej200Withheld(c, REASON_SUPERSEDED_ISSUE, f"superseded by issue {newest[0].issue}")
             for c in group if c.issue_number != top]
    if len({c.content_hash for c in newest}) > 1:
        return None, older + [
            Ej200Withheld(c, REASON_AMBIGUOUS_ISSUE,
                          f"same issue, different content: {listing}") for c in newest]
    return newest[0], older + [
        Ej200Withheld(c, REASON_DUPLICATE, f"same content as {newest[0].source_key}")
        for c in newest[1:]]


def apply_inventory(candidates: Iterable[Ej200Candidate], inventory: Inventory | None
                    ) -> tuple[list[Ej200Candidate], list[Ej200Candidate], list[str]]:
    """Un documento esce solo con inventario completo (E6, RK-04). -> (restano, usciti, note)."""
    candidates = list(candidates)
    if inventory is None:
        return candidates, [], [NOTE_INVENTORY_INCOMPLETE] if candidates else []
    gone = [c for c in candidates if c.source_key not in inventory.keys]
    if not inventory.complete:
        return candidates, [], [NOTE_INVENTORY_INCOMPLETE] if gone else []
    return [c for c in candidates if c.source_key in inventory.keys], gone, []
