"""Contratti condivisi v0 di ingestion_v2 (spec I01 §2). Provvisori (P-2): cambiano solo con una
decisione registrata e un'analisi d'impatto."""

import hashlib
import json
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, Protocol, Self

from pydantic import BaseModel, ConfigDict, Discriminator, Field, Tag, model_validator


class Contract(BaseModel):
    """Base dei contratti: modelli immutabili che rifiutano campi sconosciuti."""

    model_config = ConfigDict(frozen=True, extra="forbid")


# --- Enumerazioni -------------------------------------------------------------------------------


class Program(StrEnum):
    """Programma a cui appartiene il documento."""

    civil = "civil"
    ej200 = "ej200"


class DocType(StrEnum):
    """Tipo di documento."""

    SPM = "SPM"
    RM = "RM"
    DR = "DR"
    DR_PROC = "DR_PROC"
    SP = "SP"
    TM = "TM"
    RDR = "RDR"
    RN = "RN"
    RI = "RI"


class Family(StrEnum):
    """Famiglia di motori del documento."""

    GENX = "GENX"
    LEAP = "LEAP"
    EJ200 = "EJ200"


class FamilySource(StrEnum):
    """Da dove si è ricavata la famiglia: nome del file o testo."""

    name = "name"
    text = "text"


class VersionKind(StrEnum):
    """Genere di indicazione di versione del documento."""

    chapter = "chapter"
    revision = "revision"
    date = "date"
    edition_date = "edition_date"
    issue = "issue"


class GlyphHealth(StrEnum):
    """Stato di salute dei caratteri del testo di una pagina."""

    ok = "ok"
    degraded = "degraded"
    broken = "broken"


class PageSource(StrEnum):
    """Origine del contenuto di una pagina: testo nativo o lettura visiva."""

    native = "native"
    visual = "visual"


class PageOutcome(StrEnum):
    """Esito della lettura di una pagina."""

    native = "native"
    visual = "visual"
    needs_review = "needs_review"
    failed = "failed"
    corrected = "corrected"  # I11: pagina sostituita da una correzione umana
    # D-115: pagina senza livello testo letta dal modello e confermata da una seconda lettura
    # indipendente (altro modello): provata, ma distinta da una prova sul testo nativo (O-15).
    cross_checked = "cross_checked"


class EvidenceSubject(StrEnum):
    """Cosa è provato da una prova: parola, campo o riga di tabella."""

    token = "token"
    field = "field"
    table_row = "table_row"


class EvidenceStatus(StrEnum):
    """Stato di verifica di una prova."""

    verified = "verified"
    unverified = "unverified"
    not_required = "not_required"


class EvidenceSource(StrEnum):
    """Fonte da cui viene una prova."""

    text_layer_pdfium = "text_layer_pdfium"
    text_layer_pdfplumber = "text_layer_pdfplumber"
    ocr = "ocr"
    second_model_reading = "second_model_reading"
    human = "human"


class Independence(StrEnum):
    """Grado di indipendenza di una prova rispetto alla lettura."""

    independent = "independent"
    partial = "partial"
    same_source = "same_source"


# Tabella provvisoria fonte della prova → grado (DI01-11 a). Per ora solo ciò che O-15 fissa:
# due estrattori dello stesso livello testo sono la stessa fonte. Gli altri gradi li decide
# una persona quando le prove si usano davvero (I03).
INDEPENDENCE_FOR_TEXT_LAYER: dict[EvidenceSource, Independence] = {
    EvidenceSource.text_layer_pdfium: Independence.same_source,
    EvidenceSource.text_layer_pdfplumber: Independence.same_source,
}


class CheckLevel(StrEnum):
    """Gravità del risultato di un controllo."""

    ok = "ok"
    warning = "warning"
    needs_review = "needs_review"
    block = "block"


class RecordStatus(StrEnum):
    """Stato di un record estratto."""

    ok = "ok"
    needs_review = "needs_review"
    blocked = "blocked"


class FileStatus(StrEnum):
    """Stato finale di un file nel giro."""

    ok = "ok"
    needs_review = "needs_review"
    blocked = "blocked"
    rejected = "rejected"
    failed_technical = "failed_technical"
    failed_bug = "failed_bug"


class ReasonLevel(StrEnum):
    """Livello a cui si riferisce un motivo: file, pagina o controllo."""

    file = "file"
    page = "page"
    check = "check"


class RunStatus(StrEnum):
    """Stato complessivo del giro."""

    completed = "completed"
    completed_with_issues = "completed_with_issues"


class ReasonCode(StrEnum):
    """Codice del motivo per cui un file o una pagina non è andata a buon fine."""

    unknown_folder = "unknown_folder"
    in_subfolder = "in_subfolder"
    unsupported_extension = "unsupported_extension"
    unparsable_name = "unparsable_name"
    unparsable_version = "unparsable_version"
    missing_version = "missing_version"
    type_not_supported = "type_not_supported"
    unreadable_pdf = "unreadable_pdf"
    no_pages = "no_pages"
    no_text = "no_text"
    pages_failed = "pages_failed"
    reader_unavailable = "reader_unavailable"
    store_record_invalid = "store_record_invalid"
    store_write_failed = "store_write_failed"
    unexpected_error = "unexpected_error"
    store_conflict = "store_conflict"
    page_missing = "page_missing"
    native_failed = "native_failed"
    visual_reading_unavailable = "visual_reading_unavailable"
    family_unknown = "family_unknown"
    evidence_not_required = "evidence_not_required"
    duplicate_content = "duplicate_content"
    model_unavailable = "model_unavailable"
    model_request_rejected = "model_request_rejected"
    model_refused = "model_refused"
    schema_invalid = "schema_invalid"
    fidelity_check_failed = "fidelity_check_failed"
    decision_missing = "decision_missing"
    conversion_required = "conversion_required"
    unreadable_document = "unreadable_document"
    unsupported_table_id = "unsupported_table_id"
    no_decision_section = "no_decision_section"
    anchors_not_found = "anchors_not_found"
    decision_blocks_inconsistent = "decision_blocks_inconsistent"
    edition_mismatch = "edition_mismatch"
    independent_proof_missing = "independent_proof_missing"
    message_invalid = "message_invalid"
    source_unavailable = "source_unavailable"
    dead_lettered = "dead_lettered"
    inventory_incomplete = "inventory_incomplete"
    queue_unavailable = "queue_unavailable"


# --- Catalogo dei motivi (§2.6) -----------------------------------------------------------------


class ReasonInfo(Contract):
    """Voce del catalogo dei motivi: livello, stato, messaggio e azione."""

    level: ReasonLevel
    status: FileStatus | None
    message: str
    action: str | None


class ReasonView(Contract):
    """Motivo pronto da mostrare: codice, messaggio e azione."""

    code: ReasonCode
    message: str
    action: str | None


_R, _F, _P, _C = ReasonCode, ReasonLevel.file, ReasonLevel.page, ReasonLevel.check
_REJ, _BLK, _REVIEW = FileStatus.rejected, FileStatus.blocked, FileStatus.needs_review
_TECH, _BUG = FileStatus.failed_technical, FileStatus.failed_bug
_RENAME = "Rinomina il file secondo la convenzione e ricaricalo nella cartella di arrivo."

REASONS: dict[ReasonCode, ReasonInfo] = {
    _R.unknown_folder: ReasonInfo(
        level=_F, status=_REJ, message="Il file non è nella cartella di arrivo prevista.",
        action="Carica il file nella cartella di arrivo del programma."),
    _R.in_subfolder: ReasonInfo(
        level=_F, status=_REJ, message="Il file è in una sottocartella, che non viene elaborata.",
        action="Sposta il file direttamente nella cartella di arrivo."),
    _R.unsupported_extension: ReasonInfo(
        level=_F, status=_REJ, message="Il formato del file non è gestito.",
        action="Carica il documento in formato PDF."),
    _R.unparsable_name: ReasonInfo(
        level=_F, status=_REJ,
        message="Dal nome non si riconoscono il tipo e il codice del documento.",
        action=_RENAME),
    _R.unparsable_version: ReasonInfo(
        level=_F, status=_REJ,
        message="La versione nel nome ha una forma inattesa per questo tipo.",
        action=_RENAME),
    _R.missing_version: ReasonInfo(
        level=_F, status=_REJ, message="Nel nome manca la versione del documento.",
        action=_RENAME),
    _R.type_not_supported: ReasonInfo(
        level=_F, status=_REJ, message="Questo tipo di documento non è ancora elaborato.",
        action="Nessuna azione: il file sarà elaborato quando il tipo sarà gestito."),
    _R.unreadable_pdf: ReasonInfo(
        level=_F, status=_REJ, message="Il PDF non si apre: è danneggiato, cifrato o vuoto.",
        action="Controlla il file all'origine e ricaricane una copia integra."),
    _R.no_pages: ReasonInfo(
        level=_F, status=_REJ, message="Il PDF non contiene pagine leggibili.",
        action="Controlla il file all'origine e ricaricane una copia integra."),
    _R.no_text: ReasonInfo(
        level=_C, status=_BLK, message="Nessuna pagina del documento ha testo leggibile.",
        action="Verifica il documento: un manuale digitale deve avere testo; segnala il caso."),
    _R.pages_failed: ReasonInfo(
        level=_F, status=_BLK,
        message="Alcune pagine non sono state lette: il documento è incompleto.",
        action="Controlla le pagine indicate; il documento resta bloccato finché non sono lette."),
    _R.reader_unavailable: ReasonInfo(
        level=_F, status=_TECH, message="Il lettore dei documenti non era disponibile.",
        action="Nessuna azione: il file sarà ritentato al prossimo giro."),
    _R.store_record_invalid: ReasonInfo(
        level=_F, status=_TECH,
        message="Un'estrazione già registrata per questo file non è valida.",
        action="Segnala il caso: il record va controllato, non viene sovrascritto."),
    _R.store_write_failed: ReasonInfo(
        level=_F, status=_TECH, message="La registrazione dell'estrazione non è riuscita.",
        action="Nessuna azione: il file sarà ritentato al prossimo giro."),
    _R.unexpected_error: ReasonInfo(
        level=_F, status=_BUG, message="Errore imprevisto durante l'elaborazione.",
        action="Segnala il caso agli sviluppatori con il tipo di errore indicato."),
    _R.store_conflict: ReasonInfo(
        level=_F, status=_BUG,
        message="Un'estrazione diversa è già registrata con la stessa chiave.",
        action="Segnala il caso agli sviluppatori: il record esistente non viene toccato."),
    _R.page_missing: ReasonInfo(
        level=_P, status=None, message="Il lettore non ha restituito questa pagina.", action=None),
    _R.native_failed: ReasonInfo(
        level=_P, status=None, message="La lettura del testo della pagina non è riuscita.",
        action=None),
    _R.visual_reading_unavailable: ReasonInfo(
        level=_P, status=None,
        message="La pagina richiede una lettura visiva, non ancora disponibile.",
        action=None),
    _R.family_unknown: ReasonInfo(
        level=_C, status=None, message="La famiglia del motore non si riconosce dal nome.",
        action=None),
    _R.evidence_not_required: ReasonInfo(
        level=_C, status=None,
        message="Testo nativo copiato dal livello testo: la prova di fedeltà non serve.",
        action=None),
    _R.duplicate_content: ReasonInfo(
        level=_F, status=None, message="Lo stesso contenuto è già registrato sotto un altro nome.",
        action=None),
    _R.model_unavailable: ReasonInfo(
        level=_F, status=_TECH, message="Il servizio di lettura non era disponibile.",
        action="Nessuna azione: il file sarà ritentato al prossimo giro."),
    _R.model_request_rejected: ReasonInfo(
        level=_F, status=_TECH, message="La richiesta al servizio di lettura è stata rifiutata.",
        action="Segnala il caso agli sviluppatori con il tipo indicato."),
    _R.model_refused: ReasonInfo(
        level=_P, status=None, message="Il servizio di lettura ha rifiutato di leggere la pagina.",
        action=None),
    _R.schema_invalid: ReasonInfo(
        level=_F, status=_BLK,
        message="La lettura della pagina non ha prodotto un risultato valido.",
        action="Controlla le pagine indicate; il documento resta bloccato finché non sono lette."),
    _R.fidelity_check_failed: ReasonInfo(
        level=_C, status=None,
        message="Il testo letto dal modello non è confermato dal documento.",
        action="Verifica a mano i valori indicati."),
    _R.decision_missing: ReasonInfo(
        level=_C, status=None,
        message="Per questa raccomandazione il testo non indica una decisione.",
        action="Verifica a mano la decisione indicata."),
    _R.conversion_required: ReasonInfo(
        level=_F, status=_REVIEW,
        message="Il documento è in un formato non leggibile direttamente (.doc).",
        action="Converti il file in DOCX e ricaricalo."),
    _R.unreadable_document: ReasonInfo(
        level=_F, status=_REJ, message="Il documento non si apre: è danneggiato o non valido.",
        action="Controlla il file all'origine e ricaricane una copia integra."),
    _R.unsupported_table_id: ReasonInfo(
        level=_F, status=_REJ, message="La tabella indicata nel nome del file non è gestita.",
        action=_RENAME),
    _R.no_decision_section: ReasonInfo(
        level=_F, status=_REVIEW, message="Nel documento non si trova la sezione Decision.",
        action="Verifica a mano il documento."),
    _R.anchors_not_found: ReasonInfo(
        level=_C, status=None,
        message="Il testo della decisione non si ritrova nel documento.",
        action="Verifica a mano il testo della decisione."),
    _R.decision_blocks_inconsistent: ReasonInfo(
        level=_C, status=None,
        message="Le pagine della sezione Decision sono incoerenti tra loro.",
        action="Verifica a mano le pagine della sezione Decision."),
    _R.edition_mismatch: ReasonInfo(
        level=_C, status=None,
        message="L'edizione scritta nel documento non coincide con quella del nome del file.",
        action="Verifica a mano l'edizione e, se serve, correggi il nome del file."),
    _R.independent_proof_missing: ReasonInfo(
        level=_C, status=None,
        message="Non c'è una prova indipendente del testo letto dal modello.",
        action="Verifica a mano i valori letti."),
    _R.message_invalid: ReasonInfo(
        level=_F, status=_TECH, message="Il messaggio in coda non è interpretabile.",
        action="Segnala il caso agli sviluppatori: il messaggio è stato messo da parte."),
    _R.source_unavailable: ReasonInfo(
        level=_F, status=_TECH, message="Il file non era leggibile alla sorgente.",
        action="Nessuna azione: il file sarà ritentato; se persiste, controlla che sia ancora "
               "nella cartella di arrivo."),
    _R.dead_lettered: ReasonInfo(
        level=_F, status=_TECH,
        message="Il file ha esaurito i tentativi ed è stato messo da parte.",
        action="Segnala il caso agli sviluppatori con il tipo di errore indicato."),
    _R.inventory_incomplete: ReasonInfo(
        level=_C, status=None,
        message="L'elenco dei file alla sorgente si è interrotto: l'inventario è incompleto.",
        action="Ripeti la riconciliazione; nessun file è stato considerato assente."),
    _R.queue_unavailable: ReasonInfo(  # D-99, testo provvisorio
        level=_F, status=_TECH, message="La coda non ha risposto: il file sarà riprovato.",
        action="Nessuna azione: se persiste, controlla lo stato della coda."),
}


def reason_view(code: ReasonCode) -> ReasonView:
    """Dà il messaggio e l'azione del catalogo per il codice ricevuto."""
    info = REASONS[code]
    return ReasonView(code=code, message=info.message, action=info.action)


# --- Identità e versione (§2.1) -----------------------------------------------------------------


class SourceFile(Contract):
    """File di arrivo: chiave, contenuto e versione alla sorgente."""

    key: str
    data: bytes = Field(repr=False)
    source_version_id: str | None = None
    source_etag: str | None = None


class SourceRef(Contract):
    """Riferimento al file sorgente: programma, chiave, dimensione e hash."""

    program: Program
    key: str
    size_bytes: int = Field(ge=0)
    sha256: str
    source_version_id: str | None = None
    source_etag: str | None = None


class VersionRef(Contract):
    """Versione di un documento: genere, etichetta e ordine."""

    kind: VersionKind
    label: str
    ordinal: tuple[int, ...]


class DocumentRef(Contract):
    """Riferimento a un documento riconosciuto: tipo, codice, versione, famiglia e origine."""

    doc_type: DocType
    doc_code: str
    scope: str | None
    version: VersionRef
    family: Family | None
    family_source: FamilySource | None
    source: SourceRef

    @property
    def document_key(self) -> str:
        """Chiave testuale del documento (tipo, codice e ambito)."""
        return f"{self.doc_type}|{self.doc_code}|{self.scope or ''}"


class Rejection(Contract):
    """File rifiutato: chiave e motivo."""

    key: str
    reason: ReasonCode
    details: dict[str, str] = Field(default_factory=dict)


# --- Pagine (§2.2) ------------------------------------------------------------------------------


class BBox(Contract):
    """Punti PDF, origine in alto a sinistra."""

    x0: float
    top: float
    x1: float
    bottom: float

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.x0 > self.x1 or self.top > self.bottom:
            raise ValueError("bbox requires x0 <= x1 and top <= bottom")
        return self


def center_inside(inner: BBox | None, outer: BBox | None) -> bool:
    """Il centro del primo riquadro sta nel secondo; falso se uno dei due manca."""
    if inner is None or outer is None:
        return False
    cx, cy = (inner.x0 + inner.x1) / 2, (inner.top + inner.bottom) / 2
    return outer.x0 <= cx <= outer.x1 and outer.top <= cy <= outer.bottom


class TextLine(Contract):
    """Riga di testo con la sua posizione nella pagina."""

    text: str
    bbox: BBox | None


class TextSpan(Contract):
    """Porzione di testo di una pagina con la sua posizione."""

    text: str
    page_number: int = Field(ge=1)
    bbox: BBox | None


class TableCell(Contract):
    """Cella di una tabella con testo e posizione."""

    table_index: int = Field(ge=0)
    row: int = Field(ge=0)
    col: int = Field(ge=0)
    text: str
    bbox: BBox | None


class StepVersion(Contract):
    """Nome e versione di un passo della pipeline."""

    name: str
    version: str


class PageProfile(Contract):
    """Profilo di una pagina: testo, caratteri, immagini, tabelle e rotazione."""

    page_number: int = Field(ge=1)
    has_text: bool
    glyph_health: GlyphHealth
    image_cover: float = Field(ge=0, le=1)
    vector_text: bool
    ruled_tables: int = Field(ge=0)
    rotation: Literal[0, 90, 180, 270]
    repeated_lines: list[str] = Field(default_factory=list)


class PageText(Contract):
    """Testo letto da una pagina: righe, celle e parti ripetute o cancellate."""

    page_number: int = Field(ge=1)
    source: PageSource
    reader: StepVersion
    lines: list[TextLine] = Field(default_factory=list)
    cells: list[TableCell] = Field(default_factory=list)
    header_footer: list[str] = Field(default_factory=list)
    deleted_text: list[TextSpan] = Field(default_factory=list)
    changed_in_issue: list[TextSpan] = Field(default_factory=list)
    model: str | None = None
    prompt_version: str | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        for span in [*self.deleted_text, *self.changed_in_issue]:
            if span.page_number != self.page_number:
                raise ValueError("every span must belong to the page")
        if self.source != PageSource.visual and (self.model or self.prompt_version):
            raise ValueError("model and prompt_version are allowed only for visual pages")
        return self


class FigureDimension(Contract):
    """Una quota scritta in un disegno. `confirmed`: le stesse cifre sono nel testo del PDF, o le
    ha lette anche un altro modello."""

    label: str | None = None
    quantity: str
    value: str
    tolerance: str | None = None
    confirmed: bool


class PageFigure(Contract):
    """Un disegno, una foto, oppure una tabella o un testo incollati come immagine."""

    kind: Literal["drawing", "photo", "text"]
    number: str | None = None
    description: str | None = None
    text: str | None = None
    text_confirmed: bool = False
    dimensions: list[FigureDimension] = Field(default_factory=list)


class PageResult(Contract):
    """Risultato di una pagina: esito, motivi, eventuale testo e che cosa dicono le figure. Senza
    figure il JSON è quello di sempre."""

    page_number: int = Field(ge=1)
    outcome: PageOutcome
    reasons: list[ReasonCode] = Field(default_factory=list)
    text: PageText | None
    figures: list[PageFigure] = Field(default_factory=list, repr=False,
                                      exclude_if=lambda found: not found)
    figures_unread: bool = Field(default=False, exclude_if=lambda unread: not unread)
    # Che cosa resta da controllare, dato per dato («manca: …»): solo qui, mai nel Markdown.
    in_doubt: list[str] = Field(default_factory=list, repr=False,
                                exclude_if=lambda doubts: not doubts)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.outcome in {PageOutcome.failed, PageOutcome.needs_review} and not self.reasons:
            raise ValueError(f"outcome {self.outcome} requires at least one reason")
        if self.text is not None and self.text.page_number != self.page_number:
            raise ValueError("text must belong to the page")
        return self


# --- Estrazione (§2.4) --------------------------------------------------------------------------


class PipelineVersion(Contract):
    """Versioni dei passi della pipeline usati per un'estrazione."""

    reader: StepVersion
    extractor: StepVersion
    checks: StepVersion
    model: str | None = None
    prompt_version: str | None = None

    @property
    def fingerprint(self) -> str:
        """Impronta breve (12 caratteri) che identifica queste versioni."""
        canonical = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:12]


class ManualExtraction(Contract):
    """Estrazione di un manuale (SPM o RM): pagine e codici dei compiti."""

    doc_type: DocType
    pages: list[PageResult]
    task_codes: dict[str, list[int]]
    extractor: StepVersion
    model: None = None
    prompt_version: None = None

    @model_validator(mode="after")
    def _manual_type(self) -> Self:
        if self.doc_type not in {DocType.SPM, DocType.RM}:
            raise ValueError("ManualExtraction is only for SPM and RM")
        return self


# --- Tipi di estrazione di I06, I07, I08 (D-54, D-55) -------------------------------------------


class CellRef(Contract):
    """Indirizzo di una cella: tabella, riga e colonna."""

    table_index: int = Field(ge=0)
    row: int = Field(ge=0)
    col: int = Field(ge=0)


class RowStatus(StrEnum):
    """Stato di una riga estratta."""

    ok = "ok"
    needs_review = "needs_review"
    annullata = "annullata"


class DrDecision(StrEnum):
    """Decisione presa su un documento DR."""

    reject = "reject"
    accept_as_is = "accept_as_is"
    repair = "repair"


class DrHeader(Contract):
    """Intestazione di un DR: modello motore, parte, ATA e seriali."""

    engine_model: str | None
    part: str | None
    ata: str | None
    serials: list[str]


class DrRecommendation(Contract):
    """Una riga = un S/N per una condizione (unità del riferimento D-49)."""

    serial: str | None
    serial_original: str | None
    condition_no: int | None
    condition_quote: str
    decision: DrDecision | None
    decision_source: Literal["keyword", "model", "none"]
    decision_quote: str | None
    task_refs: list[str]
    page_number: int = Field(ge=1)

    @model_validator(mode="after")
    def _decision_source_consistent(self) -> Self:
        if (self.decision is None) != (self.decision_source == "none"):
            raise ValueError("decision is None exactly when decision_source is 'none'")
        return self


class DrAttachment(Contract):
    """Allegato citato in un DR, con la pagina della citazione."""

    cited: str
    cited_page: int = Field(ge=1)


class DrDoc(Contract):
    """Estrazione di un documento DR: intestazione, raccomandazioni e allegati."""

    doc_type: Literal[DocType.DR] = DocType.DR
    pages: list[PageResult]
    header: DrHeader
    recommendations: list[DrRecommendation]
    attachments: list[DrAttachment]
    extractor: StepVersion
    model: str
    prompt_version: str


class ProcedureSection(Contract):
    """Sezione di una procedura: titolo, genere e paragrafi."""

    title: str | None
    kind: Literal["section", "warning", "caution", "note"]
    paragraphs: list[str]


class ProcedureTable(Contract):
    """Tabella di una procedura: sezione di appartenenza e righe."""

    section_index: int = Field(ge=0)
    rows: list[list[str]]


class ProcedureFigure(Contract):
    """Solo riferimento: il contenuto della figura non è letto."""

    index: int = Field(ge=0)
    format: str
    size_bytes: int = Field(ge=0)
    sha256: str
    after_paragraph: int = Field(ge=0)


class ProcedureDoc(Contract):
    """Estrazione di una procedura DR: sezioni, tabelle e figure."""

    doc_type: Literal[DocType.DR_PROC] = DocType.DR_PROC
    pages: list[PageResult]  # una per sezione (source=native), numero = ordine della sezione
    sections: list[ProcedureSection]
    tables: list[ProcedureTable]
    figures: list[ProcedureFigure]
    legacy_format: Literal["doc"] | None = None
    legacy_incomplete: bool = False
    extractor: StepVersion


def _check_row_counters(owner: Any, statuses: list[RowStatus]) -> None:
    counts = {
        "rows_ok": statuses.count(RowStatus.ok),
        "rows_review": statuses.count(RowStatus.needs_review),
        "rows_cancelled": statuses.count(RowStatus.annullata),
    }
    for name, value in counts.items():
        if getattr(owner, name) != value:
            raise ValueError(f"{name} does not match the rows")
    if owner.rows_total != sum(counts.values()):
        raise ValueError("rows_total must equal rows_ok + rows_review + rows_cancelled")


class SpRow(Contract):
    """Riga di una tabella SP: scheda, trattamento e colonne dei motori."""

    scheda: str | None
    trattamento: str | None
    genx: str | None
    leap: str | None
    page_number: int = Field(ge=1)
    row_index: int = Field(ge=0)
    status: RowStatus
    cell_refs: list[CellRef]


class SpExtraction(Contract):
    """Estrazione di una tabella SP: righe e relativi conteggi."""

    doc_type: Literal[DocType.SP] = DocType.SP
    table_id: str = Field(min_length=1)
    edition: str
    edition_content: str | None
    pages: list[PageResult]
    rows: list[SpRow]
    rows_ok: int = Field(ge=0)
    rows_review: int = Field(ge=0)
    rows_cancelled: int = Field(ge=0)
    rows_total: int = Field(ge=0)
    extractor: StepVersion
    model: str | None
    prompt_version: str | None

    @model_validator(mode="after")
    def _counters(self) -> Self:
        _check_row_counters(self, [r.status for r in self.rows])
        return self


class TmPlate(Contract):
    """Targa di un documento TM con le sue funzioni."""

    plate: str | None
    functions: list[str]
    page_number: int = Field(ge=1)
    row_index: int = Field(ge=0)
    status: RowStatus
    cell_refs: list[CellRef] = Field(default_factory=list)


class TmExtraction(Contract):
    """Estrazione di un documento TM: targhe e relativi conteggi."""

    doc_type: Literal[DocType.TM] = DocType.TM
    date: str | None
    pages: list[PageResult]
    plates: list[TmPlate]
    rows_ok: int = Field(ge=0)
    rows_review: int = Field(ge=0)
    rows_cancelled: int = Field(ge=0)
    rows_total: int = Field(ge=0)
    extractor: StepVersion
    model: str | None
    prompt_version: str | None

    @model_validator(mode="after")
    def _counters(self) -> Self:
        _check_row_counters(self, [p.status for p in self.plates])
        return self


class RdrTemplate(StrEnum):
    """Modello (vecchio o nuovo) del documento RDR."""

    old = "old"
    new = "new"
    unknown = "unknown"


class RdrDetectedType(StrEnum):
    """Tipo riconosciuto per un documento: RDR o altro."""

    RDR = "RDR"
    OTHER = "OTHER"


class RdrSection(StrEnum):
    """Sezione di un RDR: decisione o descrizione."""

    decision = "decision"
    description = "description"


class DecisionTextSource(StrEnum):
    """Da dove viene il testo della decisione."""

    anchors = "anchors"
    none = "none"
    human = "human"  # I11: testo della decisione corretto da una persona


class RdrSectionPage(Contract):
    """Pagina di un RDR con la sezione a cui appartiene."""

    page_number: int = Field(ge=1)
    section: RdrSection
    counter_index: int | None
    counter_total: int | None


class RdrFigure(Contract):
    """Figura di una pagina RDR con la sua posizione."""

    page_number: int = Field(ge=1)
    index: int = Field(ge=0)
    bbox: tuple[float, float, float, float]  # normalizzato 0-1, 4 decimali
    parts: int = Field(ge=0)
    rendered: bool


class RdrExtraction(Contract):
    """Estrazione di un RDR: sezioni, testo della decisione, numeri e figure."""

    doc_type: Literal[DocType.RDR] = DocType.RDR
    template: RdrTemplate
    detected_type: RdrDetectedType
    sections: list[RdrSectionPage]
    decision_pages: list[int]
    decision_text: str | None
    decision_text_source: DecisionTextSource
    rdr_no: str | None
    rdr_base: str | None
    decision_code: str | None
    issue_no: str | None
    submission_no: str | None
    parts_to_be_marked: Literal["YES", "NO"] | None
    figures: list[RdrFigure]
    pages: list[PageResult]
    extractor: StepVersion
    model: str | None
    prompt_version: str | None

    @model_validator(mode="after")
    def _decision_source_consistent(self) -> Self:
        has_text = self.decision_text is not None
        expects_text = self.decision_text_source in (DecisionTextSource.anchors,
                                                     DecisionTextSource.human)
        if has_text != expects_text:
            raise ValueError(
                "decision_text exists exactly when decision_text_source is 'anchors' or 'human'")
        return self


def _extraction_tag(value: Any) -> str:
    is_dict = isinstance(value, dict)
    doc_type = value.get("doc_type") if is_dict else getattr(value, "doc_type", None)
    return "manual" if doc_type in {DocType.SPM, DocType.RM} else str(doc_type)


# RN e RI restano fuori finché non li prende I15 (D-54).
Extraction = Annotated[
    Annotated[ManualExtraction, Tag("manual")]
    | Annotated[DrDoc, Tag("DR")]
    | Annotated[ProcedureDoc, Tag("DR_PROC")]
    | Annotated[SpExtraction, Tag("SP")]
    | Annotated[TmExtraction, Tag("TM")]
    | Annotated[RdrExtraction, Tag("RDR")],
    Discriminator(_extraction_tag),
]


class Location(Contract):
    """Posizione di un dato: pagina, riquadro, cella e percorso del campo."""

    page_number: int = Field(ge=1)
    bbox: BBox | None
    cell: CellRef | None
    field_path: str | None


class Evidence(Contract):
    """Prova di un valore estratto: valori, stato, fonte e posizione."""

    subject: EvidenceSubject
    value_original: str
    value_normalized: str
    status: EvidenceStatus
    evidence_source: EvidenceSource
    independence: Independence
    location: Location


class CheckResult(Contract):
    """Risultato di un controllo: nome, gravità, motivo e pagine coinvolte."""

    name: str
    level: CheckLevel
    reason: ReasonCode | None
    pages: list[int] = Field(default_factory=list)


class ExtractionRecord(Contract):
    """Record salvato di un'estrazione: documento, pipeline, prove, controlli e stato."""

    schema_version: Literal["0"] = "0"
    record_key: str
    document: DocumentRef
    pipeline: PipelineVersion
    extraction: Extraction
    evidence: list[Evidence]
    checks: list[CheckResult]
    status: RecordStatus
    complete: bool
    reasons: list[ReasonCode]


# --- Esito e report (§2.6, §2.7) ----------------------------------------------------------------


class FileOutcome(Contract):
    """Esito di un file nel giro: stato, motivi, pagine e misure."""

    key: str
    sha256: str | None = None
    document_key: str | None = None
    version: VersionRef | None = None
    status: FileStatus
    reasons: list[ReasonView] = Field(default_factory=list)
    pages_needs_review: list[int] = Field(default_factory=list)
    pages_failed: list[int] = Field(default_factory=list)
    record_key: str | None = None
    reused: bool = False
    duplicate_of: str | None = None
    error_type: str | None = None  # solo il nome del tipo d'eccezione, mai il messaggio (D-10)
    # Misure opzionali (M1 di I12): solo nome del modello e numeri, mai contenuti dei documenti.
    model: str | None = None
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    elapsed_ms: int | None = Field(default=None, ge=0)


class RunReport(Contract):
    """Report del giro: tempi, conteggi per stato e esito di ogni file."""

    schema_version: Literal["0"] = "0"
    run_id: str
    program: Program
    started_at: datetime
    finished_at: datetime
    pipeline: PipelineVersion | None  # null quando il giro contiene pipeline per-file diverse
    inputs_total: int = Field(ge=0)
    counts: dict[FileStatus, int]
    files: list[FileOutcome]
    run_status: RunStatus


# --- Errori -------------------------------------------------------------------------------------


class UnreadableDocument(Exception):
    """Documento corrotto, cifrato o vuoto: permanente."""


class ReaderTemporaryError(Exception):
    """Lettore non disponibile: si ritenta."""


class PageReadError(Exception):
    """Una pagina non si legge."""


class StoreConflictError(Exception):
    """Byte diversi già registrati con la stessa chiave."""


class StoreRecordInvalidError(Exception):
    """Record esistente illeggibile o non valido."""


class ReportInvariantError(Exception):
    """Il report non ha una riga per ogni file in ingresso."""


# --- Lettore (§2.3) -----------------------------------------------------------------------------


class ReaderSession(Protocol):
    """Sessione di lettura di un documento aperto."""

    page_count: int

    def analyze_pages(self) -> list[PageProfile]:
        """Restituisce il profilo di ogni pagina."""
        ...

    def read_native(self, page_number: int) -> PageText:
        """Legge il testo nativo della pagina indicata e lo restituisce."""
        ...

    def __enter__(self) -> Self: ...

    def __exit__(self, *exc: object) -> None: ...


class DocumentReader(Protocol):
    """Lettore di documenti con nome e versione."""

    name: str
    version: str

    def open(self, data: bytes) -> ReaderSession:
        """Apre il documento dai byte ricevuti e restituisce la sessione di lettura."""
        ...
