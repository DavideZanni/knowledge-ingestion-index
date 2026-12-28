"""Adattatori che portano DR, SP e TM nel percorso della pipeline: un estrattore riceve
`(DocumentRef, pagine)` e restituisce `Extracted` (estrazione, controlli, prove). Il client del
modello è passato dal chiamante; qui non si crea nessuna connessione."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from ingestion.extractors import dr as dr_mod
from ingestion.extractors import sp as sp_mod
from ingestion.extractors import tm as tm_mod
from ingestion.llm import ModelClient, ModelSettings
from ingestion.models import (
    CheckResult,
    DocumentRef,
    Evidence,
    Extraction,
    FileStatus,
    PageResult,
    ReasonCode,
    StepVersion,
)
from ingestion.readers.doc import read_doc
from ingestion.readers.docx import DocxError, read_docx


@dataclass(frozen=True)
class Extracted:
    """`extraction` None: nessun record, il file finisce in `file_status` con i `reasons`."""

    extraction: Extraction | None
    checks: list[CheckResult]
    evidence: list[Evidence] = field(default_factory=list, repr=False)
    file_status: FileStatus | None = None
    reasons: list[ReasonCode] = field(default_factory=list)


@dataclass(frozen=True)
class TypedExtractor:
    """Funzione di estrazione più i campi che entrano nell'impronta della pipeline (cambiare
    estrattore, controlli, modello o prompt cambia la chiave del record)."""

    run: Callable[[DocumentRef, list[PageResult]], Extracted]
    extractor: StepVersion
    checks: StepVersion
    model: str | None = None
    prompt_version: str | None = None

    def __call__(self, ref: DocumentRef, pages: list[PageResult]) -> Extracted:
        return self.run(ref, pages)

    @property
    def pipeline_fields(self) -> dict:
        """Restituisce estrattore, controlli, modello e versione del prompt come dizionario."""
        return {"extractor": self.extractor, "checks": self.checks, "model": self.model,
                "prompt_version": self.prompt_version}


def _checks_step(step: StepVersion) -> StepVersion:
    return StepVersion(name=f"{step.name}_checks", version=step.version)


def sp_extractor(client: sp_mod.PageClient, *, model_id: str | None = None) -> TypedExtractor:
    """Crea l'estrattore per i documenti SP a partire dal client del modello."""
    def run(ref: DocumentRef, pages: list[PageResult]) -> Extracted:
        extraction = sp_mod.extract_sp(ref, pages, client, model_id=model_id)
        return Extracted(extraction, sp_mod.check_sp(extraction))

    return TypedExtractor(run, sp_mod.EXTRACTOR, _checks_step(sp_mod.EXTRACTOR), model_id,
                          sp_mod.PROMPT_VERSION)


def tm_extractor(client: sp_mod.PageClient, *, model_id: str | None = None,
                 render: Callable[[int], bytes] | None = None) -> TypedExtractor:
    """Crea l'estrattore per i documenti TM; render produce l'immagine di una pagina."""
    def run(ref: DocumentRef, pages: list[PageResult]) -> Extracted:
        extraction = tm_mod.extract_tm(ref, pages, client, model_id=model_id, render=render)
        return Extracted(extraction, tm_mod.check_tm(extraction))

    return TypedExtractor(run, tm_mod.EXTRACTOR, _checks_step(tm_mod.EXTRACTOR), model_id,
                          tm_mod.PROMPT_VERSION)


def dr_extractor(client: ModelClient, settings: ModelSettings, *,
                 inventory: Sequence[dr_mod.ProcedureEntry] | None = None) -> TypedExtractor:
    """Crea l'estrattore per i documenti DR; l'inventario delle procedure è facoltativo."""
    def run(ref: DocumentRef, pages: list[PageResult]) -> Extracted:
        result = dr_mod.extract_dr(ref, pages, client, settings)
        if result.doc is None:
            return Extracted(None, result.checks, result.evidence, result.file_status,
                             result.reasons)
        checks = (dr_mod.check_dr(ref, result.doc, inventory) if inventory is not None
                  else result.checks)
        return Extracted(result.doc, checks, result.evidence)

    return TypedExtractor(run, dr_mod.EXTRACTOR, _checks_step(dr_mod.EXTRACTOR),
                          settings.model_id, dr_mod.PROMPT_VERSION)


def extract_dr_procedure_bytes(ref: DocumentRef, data: bytes, extension: str) -> Extracted:
    """Estrae procedure .doc/.docx in locale e senza passare da un client del modello."""
    if extension == ".docx":
        try:
            content = read_docx(data)
        except DocxError:
            return Extracted(None, [], file_status=FileStatus.rejected,
                             reasons=[ReasonCode.unreadable_document])
        has_text = (any(p.text.strip() for p in content.paragraphs)
                    or any(cell.strip() for table in content.tables for row in table.rows
                           for cell in row)
                    or any(text.strip() for text in (*content.headers, *content.footers)))
        if not has_text:
            return Extracted(None, [], file_status=FileStatus.blocked,
                             reasons=[ReasonCode.no_text])
        doc = dr_mod.extract_procedure(ref, content)
    elif extension == ".doc":
        legacy = read_doc(data)
        if not legacy.paragraphs:
            reason = legacy.reason or ReasonCode.no_text
            return Extracted(None, [], file_status=legacy.status, reasons=[reason])
        doc = dr_mod.procedure_from_legacy(ref, legacy)
    else:
        return Extracted(None, [], file_status=FileStatus.rejected,
                         reasons=[ReasonCode.unsupported_extension])
    return Extracted(doc, dr_mod.check_procedure(doc))
