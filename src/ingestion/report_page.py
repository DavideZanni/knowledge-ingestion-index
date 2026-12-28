"""Report della pubblicazione e pagina leggibile (spec I12 §2.2-2.4, §2.6).

Il report si costruisce per lista di campi ammessi (R5): chiavi, impronte, stati, codici, frasi dal
catalogo, numeri di pagina, conteggi, nome del tipo d'eccezione, nome del modello. Nessun campo
libero di I10 (`detail`, `notes`), nessun testo estratto, nessun messaggio d'eccezione (RQ-09).
Il modulo non fa rete e non scrive log.
"""

import re
from datetime import datetime
from typing import Literal

from ingestion.models import (
    Contract,
    DocType,
    FileOutcome,
    FileStatus,
    PipelineVersion,
    Program,
    ReportInvariantError,
    RunReport,
    reason_view,
)
from ingestion.publish.snapshot import ObjectStore, PublishResult

Publication = Literal["published", "unchanged", "blocked", "not_reached"]

PUBLICATION_WORDS: dict[str, str] = {
    "published": "PUBBLICATA", "unchanged": "INVARIATA",
    "blocked": "BLOCCATA", "not_reached": "NON PUBBLICATA"}
PROGRAM_LABELS: dict[Program, str] = {Program.civil: "civile", Program.ej200: "EJ200"}
_WEEKDAYS = ("lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica")
_SAFE_CODE = re.compile(r"^[a-z0-9_]{1,64}$")
_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]")
_STATUS_ORDER = {status: i for i, status in enumerate(FileStatus)}


# --- Catalogo dei motivi di I10 (RQ-08) ---------------------------------------------------------


class ReasonText(Contract):
    """Testo di un motivo: messaggio e azione suggerita."""

    message: str
    action: str | None = None


def _t(message: str, action: str | None = None) -> ReasonText:
    return ReasonText(message=message, action=action)


_CHECK_FIRST = "Controlla il file e ripeti la pubblicazione."

# Chiavi = valori di REASON_* in publish/ (il test di completezza T6 li ricava dal codice).
WITHHELD_REASONS: dict[str, ReasonText] = {
    "blocked": _t("La versione è bloccata dai controlli e non entra nella fotografia.",
                  "Correggi il documento o rivedilo, poi ricaricalo."),
    "superseded_version": _t("Esiste una versione più recente dello stesso documento."),
    "ambiguous_version": _t("Non si capisce quale sia la versione corrente del documento.",
                            "Controlla i nomi dei file e lascia una sola versione corrente."),
    "ambiguous_extraction": _t("Lo stesso file ha più estrazioni diverse.",
                               "Rivedi le estrazioni del documento."),
    "ambiguous_edition": _t("La tabella ha più edizioni e non si sa quale scegliere.",
                            "Controlla le edizioni della tabella."),
    "source_deleted": _t("Il file non è più presente alla sorgente: il documento esce dalla "
                           "fotografia."),
    "listing_incomplete": _t("L'elenco delle estrazioni è incompleto: nessuna uscita in questo "
                             "giro.",
                             "Ripeti il giro quando l'elenco è completo."),
    "incomplete_record": _t("L'estrazione è incompleta e non viene pubblicata.",
                            "Completa o rivedi il documento."),
    "invalid_export": _t("L'esportazione non è valida.", "Genera di nuovo l'esportazione."),
    "superseded_export": _t("Esiste un'esportazione più recente dello stesso documento."),
    "missing_document_code": _t("Manca il codice del documento.",
                                "Controlla il nome del file e il contenuto."),
    "superseded_issue": _t("Esiste una issue più recente dello stesso documento."),
    "ambiguous_issue": _t("Non si capisce quale sia la issue corrente.",
                          "Controlla le issue caricate."),
    "duplicate_document": _t("Il documento è un duplicato di un altro già presente."),
    "folder_type_mismatch": _t("Il tipo riconosciuto non coincide con la cartella di arrivo.",
                               "Sposta il file nella cartella del suo tipo."),
    "rdr_template_out_of_scope": _t("Il modello di RDR non è tra quelli gestiti.",
                                    "Segnala il documento per una revisione a mano."),
    "needs_review": _t("Il documento è da rivedere e non viene pubblicato.",
                       "Rivedi il documento."),
    "no_publishable_content": _t("Il documento non ha contenuto da pubblicare."),
    "unsupported_document_type": _t("Il tipo di documento non è ancora pubblicato nella "
                                  "fotografia."),
    "held_after_rollback": _t("La pubblicazione è ferma dopo un rollback finché la persona non "
                              "rilascia il fermo.",
                              "Rilascia il fermo dopo aver verificato la fotografia."),
    "rollback_target_invalid": _t("La fotografia a cui tornare non è valida: il rollback non "
                                  "è stato eseguito.",
                                  "Scegli un'altra fotografia precedente e ripeti il rollback."),
    "correction_not_inherited": _t("La correzione della persona non vale per la nuova versione "
                                   "del documento."),
    "correction_not_applicable": _t("La correzione della persona non si può applicare al "
                                    "documento.",
                                    "Rivedi la correzione e ripeti la pubblicazione."),
}

CHECK_REASONS: dict[str, ReasonText] = {
    "listing_incomplete": _t("L'elenco delle estrazioni è incompleto: la pubblicazione è "
                             "bloccata e la fotografia corrente non cambia.",
                             "Ripeti il giro quando l'elenco è completo."),
    "invalid_object": _t("Un oggetto della fotografia non è valido: la pubblicazione è bloccata.",
                         _CHECK_FIRST),
    "missing_document": _t("Alcuni documenti dell'indice mancano dalla fotografia: "
                           "la pubblicazione è bloccata.", _CHECK_FIRST),
    "drop_over_threshold": _t("Il calo di documenti supera la soglia ammessa: "
                              "la pubblicazione è bloccata.",
                              "Verifica che i file non siano stati tolti per errore."),
    "multiple_editions": _t("Una tabella ha più di una edizione: la pubblicazione è bloccata.",
                            "Lascia una sola edizione per tabella."),
    "marker_write_failed": _t("La pubblicazione è avvenuta, ma il segno nello storico non è "
                              "stato scritto.",
                              "Segnala il problema: la pubblicazione resta valida."),
    "held_after_rollback": _t("La pubblicazione è ferma dopo un rollback finché la persona non "
                              "rilascia il fermo.",
                              "Rilascia il fermo dopo aver verificato la fotografia."),
    "correction_invalid": _t("Una correzione della persona non è valida: il documento non "
                             "viene pubblicato con quella correzione.",
                             "Rivedi la correzione e ripeti la pubblicazione."),
    "corrections_unreadable": _t("Le correzioni della persona non si riescono a leggere.",
                                 "Controlla il file delle correzioni e ripeti la pubblicazione."),
}


def _resolve(catalog: dict[str, ReasonText], code: str) -> ReasonText:
    if code in catalog:
        return catalog[code]
    shown = code if _SAFE_CODE.match(code) else "non valido"
    return ReasonText(message=f"Motivo non catalogato (codice {shown})")


def resolve_withheld_reason(code: str) -> ReasonText:
    """Restituisce il testo del motivo di un documento trattenuto, dato il suo codice."""
    return _resolve(WITHHELD_REASONS, code)


def resolve_check_reason(code: str) -> ReasonText:
    """Restituisce il testo del motivo di un controllo, dato il suo codice."""
    return _resolve(CHECK_REASONS, code)


# --- Contratti ----------------------------------------------------------------------------------


class ReasonLine(Contract):
    """Riga di motivo: codice e messaggio."""

    code: str
    message: str
    action: str | None = None


class FileRow(Contract):
    """Riga del rapporto per un file: chiave, impronta, stato e motivi."""

    key: str
    sha256: str | None
    status: FileStatus
    document_key: str | None
    version_label: str | None
    reasons: list[ReasonLine]
    pages_needs_review: list[int]
    pages_failed: list[int]
    model: str | None
    input_tokens: int | None
    output_tokens: int | None
    elapsed_ms: int | None
    reused: bool
    duplicate_of: str | None
    error_type: str | None


class WithheldRow(Contract):
    """Riga del rapporto per un documento trattenuto."""

    document_key: str | None
    code: str
    message: str
    action: str | None = None


class CheckRow(Contract):
    """Riga del rapporto per un controllo: nome e livello."""

    name: str
    level: str
    code: str | None
    message: str | None


class CorrectionRow(Contract):
    """Riga del rapporto per una correzione e il suo stato di applicazione."""

    kind: Literal["applied", "not_inherited", "not_applicable", "invalid"]
    document_key: str
    doc_type: DocType
    sha256: str
    previous_sha256: str | None
    reviewed_by: str | None
    reviewed_at: str | None


class DeltaView(Contract):
    """Differenze rispetto alla pubblicazione precedente."""

    first_time: bool
    added: list[str]
    removed: list[str]
    changed: list[str]


class PublicationReport(Contract):
    """Rapporto di pubblicazione: file, trattenuti, controlli, correzioni e differenze."""

    schema_version: Literal["0"] = "0"
    run_id: str
    program: Program
    started_at: datetime
    finished_at: datetime
    pipeline: PipelineVersion | None  # null quando il giro contiene pipeline per-file diverse
    publication: Publication
    snapshot_id: str | None
    previous_snapshot_id: str | None
    counts: dict[FileStatus, int]
    files: list[FileRow]
    withheld: list[WithheldRow]
    checks: list[CheckRow]
    corrections: list[CorrectionRow] = []
    delta: DeltaView | None


class ReportWriteError(Exception):
    """Scrittura del report fallita. Il messaggio ha solo il nome del tipo e la chiave."""

    def __init__(self, key: str, error_type: str):
        super().__init__(f"report write failed ({error_type}) at {key}")
        self.key = key
        self.error_type = error_type


# --- Costruzione --------------------------------------------------------------------------------


def _row(outcome: FileOutcome) -> FileRow:
    reasons = []
    for view in outcome.reasons:
        shown = reason_view(view.code)  # frase e azione dal catalogo, mai dal file
        reasons.append(ReasonLine(code=str(shown.code), message=shown.message, action=shown.action))
    return FileRow(
        key=outcome.key, sha256=outcome.sha256, status=outcome.status,
        document_key=outcome.document_key,
        version_label=outcome.version.label if outcome.version else None,
        reasons=reasons, pages_needs_review=list(outcome.pages_needs_review),
        pages_failed=list(outcome.pages_failed), model=outcome.model,
        input_tokens=outcome.input_tokens, output_tokens=outcome.output_tokens,
        elapsed_ms=outcome.elapsed_ms, reused=outcome.reused, duplicate_of=outcome.duplicate_of,
        error_type=outcome.error_type)


def _check_invariants(run: RunReport, publish: PublishResult | None) -> None:
    if publish is not None and publish.run_id != run.run_id:
        raise ReportInvariantError("publication result belongs to another run")
    if len(run.files) != run.inputs_total:
        raise ReportInvariantError(f"{len(run.files)} rows for {run.inputs_total} inputs")
    recount = {status: 0 for status in FileStatus}
    for f in run.files:
        recount[f.status] += 1
    if {s: run.counts.get(s, 0) for s in FileStatus} != recount:
        raise ReportInvariantError("counts do not match the rows")


def build_publication_report(run: RunReport, publish: PublishResult | None,
                             previous: PublicationReport | None = None) -> PublicationReport:
    """Costruisce il rapporto di pubblicazione dal giro, dall'esito e dal rapporto precedente."""
    _check_invariants(run, publish)
    rows = sorted((_row(f) for f in run.files), key=lambda r: (_STATUS_ORDER[r.status], r.key))
    counts = {status: sum(1 for r in rows if r.status is status) for status in FileStatus}
    if publish is None:
        return PublicationReport(
            run_id=run.run_id, program=run.program, started_at=run.started_at,
            finished_at=run.finished_at, pipeline=run.pipeline, publication="not_reached",
            snapshot_id=None, previous_snapshot_id=None, counts=counts, files=rows,
            withheld=[], checks=[], corrections=[], delta=None)
    withheld = []
    for item in publish.withheld:
        text = resolve_withheld_reason(item.reason)
        code = item.reason if _SAFE_CODE.match(item.reason) else "unknown"
        withheld.append(WithheldRow(document_key=item.document_key, code=code,
                                    message=text.message, action=text.action))
    checks = []
    for check in publish.checks:
        check_text = resolve_check_reason(check.reason) if check.reason else None
        check_code = check.reason if check.reason and _SAFE_CODE.match(check.reason) else (
            "unknown" if check.reason else None)
        checks.append(CheckRow(name=check.name, level=check.level, code=check_code,
                               message=check_text.message if check_text else None))
    corrections = [CorrectionRow(
        kind=item.kind, document_key=item.document_key, doc_type=item.doc_type,
        sha256=item.sha256, previous_sha256=item.previous_sha256,
        reviewed_by=item.reviewed_by, reviewed_at=item.reviewed_at)
        for item in publish.corrections]
    corrections.sort(key=lambda item: (item.document_key, item.kind))
    withheld.sort(key=lambda w: (w.document_key or "", w.code))
    diff = publish.diff
    delta = DeltaView(first_time=previous is None, added=sorted(diff.added),
                      removed=sorted(diff.removed), changed=sorted(diff.changed))
    return PublicationReport(
        run_id=run.run_id, program=run.program, started_at=run.started_at,
        finished_at=run.finished_at, pipeline=run.pipeline, publication=publish.status,
        snapshot_id=publish.snapshot_id, previous_snapshot_id=publish.previous_snapshot_id,
        counts=counts, files=rows, withheld=withheld, checks=checks,
        corrections=corrections, delta=delta)


# --- Pagina leggibile ---------------------------------------------------------------------------


def report_title(report: PublicationReport) -> str:
    """Intestazione condivisa da pagina e notifica: nessun dato per file."""
    day = report.started_at
    return (f"Ingestion {PROGRAM_LABELS[report.program]} · {_WEEKDAYS[day.weekday()]} "
            f"{day:%d/%m/%Y} · fotografia {report.snapshot_id or '—'} · "
            f"{PUBLICATION_WORDS[report.publication]}")


def counts_line(report: PublicationReport) -> str:
    """Restituisce la riga di riepilogo con i conteggi dei file per stato."""
    c = report.counts
    return (f"Arrivati {sum(c.values())} · Pubblicati {c[FileStatus.ok]} · "
            f"Da rivedere {c[FileStatus.needs_review] + c[FileStatus.blocked]} · "
            f"Scartati {c[FileStatus.rejected]} · "
            f"Falliti {c[FileStatus.failed_technical] + c[FileStatus.failed_bug]}")


def row_reasons(row: FileRow) -> str:
    """Restituisce in un solo testo i messaggi e le azioni dei motivi di un file."""
    messages = " ".join(r.message for r in row.reasons)
    actions = " ".join(dict.fromkeys(r.action for r in row.reasons if r.action))
    return " ".join(part for part in (messages, f"Azione: {actions}" if actions else "") if part)


def _pages(label: str, pages: list[int]) -> str:
    return f"{label} {', '.join(str(p) for p in pages)}" if pages else ""


def _file_line(row: FileRow) -> str:
    parts = [f"- {row.key}"]
    if row.version_label:
        parts.append(f"versione {row.version_label}")
    if row.duplicate_of:
        parts.append(f"duplicato di {row.duplicate_of}")
    if row.reasons:
        parts.append(row_reasons(row))
    elif row.error_type:
        parts.append(f"errore di tipo {row.error_type}")
    for text in (_pages("pag.", row.pages_needs_review),
                 _pages("pagine non lette:", row.pages_failed)):
        if text:
            parts.append(text)
    return _markdown_text(" · ".join(parts))


def _section(title: str, lines: list[str]) -> list[str]:
    return [f"## {title}", "", *(lines or ["—"]), ""]


def _delta_line(delta: DeltaView | None) -> str:
    if delta is None:
        return "Δ rispetto alla volta scorsa: —"
    base = (f"+{len(delta.added)} aggiunti, {len(delta.changed)} cambiati, "
            f"{len(delta.removed)} tolti")
    return f"Δ prima volta: {base}" if delta.first_time else f"Δ rispetto alla volta scorsa: {base}"


def render_page(report: PublicationReport) -> str:
    """Trasforma il rapporto di pubblicazione in testo della pagina."""
    def lines(*statuses: FileStatus) -> list[str]:
        return [_file_line(r) for r in report.files if r.status in statuses]

    review = lines(FileStatus.needs_review)
    blocked = lines(FileStatus.blocked)
    if blocked:
        review = [*review, "", "### Bloccati dai controlli (da rivedere)", "", *blocked]
    out = [f"# {_markdown_text(report_title(report))}", "",
           f"Giro {_markdown_text(report.run_id)}", "", counts_line(report), ""]
    out += _section("Pubblicati", lines(FileStatus.ok))
    out += _section("Da rivedere", review)
    out += _section("Scartati", lines(FileStatus.rejected))
    out += _section("Falliti", lines(FileStatus.failed_technical, FileStatus.failed_bug))
    if report.withheld:
        out += _section("Trattenuti dalla pubblicazione", [
            _markdown_text(" · ".join(p for p in (f"- {w.document_key or '—'}", w.message,
                                                   f"Azione: {w.action}" if w.action else "") if p))
            for w in report.withheld])
    if report.checks:
        out += _section("Controlli", [
            _markdown_text(" · ".join(p for p in (f"- {c.name}", c.level, c.message) if p))
            for c in report.checks])
    if report.corrections:
        out += _section("Correzioni", [
            _markdown_text(" · ".join(p for p in (
                f"- {c.document_key}", c.kind,
                f"revisore: {c.reviewed_by}" if c.reviewed_by else None,
                f"data: {c.reviewed_at}" if c.reviewed_at else None) if p))
            for c in report.corrections])
    out += [_delta_line(report.delta), ""]
    return "\n".join(out)


def _markdown_text(value: str) -> str:
    flattened = " ".join(value.split())
    return re.sub(r"([\\`*_{}\[\]()!<>:#~])", r"\\\1", flattened)


# --- Scrittura ----------------------------------------------------------------------------------


def _put(store: ObjectStore, key: str, data: bytes) -> None:
    try:
        if store.put_if_absent(key, data) is not None:
            return
        existing = store.get(key)
        if existing is not None and existing.data == data:
            return
        if existing is not None and store.put_if_match(key, data, existing.etag) is not None:
            return
        error_type = "StoreConflict"
    except Exception as exc:  # noqa: BLE001 - si propaga solo il nome del tipo
        error_type = type(exc).__name__
    raise ReportWriteError(key, error_type)


def write_publication_report(store: ObjectStore, prefix: str,
                             report: PublicationReport) -> tuple[str, str]:
    """Scrive il rapporto (JSON e pagina) nell'archivio; restituisce le due chiavi."""
    name = _SAFE_NAME.sub("_", report.snapshot_id or report.run_id)
    base = f"{prefix.rstrip('/')}/reports/{report.program}/{name}"
    json_key, md_key = f"{base}.json", f"{base}.md"
    _put(store, json_key, (report.model_dump_json(indent=2) + "\n").encode("utf-8"))
    _put(store, md_key, render_page(report).encode("utf-8"))
    return json_key, md_key


__all__ = [
    "CHECK_REASONS", "WITHHELD_REASONS", "CheckRow", "CorrectionRow", "DeltaView", "FileRow",
    "PublicationReport", "ReasonLine", "ReasonText", "ReportWriteError", "WithheldRow",
    "build_publication_report", "counts_line", "render_page", "report_title",
    "resolve_check_reason", "resolve_withheld_reason", "write_publication_report",
]
