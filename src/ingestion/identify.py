"""Riconoscimento di SPM e RM dal nome (spec I01 §2.1; DI01-2, -3, -4). Non solleva mai per
l'input: ogni nome inatteso diventa un Rejection con motivo."""

import hashlib
import re
from pathlib import PurePosixPath

from ingestion.config import Settings
from ingestion.extractors.sp import SpName, parse_sp_name
from ingestion.extractors.tm import TmName, parse_tm_name
from ingestion.models import (
    DocType,
    DocumentRef,
    FamilySource,
    ReasonCode,
    Rejection,
    SourceRef,
    VersionKind,
    VersionRef,
)

KNOWN_TYPES = {
    "SPM": DocType.SPM,
    "MANUAL": DocType.RM,
    "DR": DocType.DR,
    "SP": DocType.SP,
    "TM": DocType.TM,
}
CHAPTER_RE = re.compile(r"(?i)ch(\d+)")
# Forme di versione riconoscibili ma non valide per SPM/RM.
REVISION_RE = re.compile(r"(?i)rev(\d+)")
MALFORMED_VERSION_RE = re.compile(r"(?i)ch.*|rev\d+|\d{8}|ed_?\d+")
# Etichette delle procedure DR viste nel corpus, incluso il refuso «Rapair» nei nomi reali.
PROCEDURE_LABELS = frozenset({("repair", "procedure"), ("rapair", "procedure")})


def dr_qualifiers_valid(qualifiers: list[str], suffix: str) -> bool:
    """Segmenti tra codice e revisione: nessuno, `Final` o, solo per Word, l'etichetta."""
    if qualifiers in ([], ["Final"]):
        return True
    return (suffix in {".doc", ".docx"}
            and tuple(q.casefold() for q in qualifiers) in PROCEDURE_LABELS)


def identify(key: str, data: bytes, settings: Settings, *, source_version_id: str | None = None,
             source_etag: str | None = None) -> DocumentRef | Rejection:
    """Riconosce un file da chiave e contenuto: dà il documento o il rifiuto."""
    def reject(reason: ReasonCode) -> Rejection:
        return Rejection(key=key, reason=reason)

    if not key.startswith(settings.source_prefix):
        return reject(ReasonCode.unknown_folder)
    name = key[len(settings.source_prefix):]
    if "/" in name:
        return reject(ReasonCode.in_subfolder)
    suffix = PurePosixPath(name).suffix.lower()
    if not suffix:
        return reject(ReasonCode.unsupported_extension)
    if suffix not in settings.allowed_extensions:
        return reject(ReasonCode.unsupported_extension)

    segments = name[: -len(suffix)].split("_")
    doc_type = KNOWN_TYPES.get(segments[0].upper())
    if len(segments) < 2 or doc_type is None:
        return reject(ReasonCode.unparsable_name)
    if doc_type not in settings.supported_types:
        return reject(ReasonCode.type_not_supported)
    if suffix in {".doc", ".docx"}:
        if doc_type is not DocType.DR:
            return reject(ReasonCode.unsupported_extension)

    stem = name[: -len(suffix)]
    source = SourceRef(program=settings.program, key=key, size_bytes=len(data),
                       sha256=hashlib.sha256(data).hexdigest(),
                       source_version_id=source_version_id, source_etag=source_etag)
    if doc_type is DocType.SP:
        return _sp_ref(stem, source)
    if doc_type is DocType.TM:
        return _tm_ref(stem, source)
    if doc_type is DocType.DR:
        return _dr_ref(segments, suffix, source)

    last = segments[-1]
    chapter = CHAPTER_RE.fullmatch(last)
    if chapter is None:
        if MALFORMED_VERSION_RE.fullmatch(last):
            return reject(ReasonCode.unparsable_version)
        return reject(ReasonCode.missing_version)
    if len(segments) < 3 or not segments[1]:
        return reject(ReasonCode.unparsable_name)

    doc_code = segments[1]
    scope = "_".join(segments[2:-1]) or None
    family = next((f for prefix, f in settings.family_prefixes.items()
                   if doc_code.upper().startswith(prefix)), None)
    return DocumentRef(
        doc_type=doc_type,
        doc_code=doc_code,
        scope=scope,
        version=VersionRef(kind=VersionKind.chapter, label=last, ordinal=(int(chapter[1]),)),
        family=family,
        family_source=FamilySource.name if family else None,
        source=source,
    )


def _sp_ref(stem: str, source: SourceRef) -> DocumentRef | Rejection:
    parsed = parse_sp_name(stem)
    if not isinstance(parsed, SpName):
        return Rejection(key=source.key, reason=parsed)
    return DocumentRef(doc_type=DocType.SP, doc_code=parsed.table_id, scope=None,
                       version=parsed.version, family=None, family_source=None, source=source)


def _tm_ref(stem: str, source: SourceRef) -> DocumentRef | Rejection:
    parsed = parse_tm_name(stem)
    if not isinstance(parsed, TmName):
        return Rejection(key=source.key, reason=parsed)
    return DocumentRef(doc_type=DocType.TM, doc_code="TM", scope=None, version=parsed.version,
                       family=None, family_source=None, source=source)


def _dr_ref(segments: list[str], suffix: str, source: SourceRef) -> DocumentRef | Rejection:
    """`DR_<codice>[_Final]_revN`; per .doc/.docx anche `DR_<codice>_Repair_Procedure_revN`."""
    revision = REVISION_RE.fullmatch(segments[-1])
    if revision is None:
        # Con due soli segmenti l'ultimo è il codice, non una versione.
        malformed = len(segments) > 2 and MALFORMED_VERSION_RE.fullmatch(segments[-1])
        reason = ReasonCode.unparsable_version if malformed else ReasonCode.missing_version
        return Rejection(key=source.key, reason=reason)
    middle = segments[1:-1]
    if not middle or not middle[0] or not dr_qualifiers_valid(middle[1:], suffix):
        return Rejection(key=source.key, reason=ReasonCode.unparsable_name)
    try:
        ordinal = int(revision[1])
    except ValueError:
        return Rejection(key=source.key, reason=ReasonCode.unparsable_version)
    return DocumentRef(
        doc_type=DocType.DR, doc_code=middle[0], scope=None,
        version=VersionRef(kind=VersionKind.revision, label=segments[-1],
                           ordinal=(ordinal,)),
        family=None, family_source=None, source=source)
