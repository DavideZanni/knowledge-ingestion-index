"""Costruzione e controllo dell'indice nel formato letto da cycle-validation-v2.

Civile (cartella letta da `cycle_validation.kb.local.load_local_knowledge`):

    manifest.json            versione ed elenco dei documenti
    documents/<chiave>.md    testo a righe con `<!-- page N -->`
    tasks.json               manuale, task -> righe
    machine_tags.json        targhe (TM)
    process_sheets.json      schede di processo (SP)
    dr_recommendations.json  recommendation DR per serial number
    uncertainty.json         {"format": 1, "machine_tags": {targa: [motivi]},
                             "process_sheets": {scheda: [motivi]}, "dr_recommendations": [...]}
    ingestion_report.json    documenti non ok e righe scartate (non letto da v2)

EJ200 (letto da `cycle_validation.kb.ej200`):

    catalog.json                              una voce per issue
    uncertainty.json                          {"format": 1, "catalog": [...]}
    ingestion_report.json                     come per il civile (non letto da v2)
    text/<document_id>/<content_hash>.md      testo della issue

`uncertainty.json` ha lo schema rigido di v2 (`check_uncertainty`): un campo in più o un tipo
diverso e v2 ignora tutto il file.

Lo stesso contenuto dà sempre gli stessi byte; l'impronta (`fingerprint`) non dipende dalla
versione, così un giro che non cambia nulla si riconosce.
"""

import hashlib
import json
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from ingestion.knowledge.codes import (
    catalog_code,
    catalog_key,
    file_name,
    is_safe_name,
    normalize_code,
    sheet_key,
)
from ingestion.knowledge.entries import CatalogDoc, DrRow, Entries, ManualDoc, SheetRow, TagRow
from ingestion.knowledge.report import IndexReport
from ingestion.knowledge.text import (
    TaskRules,
    document_task,
    scan_tasks,
    split_lines,
    task_key,
    unread_count,
)

PROGRAMS = ("civil", "ej200")
DOCUMENT_FILES = {"civil": "manifest.json", "ej200": "catalog.json"}
UNCERTAINTY = "uncertainty.json"
INGESTION_REPORT = "ingestion_report.json"


def dump_json(value: Any) -> bytes:
    """Converte un valore in JSON indentato (UTF-8) e restituisce i byte."""
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _text_bytes(lines: Sequence[str]) -> bytes:
    return ("\n".join(lines) + "\n").encode("utf-8") if lines else b""


@dataclass(frozen=True)
class KnowledgeIndex:
    """Indice di conoscenza costruito: file da scrivere, impronta e rapporto."""

    program: str
    version: str
    files: dict[str, bytes]  # percorso relativo alla cartella della versione -> byte
    fingerprint: str
    report: IndexReport

    @property
    def documents(self) -> int:
        """Numero di documenti nell'indice."""
        return self.report.documents

    @property
    def tasks(self) -> int:
        """Numero di task nell'indice."""
        return self.report.tasks

    @property
    def tags(self) -> int:
        """Numero di targhe nell'indice."""
        return self.report.tags

    @property
    def sheets(self) -> int:
        """Numero di schede nell'indice."""
        return self.report.sheets

    @property
    def dr(self) -> int:
        """Numero di recommendation DR nell'indice."""
        return self.report.dr


def parse_aliases(data: bytes | None) -> dict[str, list[str]]:
    """`aliases.json`: {"chiave o codice": ["alias", ...]}. Scritto da una persona."""
    if data is None:
        return {}
    try:
        loaded = json.loads(data)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ValueError("aliases.json: JSON non valido") from exc
    if not isinstance(loaded, dict) or not all(
        isinstance(value, list) and all(isinstance(item, str) for item in value)
        for value in loaded.values()
    ):
        raise ValueError("aliases.json: atteso un oggetto {nome: [alias, ...]}")
    return {str(key): list(value) for key, value in loaded.items()}


def files_fingerprint(files: Mapping[str, bytes]) -> str:
    """The fingerprint of a version as it is written: the version name is not part of it."""
    manifest = files.get("manifest.json")
    if manifest is None:
        return _fingerprint(files)
    same = {k: v for k, v in json.loads(manifest).items() if k != "version"}
    return _fingerprint({**files, "manifest.json": dump_json(same)})


def _fingerprint(files: Mapping[str, bytes]) -> str:
    digest = hashlib.sha256()
    for path in sorted(files):
        digest.update(path.encode("utf-8") + b"\0" + files[path] + b"\0")
    return digest.hexdigest()


# ---------------------------------------------------------------- civile


@dataclass(frozen=True)
class _Written:
    doc: ManualDoc
    path: str
    lines: list[str]
    ranges: dict[str, tuple[int, int]]


def _manuals(
    docs: Sequence[ManualDoc],
    aliases: Mapping[str, Sequence[str]],
    rules: TaskRules,
    report: IndexReport,
) -> tuple[list[_Written], list[dict[str, Any]]]:
    seen: dict[str, str] = {}
    for doc in docs:
        if not doc.key.strip():
            raise ValueError("empty_key")
        name = normalize_code(doc.key)
        if name in seen:
            raise ValueError(f"duplicate_key:{doc.key}")
        seen[name] = doc.key

    written: list[_Written] = []
    rows: list[dict[str, Any]] = []
    for doc in sorted(docs, key=lambda item: item.key):
        lines = split_lines(doc.lines)
        scan = scan_tasks(lines, rules)
        whole = document_task(lines, (doc.code, doc.key), doc.header_lines)
        ranges = {**whole, **scan.ranges}
        path = f"documents/{file_name(doc.key)}"
        written.append(_Written(doc, path, lines, ranges))

        report.tasks += len(ranges)
        report.toc_lines += scan.toc_lines
        if not ranges:
            report.without_tasks.append(doc.key)
        report.repeated += [(doc.key, code, count) for code, count in sorted(scan.repeated.items())]
        report.long_tasks += [
            (doc.key, code, end - start + 1)
            for code, (start, end) in scan.ranges.items()
            if end - start + 1 > rules.long_task_lines
        ]
        unread = unread_count(lines)
        if unread:
            report.unread_pages[doc.key] = unread

        names = {
            *doc.aliases,
            *aliases.get(doc.key, ()),
            *(aliases.get(doc.code, ()) if doc.code else ()),
        }
        # `lines`: v2 controlla gli intervalli dei task senza aprire il file.
        row: dict[str, Any] = {"key": doc.key, "file": path, "lines": len(lines)}
        if doc.version:
            row["version"] = doc.version
        if doc.title:
            row["title"] = doc.title
        if doc.code:
            row["code"] = doc.code
        if doc.kind:
            row["kind"] = doc.kind
        extra = sorted(name for name in names if name.strip() and name != doc.key)
        if extra:
            row["aliases"] = extra
        if not doc.published:
            row["published"] = False
        if doc.partial:
            row["partial"] = True
        rows.append(row)
    report.documents = len(written)
    report.shared_names = _shared_names(written, aliases)
    return written, rows


def _names(doc: ManualDoc, aliases: Mapping[str, Sequence[str]]) -> set[str]:
    """Nomi normalizzati con cui v2 trova un documento: chiave, codice e alias."""
    names = {doc.key, *doc.aliases, *aliases.get(doc.key, ())}
    if doc.code:
        names |= {doc.code, *aliases.get(doc.code, ())}
    return {normalize_code(name) for name in names if name.strip()}


def _shared_names(
    written: Sequence[_Written], aliases: Mapping[str, Sequence[str]]
) -> list[tuple[str, list[str]]]:
    """Nomi (chiave, codice, alias) che portano a documenti di codici diversi."""
    owners: dict[str, dict[str, str]] = {}
    for item in written:
        doc = item.doc
        group = normalize_code(doc.code or doc.key)
        for name in _names(doc, aliases):
            owners.setdefault(name, {})[doc.key] = group
    return [
        (name, sorted(keys)) for name, keys in sorted(owners.items()) if len(set(keys.values())) > 1
    ]


def _review_tag(needs_review: bool) -> dict[str, bool]:
    """Civil rows of a needs_review record are published with this tag; absent otherwise,
    so the files of fully reviewed records do not change."""
    return {"needs_review": True} if needs_review else {}


Doubts = dict[str, list[str]]


def _doubt(reasons: Sequence[str], needs_review: bool) -> list[str]:
    """Reasons of an uncertain row: its record's codes, `needs_review` when it has none."""
    return list(dict.fromkeys(reasons)) or (["needs_review"] if needs_review else [])


def _merge(*lists: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(reason for found in lists for reason in found))


def _tags(rows: Iterable[TagRow], conflicts: set[str]) -> tuple[list[dict[str, Any]], Doubts]:
    kept: dict[str, TagRow] = {}
    doubts: dict[str, list[str]] = {}
    for row in rows:
        if not row.tag.strip():
            raise ValueError("tm_row_invalid")
        name = normalize_code(row.tag)
        mine = _doubt(row.reasons, row.needs_review)
        if name in kept:
            if kept[name].function != row.function:
                conflicts.add(f"tm_duplicate:{kept[name].tag}")
                mine = _merge(mine, ["tm_duplicate_function_differs"])
            if row.needs_review:  # the doubt of the dropped copy stays on the kept one
                kept[name] = replace(kept[name], needs_review=True)
            doubts[name] = _merge(doubts.get(name, []), mine)
            continue
        kept[name] = row
        doubts[name] = mine
    ordered = sorted(kept.items(), key=lambda pair: pair[1].tag)
    written = [
        {"tag": row.tag, "function": row.function, **_review_tag(row.needs_review)}
        for _, row in ordered
    ]
    return written, {row.tag: doubts[name] for name, row in ordered if doubts[name]}


def _sheet_fields(row: SheetRow) -> tuple[Any, ...]:
    return row.edition, row.treatment, row.engine_families


def _sheets(rows: Sequence[SheetRow], conflicts: set[str]) -> tuple[list[dict[str, Any]], Doubts]:
    best: dict[str, tuple[int, str]] = {}
    for row in rows:
        if row.table_id and row.edition_rank > best.get(row.table_id, (-1, "")):
            best[row.table_id] = row.edition_rank
    kept: dict[str, SheetRow] = {}
    doubts: dict[str, list[str]] = {}
    for row in rows:
        if not row.code.strip():
            raise ValueError("sp_row_invalid")
        if row.table_id and row.edition_rank < best[row.table_id]:
            conflicts.add(f"sp_older_edition:{row.table_id}")
            continue
        name = sheet_key(row.code)
        mine = _doubt(row.reasons, row.needs_review)
        if name in kept:
            conflicts.add(f"sp_duplicate:{kept[name].code}")
            if _sheet_fields(kept[name]) != _sheet_fields(row):
                mine = _merge(mine, ["sp_duplicate_differs"])
            if row.needs_review:
                kept[name] = replace(kept[name], needs_review=True)
            doubts[name] = _merge(doubts.get(name, []), mine)
            continue
        kept[name] = row
        doubts[name] = mine
    ordered = sorted(kept.items(), key=lambda pair: pair[1].code)
    written = [
        {
            "code": row.code,
            "edition": row.edition,
            "treatment": row.treatment,
            "engine_families": list(row.engine_families),
            **_review_tag(row.needs_review),
        }
        for _, row in ordered
    ]
    return written, {row.code: doubts[name] for name, row in ordered if doubts[name]}


def _dr(
    rows: Iterable[DrRow], written: Sequence[_Written], aliases: Mapping[str, Sequence[str]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    tasks_of = {item.doc.key: {task_key(code) for code in item.ranges} for item in written}
    owners_of: dict[str, set[str]] = {}
    for item in written:
        for name in _names(item.doc, aliases):
            owners_of.setdefault(name, set()).add(item.doc.key)
    # Identical DR rows (the same DR read twice) are kept once; a doubt on any copy stays.
    unique: dict[str, dict[str, Any]] = {}
    doubts: dict[str, list[str]] = {}
    for row in rows:
        if not row.serial_number.strip() or not row.procedure.strip():
            raise ValueError("dr_row_invalid")
        manual = row.manual
        if manual is not None:
            # As v2 does: the manual named by the DR is found by key, code or alias.
            found = owners_of.get(normalize_code(manual), set())
            manual = next(iter(found)) if len(found) == 1 else manual
        elif row.tasks:
            wanted = {task_key(task) for task in row.tasks}
            owners = [key for key, codes in tasks_of.items() if wanted <= codes]
            manual = owners[0] if len(owners) == 1 else None
        entry: dict[str, Any] = {
            "serial_number": row.serial_number,
            "conditions": list(row.conditions),
            "procedure": row.procedure,
            "reference": row.reference,
            "manual": manual,
            "tasks": list(row.tasks),
        }
        identity = json.dumps(entry)
        if identity not in unique:
            unique[identity] = entry
        if row.needs_review:
            unique[identity]["needs_review"] = True
        doubts[identity] = _merge(doubts.get(identity, []), _doubt(row.reasons, row.needs_review))
    order = sorted(
        unique, key=lambda i: (unique[i]["serial_number"], unique[i]["conditions"],
                               unique[i]["procedure"])
    )
    uncertain = [
        {
            "serial_number": unique[i]["serial_number"],
            "conditions": unique[i]["conditions"],
            "procedure": unique[i]["procedure"],
            "reasons": doubts[i],
        }
        for i in order
        if doubts[i]
    ]
    return [unique[i] for i in order], uncertain


def _civil(
    entries: Entries, aliases: Mapping[str, Sequence[str]], rules: TaskRules, report: IndexReport
) -> tuple[dict[str, bytes], dict[str, Any], dict[str, Any], list[dict[str, str]]]:
    written, manifest_rows = _manuals(entries.manuals, aliases, rules, report)
    conflicts: set[str] = set()
    tags, tag_doubts = _tags(entries.tags, conflicts)
    sheets, sheet_doubts = _sheets(entries.sheets, conflicts)
    dr, dr_doubts = _dr(entries.dr, written, aliases)
    report.conflicts = sorted(conflicts)
    report.tags, report.sheets, report.dr = len(tags), len(sheets), len(dr)

    files: dict[str, bytes] = {}
    tasks: list[dict[str, Any]] = []
    for item in written:
        files[item.path] = _text_bytes(item.lines)
        for code, (start, end) in sorted(item.ranges.items(), key=lambda pair: pair[1]):
            if not 1 <= start <= end <= len(item.lines):
                raise ValueError(f"task_range_outside:{item.doc.key}")
            tasks.append(
                {"manual": item.doc.key, "task": code, "line_start": start, "line_end": end}
            )
    files["tasks.json"] = dump_json(tasks)
    files["machine_tags.json"] = dump_json(tags)
    files["process_sheets.json"] = dump_json(sheets)
    files["dr_recommendations.json"] = dump_json(dr)
    uncertainty = {
        "format": 1,
        "machine_tags": tag_doubts,
        "process_sheets": sheet_doubts,
        "dr_recommendations": dr_doubts,
    }
    documents = [
        {"key": item.doc.key, "status": status}
        for item in written
        if (status := _doc_status(item.doc)) != "ok"
    ]
    return files, {"format": 1, "documents": manifest_rows}, uncertainty, documents


def _doc_status(doc: ManualDoc | CatalogDoc) -> str:
    """Status for ingestion_report.json: `unusable` (not published: no content), the record
    status when it is incomplete (`needs_review`, `blocked`), `ok` otherwise."""
    if not doc.published:
        return "unusable"
    if doc.status in {"needs_review", "blocked"}:
        return doc.status
    return "needs_review" if doc.partial else "ok"


# ---------------------------------------------------------------- EJ200


def _completeness(doc: CatalogDoc) -> tuple[bool, bool, int, str]:
    """Order between two copies of the same issue: the one with everything read comes first."""
    unread = unread_count(doc.lines)
    return not doc.published, doc.partial, unread, doc.document_id


def _ej200(
    entries: Entries, report: IndexReport
) -> tuple[dict[str, bytes], list[dict[str, Any]], dict[str, Any], list[dict[str, str]]]:
    kept: dict[tuple[str, str], CatalogDoc] = {}
    doubts: dict[tuple[str, str], list[str]] = {}
    conflicts: set[str] = set()
    for doc in sorted(entries.catalog, key=_completeness):  # the first copy is the one kept
        if not is_safe_name(doc.document_id):
            raise ValueError("document_id")
        if not doc.code.strip() or not doc.kind.strip():
            raise ValueError("catalog_row_invalid")
        key = catalog_key(doc.kind, doc.code, doc.issue)
        code, names = catalog_code(doc.code, doc.issue)
        doc = replace(doc, code=code, references=(*doc.references, *names))
        status = "blocked" if not doc.published else "needs_review" if doc.partial else ""
        mine = list(dict.fromkeys(doc.reasons)) or ([status] if status else [])
        if key in kept:
            conflicts.add(f"catalog_duplicate:{kept[key].code}")
            # Only a doubt of the dropped copy moves to the kept one: "blocked" would be false.
            mine = mine if doc.partial else []
            if split_lines(kept[key].lines) != split_lines(doc.lines):
                mine = _merge(mine, ["catalog_duplicate_differs"])
            if doc.partial:  # the doubt of the dropped copy stays on the kept one
                kept[key] = replace(kept[key], partial=True)
            doubts[key] = _merge(doubts[key], mine)
            continue
        kept[key] = doc
        doubts[key] = mine

    files: dict[str, bytes] = {}
    rows: list[dict[str, Any]] = []
    uncertain: list[dict[str, Any]] = []
    for key, doc in sorted(kept.items(), key=lambda pair: (pair[1].code, pair[1].issue or "")):
        lines = split_lines(doc.lines)
        content_hash = hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:16]
        files[f"text/{doc.document_id}/{content_hash}.md"] = _text_bytes(lines)
        unread = unread_count(lines)
        if unread:
            report.unread_pages[doc.document_id] = unread
        rows.append(
            {
                "code": doc.code,
                "kind": doc.kind,
                "issue": doc.issue,
                "document_id": doc.document_id,
                "content_hash": content_hash,
                "title": doc.title,
                "published": doc.published,
                "partial": doc.partial,
                "references": [ref for ref in doc.references if ref != doc.code],
            }
        )
        if doubts[key]:
            uncertain.append(
                {
                    "code": doc.code,
                    "issue": doc.issue,
                    "document_id": doc.document_id,
                    "reasons": doubts[key],
                }
            )
    report.documents = len(rows)
    report.conflicts = sorted(conflicts)
    documents = [
        {"document_id": doc.document_id, "status": status}
        for doc in sorted(kept.values(), key=lambda item: (item.code, item.issue or ""))
        if (status := _doc_status(doc)) != "ok"
    ]
    return files, rows, {"format": 1, "catalog": uncertain}, documents


# ---------------------------------------------------------------- uncertainty.json


def _strings(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(
        isinstance(item, str) and item for item in value
    )


def check_uncertainty(program: str, value: Any) -> None:
    """The exact schema v2 reads: any other field or type makes v2 ignore the whole file, so a
    mismatch is a ValueError here, before anything is written."""

    def fail() -> None:
        raise ValueError("uncertainty_invalid")

    if not isinstance(value, dict) or type(value.get("format")) is not int or value["format"] != 1:
        fail()
    if program == "civil":
        if set(value) != {"format", "machine_tags", "process_sheets", "dr_recommendations"}:
            fail()
        for name in ("machine_tags", "process_sheets"):
            group = value[name]
            if not isinstance(group, dict) or not all(
                isinstance(code, str) and code and _strings(reasons)
                for code, reasons in group.items()
            ):
                fail()
        rows, fields = value["dr_recommendations"], {
            "serial_number", "conditions", "procedure", "reasons"}
        if not isinstance(rows, list):
            fail()
        for row in rows:
            if not (
                isinstance(row, dict) and set(row) == fields
                and isinstance(row["serial_number"], str)
                and isinstance(row["procedure"], str)
                and isinstance(row["conditions"], list)
                and all(type(item) is int for item in row["conditions"])
                and _strings(row["reasons"])
            ):
                fail()
    else:
        if set(value) != {"format", "catalog"} or not isinstance(value["catalog"], list):
            fail()
        for row in value["catalog"]:
            if not (
                isinstance(row, dict) and set(row) == {"code", "issue", "document_id", "reasons"}
                and isinstance(row["code"], str)
                and (row["issue"] is None or isinstance(row["issue"], str))
                and isinstance(row["document_id"], str)
                and _strings(row["reasons"])
            ):
                fail()


# ---------------------------------------------------------------- ingresso


_VERSION = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def build_index(
    program: str,
    entries: Entries,
    *,
    version: str,
    aliases: Mapping[str, Sequence[str]] | None = None,
    rules: TaskRules | None = None,
    skipped: Sequence[tuple[str, str]] = (),
) -> KnowledgeIndex:
    """Costruisce e controlla l'indice. Un difetto che farebbe rifiutare la conoscenza a v2 è
    un ValueError con il solo codice del controllo (mai testo dei documenti)."""
    if program not in PROGRAMS:
        raise ValueError(f"program: atteso uno di {', '.join(PROGRAMS)}")
    if not _VERSION.match(version) or version in {".", ".."}:
        raise ValueError("version: solo lettere, cifre, punto, trattino e trattino basso")
    rules = rules or TaskRules()
    report = IndexReport(program=program, version=version, skipped=list(skipped))
    dropped: Counter[str] = Counter(entries.dropped)

    if program == "civil":
        files, manifest, uncertainty, documents = _civil(entries, aliases or {}, rules, report)
        if entries.catalog:
            dropped["not_in_program:catalog"] += len(entries.catalog)
    else:
        files, catalog, uncertainty, documents = _ej200(entries, report)
        for name in ("manuals", "tags", "sheets", "dr"):
            if getattr(entries, name):
                dropped[f"not_in_program:{name}"] += len(getattr(entries, name))
        files["catalog.json"] = dump_json(catalog)
    report.dropped = dict(sorted(dropped.items()))
    # No version inside either file: same content, same bytes, same fingerprint.
    check_uncertainty(program, uncertainty)
    files[UNCERTAINTY] = dump_json(uncertainty)
    # Not read by v2: what the run could not put in the index, codes and counts only.
    files[INGESTION_REPORT] = dump_json(
        {"format": 1, "documents": documents, "dropped": report.dropped,
         "not_read": len(report.skipped)}
    )
    if program == "civil":
        fingerprint = _fingerprint({**files, "manifest.json": dump_json(manifest)})
        files["manifest.json"] = dump_json({"format": 1, "version": version, **manifest})
    else:
        fingerprint = _fingerprint(files)
    return KnowledgeIndex(program, version, files, fingerprint, report)
