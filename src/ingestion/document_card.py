"""La scheda di un documento: codice, revisione, pagine e che cosa resta da guardare.

La stessa scheda sta in cima al Markdown del documento e nell'elenco `documenti.md`. Si ricava
dal JSON del documento, senza modello.
"""

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

READ, TO_CHECK, PARTIAL = "✅ letto", "⚠️ da controllare", "⛔ incompleto"
STATES = {"ok": READ, "needs_review": TO_CHECK, "blocked": PARTIAL}
_NOT_READ = "failed"
_DOUBTFUL = "needs_review"
# What the card needs of a record: the text of the pages stays out.
CARD_FIELDS: dict[str, Any] = {
    "status": True, "document": {"doc_type", "doc_code", "version"},
    "extraction": {"doc_type": True, "document_code": True, "rdr_no": True, "issue": True,
                   "issue_no": True, "pages": {"__all__": {"page_number", "outcome"}}}}
_VERSION_NAMES = {"chapter": "Capitolo"}


def page_ranges(numbers: Iterable[int]) -> str:
    """«1–3, 5»: pagine in intervalli, per un avviso per documento invece di uno per pagina."""
    parts: list[str] = []
    ordered = sorted(set(numbers))
    start = prev = ordered[0] if ordered else 0
    for n in [*ordered[1:], None]:
        if n is not None and n == prev + 1:
            prev = n
            continue
        parts.append(str(start) if start == prev else f"{start}–{prev}")
        if n is not None:
            start = prev = n
    return ", ".join(parts) if ordered else ""


def on_pages(numbers: Sequence[int]) -> str:
    """«pagina 3» oppure «pagine 3–5»."""
    return ("pagina " if len(set(numbers)) == 1 else "pagine ") + page_ranges(numbers)


@dataclass(frozen=True)
class DocumentCard:
    """Che cosa sapere di un documento prima di aprirlo."""

    kind: str
    code: str | None
    version: str | None
    version_name: str
    status: str
    pages: int | None
    not_read: tuple[int, ...] = ()
    doubtful: tuple[int, ...] = ()

    @property
    def state(self) -> str:
        """Lo stato in parole."""
        return STATES.get(self.status, TO_CHECK)

    @property
    def to_look_at(self) -> str:
        """Le pagine da guardare, oppure niente."""
        parts = []
        if self.not_read:
            parts.append(f"non letto: {on_pages(self.not_read)}")
        if self.doubtful:
            parts.append(f"da controllare: {on_pages(self.doubtful)}")
        return "; ".join(parts)

    def rows(self) -> tuple[tuple[str, str], ...]:
        """Le righe della tabella in cima al Markdown."""
        state = self.state + (f" ({self.to_look_at})" if self.to_look_at else "")
        rows = (("Tipo", self.kind), ("Codice", self.code), (self.version_name, self.version),
                ("Pagine", str(self.pages) if self.pages else None), ("Stato", state))
        return tuple((name, value) for name, value in rows if value)


def card_of(record: Mapping[str, Any]) -> DocumentCard:
    """La scheda dal JSON del documento. Un campo che manca resta vuoto: non si inventa."""
    extraction = _mapping(record.get("extraction"))
    document = _mapping(record.get("document"))
    version = _mapping(document.get("version"))
    code = document.get("doc_code")
    if not code or str(code).startswith("sha256-"):  # the code is inside the document
        code = extraction.get("document_code") or extraction.get("rdr_no")
    label = (version.get("label") or extraction.get("issue") or extraction.get("issue_no"))
    found = extraction.get("pages")
    pages = [page for page in found if isinstance(page, Mapping)] if isinstance(
        found, list) else []
    return DocumentCard(
        kind=str(extraction.get("doc_type") or document.get("doc_type") or ""),
        code=str(code) if code else None,
        version=str(label) if label and label != "unknown" else None,
        version_name=_VERSION_NAMES.get(str(version.get("kind")), "Revisione"),
        status=str(record.get("status") or "ok"),
        pages=len(pages) or None,
        not_read=_with_outcome(pages, _NOT_READ), doubtful=_with_outcome(pages, _DOUBTFUL))


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _with_outcome(pages: Iterable[Mapping[str, Any]], outcome: str) -> tuple[int, ...]:
    return tuple(int(page["page_number"]) for page in pages if page.get("outcome") == outcome)
