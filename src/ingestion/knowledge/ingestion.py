"""Lettura della cartella scritta da ingestion_v2 (in locale o copiata dal bucket).

Forma della cartella: `<tipo>/[sottocartelle/]<nome>/<nome>.json`. Si legge solo il JSON del
record, cioè quello che ha lo stesso nome della cartella che lo contiene; `*.md`,
`*.source.json` e `aliases.json` si ignorano.

Tutti i nomi dei campi del record sono qui: se in azienda un campo si chiama diversamente, si
cambia solo questo file.

- tipo: `extraction.doc_type` (non `document.doc_type`: per le procedure DR vale `DR`);
- stato: `status`. `needs_review` e `blocked` (lettura incompleta) si pubblicano come gli altri,
  con `partial: true`, le loro righe e i motivi in `uncertainty.json`. Resta fuori solo un
  record senza contenuto (`UNUSABLE_REASONS` o nessuna riga di testo): il documento ha
  `published: false` e le righe di TM, SP e DR non entrano (`<tipo>_record_unusable`);
- chiave: il nome della cartella del documento.

Un record illeggibile finisce tra gli scartati con un codice (`json_invalido`,
`campo_mancante:<nome>`, `tipo_sconosciuto:<valore>`, `forma_non_valida`), mai con testo del
documento. Un tipo dell'altro programma si conta in `dropped` (`not_in_program:<tipo>`).
"""

import hashlib
import json
import re
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

from ingestion.figure_text import figure_lines
from ingestion.knowledge.entries import (
    CatalogDoc,
    DrRow,
    Entries,
    ManualDoc,
    SheetRow,
    TagRow,
    dr_condition,
    dr_procedure,
    edition_rank,
    status_flags,
)
from ingestion.knowledge.sources import clean_text, index_identity
from ingestion.knowledge.text import (
    Page,
    has_text,
    markdown_pages_text,
    pages_text,
    split_lines,
)
from ingestion.models import PageFigure

PROGRAM_TYPES = {
    "civil": frozenset({"RM", "SPM", "DR", "DR_PROC", "SP", "TM"}),
    "ej200": frozenset({"RDR", "RN", "RI"}),
}
CANCELLED = "annullata"
BLOCKED = "blocked"
STRUCTURED_ROWS = frozenset({"TM", "SP", "DR"})
# A record with one of these reasons has no usable content: the only incomplete records that
# stay out of the index.
UNUSABLE_REASONS = frozenset({"no_text", "no_pages", "unreadable_pdf", "unreadable_document"})
OTHER = "OTHER"
# Reason known to cycle-validation-v2: a value from here gives at most a warning.
OLD_EDITION = "edizione_precedente_per_blocco"
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")
_HAS_VALUE = re.compile(r"[A-Za-z0-9]")
_TYPE_LABEL = re.compile(r"[^A-Za-z0-9_-]+")
_REASON = re.compile(r"[a-z0-9_:.-]{1,80}")


class RecordError(ValueError):
    """Record non utilizzabile: il messaggio è un codice, mai testo del documento."""


def _need(row: Mapping[str, Any], name: str) -> Any:
    if not isinstance(row, Mapping):
        raise RecordError("forma_non_valida")
    if row.get(name) is None:
        raise RecordError(f"campo_mancante:{name}")
    return row[name]


def _list(row: Mapping[str, Any], name: str) -> list[Any]:
    value = _need(row, name)
    if not isinstance(value, list):
        raise RecordError("forma_non_valida")
    return value


# ---------------------------------------------------------------- testo


def _page_lines(page: Mapping[str, Any]) -> tuple[str, ...] | None:
    text = page.get("text")
    if text is None or page.get("outcome") == "failed":
        return None
    lines = tuple(str(line.get("text") or "") for line in text.get("lines") or [])
    return (*lines, *_figure_lines(page)) or None


def _figure_lines(page: Mapping[str, Any]) -> list[str]:
    """Che cosa dicono i disegni della pagina: solo i dati confermati."""
    return figure_lines([PageFigure.model_validate(f) for f in page.get("figures") or []],
                        only_confirmed=True)


def _pages(extraction: Mapping[str, Any]) -> list[str]:
    pages = [
        Page(int(_need(page, "page_number")), _page_lines(page))
        for page in _list(extraction, "pages")
    ]
    return pages_text(sorted(pages, key=lambda page: page.number))


def _header_lines(extraction: Mapping[str, Any]) -> tuple[str, ...]:
    """Testate e piè di pagina delle pagine lette, che nel testo del documento non ci sono."""
    return tuple(
        str(line)
        for page in _list(extraction, "pages")
        if page.get("outcome") != "failed"
        for line in (page.get("text") or {}).get("header_footer") or []
    )


def _procedure_lines(extraction: Mapping[str, Any]) -> list[str]:
    """Procedura DR: ogni sezione è una pagina, con titolo, paragrafi e righe delle tabelle."""
    tables = extraction.get("tables") or []
    pages: list[Page] = []
    for index, section in enumerate(_list(extraction, "sections")):
        lines: list[str] = []
        if clean_text(section.get("title")):
            lines.append(str(section["title"]))
        for paragraph in section.get("paragraphs") or []:
            lines.extend(split_lines(str(paragraph).splitlines()))
        for table in tables:
            if table.get("section_index") == index:
                lines.extend(
                    " | ".join("" if cell is None else str(cell) for cell in row)
                    for row in table.get("rows") or []
                )
        pages.append(Page(index + 1, tuple(lines)))
    return pages_text(pages)


# ---------------------------------------------------------------- civil


def _document(record: Mapping[str, Any]) -> Mapping[str, Any]:
    document = record.get("document")
    return document if isinstance(document, Mapping) else {}


def _version_label(record: Mapping[str, Any]) -> str | None:
    version = _document(record).get("version")
    return clean_text(version.get("label")) if isinstance(version, Mapping) else None


def _usable(record: Mapping[str, Any], lines: list[str] | None = None) -> bool:
    """False only for a file that does not open or has no text: its reasons say so, or none of
    its pages has a line of text. Every other incomplete record is published as partial."""
    reasons = {item for item in record.get("reasons") or [] if isinstance(item, str)}
    if reasons & UNUSABLE_REASONS:
        return False
    return lines is None or has_text(lines)


def _manual(key: str, kind: str, record: Mapping[str, Any], lines: list[str],
            header_lines: tuple[str, ...] = ()) -> Entries:
    status = str(_need(record, "status"))
    published, partial = status_flags(status, _usable(record, lines))
    doc = ManualDoc(
        key=key,
        lines=tuple(lines),
        code=clean_text(_document(record).get("doc_code")),
        version=_version_label(record),
        title=key,
        kind=kind,
        published=published,
        partial=partial,
        status=status,
        header_lines=header_lines,
    )
    return Entries(manuals=[doc])


def _needs_review(record: Mapping[str, Any]) -> bool:
    return status_flags(str(_need(record, "status")))[1]


def _reasons(record: Mapping[str, Any]) -> tuple[str, ...]:
    """Reason codes of a record that is not ok, for uncertainty.json: only safe codes (never
    document text); the status itself when the record gives none."""
    status = str(_need(record, "status"))
    if status not in {"needs_review", BLOCKED}:
        return ()
    raw = record.get("reasons") or []
    found = [item for item in raw if isinstance(item, str) and _REASON.fullmatch(item)]
    return tuple(dict.fromkeys(found)) or (status,)


def _tags(record: Mapping[str, Any], extraction: Mapping[str, Any]) -> Entries:
    entries = Entries()
    review = _needs_review(record)
    for plate in _list(extraction, "plates"):
        if plate.get("status") == CANCELLED:
            entries.dropped["tm_row_cancelled"] += 1
        elif clean_text(plate.get("plate")) is None:
            entries.dropped["tm_row_no_tag"] += 1
        else:
            functions = [str(item) for item in plate.get("functions") or [] if clean_text(item)]
            entries.tags.append(
                TagRow(str(plate["plate"]).strip(), "; ".join(functions) or None, review,
                       _reasons(record))
            )
    return entries


def _families(row: Mapping[str, Any]) -> tuple[str, ...]:
    return tuple(
        family
        for family, name in (("GENX", "genx"), ("LEAP", "leap"))
        if _HAS_VALUE.search(str(row.get(name) or ""))
    )


def _sheets(record: Mapping[str, Any], extraction: Mapping[str, Any]) -> Entries:
    entries = Entries()
    review = _needs_review(record)
    rank = edition_rank(_version_label(record))
    for row in _list(extraction, "rows"):
        if row.get("status") == CANCELLED:
            entries.dropped["sp_row_cancelled"] += 1
        elif clean_text(row.get("scheda")) is None:
            entries.dropped["sp_row_no_code"] += 1
        else:
            entries.sheets.append(
                SheetRow(
                    code=str(row["scheda"]).strip(),
                    edition=clean_text(extraction.get("edition")),
                    treatment=clean_text(row.get("trattamento")),
                    engine_families=_families(row),
                    table_id=clean_text(extraction.get("table_id")) or "",
                    edition_rank=rank,
                    needs_review=review,
                    reasons=_reasons(record),
                )
            )
    return entries


def _dr(record: Mapping[str, Any], extraction: Mapping[str, Any]) -> Entries:
    entries = Entries()
    review = _needs_review(record)
    reference = clean_text(_document(record).get("doc_code"))
    for row in _list(extraction, "recommendations"):
        serial, decision = clean_text(row.get("serial")), clean_text(row.get("decision"))
        if serial is None:
            entries.dropped["dr_row_no_serial"] += 1
            continue
        if decision is None:
            entries.dropped["dr_row_no_decision"] += 1
            continue
        try:
            condition = row.get("condition_no")
            conditions = () if condition is None else (dr_condition(condition),)
        except ValueError:
            entries.dropped["dr_row_bad_conditions"] += 1
            continue
        entries.dr.append(
            DrRow(
                serial_number=serial,
                conditions=conditions,
                procedure=dr_procedure(decision) or decision,
                reference=reference,
                tasks=tuple(str(task) for task in row.get("task_refs") or [] if clean_text(task)),
                needs_review=review,
                reasons=_reasons(record),
            )
        )
    return entries


# ---------------------------------------------------------------- EJ200


def document_id(key: str, relative_folder: str) -> str:
    """Nome sicuro e stabile tra un giro e l'altro; l'impronta del percorso distingue due
    documenti con lo stesso nome in cartelle diverse (fonti diverse)."""
    readable = _UNSAFE.sub("_", key).strip("_")[:80] or "doc"
    return f"{readable}-{hashlib.sha256(relative_folder.encode('utf-8')).hexdigest()[:8]}"


def _detected_other(extraction: Mapping[str, Any]) -> bool:
    return str(extraction.get("detected_type") or "").strip().upper() == OTHER


def _rdr(
    key: str, folder: str, record: Mapping[str, Any], extraction: Mapping[str, Any]
) -> Entries:
    entries = Entries()
    if _detected_other(extraction):
        entries.dropped["rdr_not_rdr"] += 1  # escluso finché una persona non decide
        return entries
    code = clean_text(extraction.get("rdr_no"))
    if code is None:
        entries.dropped["rdr_no_code"] += 1
        return entries
    base = clean_text(extraction.get("rdr_base"))
    lines = _pages(extraction)
    status = str(_need(record, "status"))
    published, partial = status_flags(status, _usable(record, lines))
    entries.catalog.append(
        CatalogDoc(
            code=code,
            kind="RDR",
            document_id=document_id(key, folder),
            lines=tuple(lines),
            issue=clean_text(extraction.get("issue_no")),
            title=key,
            published=published,
            partial=partial,
            references=(base,) if base and base != code else (),
            reasons=_reasons(record),
            status=status,
        )
    )
    return entries


def _repair(
    key: str, kind: str, folder: str, record: Mapping[str, Any], extraction: Mapping[str, Any]
) -> Entries:
    entries = Entries()
    if _detected_other(extraction):
        entries.dropped["repair_not_rn_ri"] += 1
        return entries
    code = clean_text(extraction.get("document_code"))
    if code is None:
        entries.dropped["repair_no_code"] += 1
        return entries
    markdown = extraction.get("page_markdown") or {}
    if not isinstance(markdown, Mapping):
        raise RecordError("forma_non_valida")
    # Le chiavi sono stringhe: senza la conversione "10" verrebbe prima di "2". Una pagina che il
    # modello non ha letto non è nel markdown: `None` la fa uscire come «[pagina N non letta]».
    failed = {
        int(_need(page, "page_number")): None
        for page in extraction.get("pages") or []
        if page.get("outcome") == "failed"
    }
    drawn = {
        int(_need(page, "page_number")): _figure_lines(page)
        for page in extraction.get("pages") or []
    }
    lines = (
        markdown_pages_text(failed | {
            int(number): "\n".join([text, *drawn.get(int(number), [])])
            for number, text in markdown.items()
        })
        if markdown
        else _pages(extraction)
    )
    status = str(_need(record, "status"))
    published, partial = status_flags(status, _usable(record, lines))
    entries.catalog.append(
        CatalogDoc(
            code=code,
            kind="RN" if kind == "RN" else "EF",  # RI nel catalogo di v2 si chiama EF
            document_id=document_id(key, folder),
            lines=tuple(lines),
            issue=clean_text(extraction.get("issue")),
            title=clean_text(extraction.get("title")) or key,
            published=published,
            partial=partial,
            reasons=_reasons(record),
            status=status,
        )
    )
    return entries


# ---------------------------------------------------------------- record


def _record_entries(record: Any, key: str, folder: str, program: str) -> Entries:
    if not isinstance(record, Mapping):
        raise RecordError("forma_non_valida")
    extraction = _need(record, "extraction")
    if not isinstance(extraction, Mapping):
        raise RecordError("forma_non_valida")
    kind = str(_need(extraction, "doc_type")).strip().upper()
    known = PROGRAM_TYPES["civil"] | PROGRAM_TYPES["ej200"]
    if kind not in known:
        raise RecordError(f"tipo_sconosciuto:{_TYPE_LABEL.sub('_', kind)[:40]}")
    if kind not in PROGRAM_TYPES[program]:
        entries = Entries()
        entries.dropped[f"not_in_program:{kind}"] += 1
        return entries
    if kind in STRUCTURED_ROWS and not _usable(record):
        # Tags, sheets and DR rows have no `published` field: a record without content gives
        # no rows. An incomplete record keeps its rows (needs_review and its reasons).
        entries = Entries()
        entries.dropped[f"{kind.lower()}_record_unusable"] += 1
        return entries

    readers: dict[str, Callable[[], Entries]] = {
        "RM": lambda: _manual(key, kind, record, _pages(extraction), _header_lines(extraction)),
        "SPM": lambda: _manual(key, kind, record, _pages(extraction), _header_lines(extraction)),
        "DR_PROC": lambda: _manual(key, kind, record, _procedure_lines(extraction)),
        "TM": lambda: _tags(record, extraction),
        "SP": lambda: _sheets(record, extraction),
        "DR": lambda: _dr(record, extraction),
        "RDR": lambda: _rdr(key, folder, record, extraction),
        "RN": lambda: _repair(key, kind, folder, record, extraction),
        "RI": lambda: _repair(key, kind, folder, record, extraction),
    }
    return readers[kind]()


def _record_files(folder: Path) -> Iterable[Path]:
    return sorted(
        path
        for path in folder.rglob("*.json")
        if path.is_file() and path.stem == path.parent.name and path.parent != folder
    )


def read_ingestion_folder(folder: Path, program: str) -> tuple[Entries, list[tuple[str, str]]]:
    """Voci lette dai record di ingestion_v2 e record scartati (percorso relativo, codice).
    Stessa firma di `sources.read_folder`."""
    if program not in PROGRAM_TYPES:
        raise ValueError(f"program: atteso uno di {', '.join(PROGRAM_TYPES)}")
    return read_ingestion_records(
        (
            (path.relative_to(folder).as_posix(), path.read_bytes())
            for path in _record_files(folder)
        ),
        program,
    )


def _mark_old(found: Entries) -> None:
    """Every entry says that a newer file exists and could not be read. Manuals have no place for
    it: the run report says so."""
    for name in ("catalog", "tags", "sheets", "dr"):
        rows = getattr(found, name)
        rows[:] = [replace(row, reasons=(*row.reasons, OLD_EDITION)) for row in rows]


def read_ingestion_records(
    records: Iterable[tuple[str, bytes]], program: str, *,
    old_editions: Collection[str] = (),
) -> tuple[Entries, list[tuple[str, str]]]:
    """Come `read_ingestion_folder`, ma con i record già letti: (percorso relativo alla radice
    del programma, `<tipo>/.../<nome>/<nome>.json`, byte del JSON). La usa il giro `run`,
    che legge i record dallo store invece che da una cartella. `old_editions`: i nomi dei record
    fatti da un file più vecchio di quello di oggi."""
    if program not in PROGRAM_TYPES:
        raise ValueError(f"program: atteso uno di {', '.join(PROGRAM_TYPES)}")
    entries = Entries()
    skipped: list[tuple[str, str]] = []
    owner: dict[str, str] = {}
    for name, data in sorted(records, key=lambda item: item[0]):
        relative_folder, _, _ = name.rpartition("/")
        try:
            record = json.loads(data.decode("utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            skipped.append((name, "json_invalido"))
            continue
        try:
            found = _record_entries(
                record, relative_folder.rpartition("/")[2], relative_folder, program
            )
        except RecordError as exc:
            skipped.append((name, str(exc)))
            continue
        except (AttributeError, KeyError, TypeError, ValueError):
            skipped.append((name, "forma_non_valida"))
            continue

        documents: list[ManualDoc | CatalogDoc] = [*found.manuals, *found.catalog]
        keys = [index_identity(document) for document in documents]
        clash = next((owner[key] for key in keys if key in owner), None)
        if clash is not None:
            skipped.append((name, f"chiave già usata da {clash}"))
            continue
        for key in keys:
            owner[key] = name
        if name in old_editions:
            _mark_old(found)
        entries.extend(found)
    return entries, skipped
