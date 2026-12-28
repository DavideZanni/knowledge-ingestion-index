"""La parte del rapporto del giro che si legge per prima: come è andato, in parole semplici.

Solo conteggi, tipi e codici di motivo: nessun testo dei documenti."""

from collections import Counter
from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import TYPE_CHECKING

from ingestion.models import ReasonCode, reason_view

if TYPE_CHECKING:
    from ingestion.batch import DocumentOutcome, RunReport

SAME_NAME_PDF = "same_name_pdf"  # il Word di un DR che c'è anche in PDF, con lo stesso nome
STOPPED = {
    "spend_cap": "è stato raggiunto il tetto di spesa: i documenti rimasti si fanno al prossimo "
                 "giro",
    "night_cap": "è stato raggiunto il tetto di spesa: i documenti rimasti si fanno al prossimo "
                 "giro",
    "interrupted": "il giro è stato fermato: i documenti già fatti restano, gli altri si fanno al "
                   "prossimo giro",
    "lock_lost": "è partito un altro giro sulle stesse cartelle: questo si è fermato",
}
INDEX = {
    "skipped_large_drop": "troppe voci in meno rispetto a prima: l'indice di prima resta in uso "
                          "finché una persona non dà il consenso",
    "held": "una persona ha rimesso una versione di prima: resta quella finché non si toglie il "
            "fermo",
    "skipped_listing_incomplete": "l'elenco dei file si è interrotto",
    "skipped_too_many_failures": "troppi documenti non riusciti",
    "skipped_notes_unreadable": "S3 non ha fatto leggere alcune note dei documenti",
    "skipped_interrupted": "il giro è stato fermato",
    "skipped_night_stop": "il giro è stato fermato",
    "skipped_lock_lost": "è partito un altro giro",
}
REASONS = {
    "file_processing_failed": "Il documento ha fatto cadere il programma o non è stato letto "
                              "da S3.",
    "output_failed": "Il risultato non è stato scritto su S3.",
    "folder_type_mismatch": "Il contenuto non è del tipo della cartella.",
    "numbering_gaps": "La numerazione dei punti ha dei salti: può mancare del testo.",
    "figure_text_not_read": "In una figura c'è testo che non è stato letto.",
    "legacy_doc_incomplete": "Del vecchio file .doc si è letta solo una parte.",
}


def in_words(reason: str) -> str:
    """Il codice del motivo e, se si conosce, la sua frase."""
    phrase = REASONS.get(reason)
    if phrase is None and reason in ReasonCode.__members__.values():
        phrase = reason_view(ReasonCode(reason)).message
    return f"{reason} ({phrase.rstrip('.')})" if phrase else reason


def to_look_at(report: "RunReport") -> "list[DocumentOutcome]":
    """I documenti di questo giro che una persona deve guardare."""
    return [o for o in report.outcomes
            if o.skipped == "failed_before" or (
                o.skipped is None and o.duplicate_of is None
                and (o.status != "ok" or "failed" in (o.json, o.markdown) or o.error_type
                     or o.kept))]


def headline(report: "RunReport") -> str:
    """Una riga: tutto a posto, oppure che cosa guardare."""
    problems = []
    if not report.listing_complete:
        problems.append("l'elenco dei file si è interrotto e nessun documento è stato lavorato")
    if report.stopped is not None:
        problems.append(STOPPED.get(report.stopped, report.stopped))
    status = (report.knowledge or {}).get("status")
    if status not in {None, "published", "unchanged"} and not (
            status == "skipped_listing_incomplete" or report.stopped):
        problems.append(f"l'indice non è stato aggiornato ({INDEX.get(str(status), status)})")
    look = to_look_at(report)
    if look:
        kept = sum(o.kept or o.skipped == "failed_before" and o.json == "complete" for o in look)
        some = "1 documento" if len(look) == 1 else f"{len(look)} documenti"
        problems.append(some + (f", di cui {kept} con ancora il risultato di prima" if kept
                                else ""))
    return "Tutto a posto." if not problems else "Da guardare: " + "; ".join(problems) + "."


def overview(report: "RunReport") -> list[str]:
    """Le prime righe del rapporto: esito, durata, tabella per tipo, documenti tolti."""
    look = {o.source for o in to_look_at(report)}
    lines = [f"**{headline(report)}**", "", f"Durata: {_duration(report)}."]
    kinds = sorted({o.doc_type for o in report.outcomes if o.doc_type})
    if kinds:
        lines += ["", "| Tipo | Documenti | Nuovi | Rifatti | Già pronti | Da guardare | "
                      "Costo USD |", "|---|---|---|---|---|---|---|"]
        rows = [_row(kind, [o for o in report.outcomes if o.doc_type == kind], look)
                for kind in kinds]
        if len(kinds) > 1:
            rows.append(_row("**Totale**", [o for o in report.outcomes if o.doc_type], look))
        lines += rows
    if report.removed:
        lines += ["", f"Non ci sono più nella cartella ({len(report.removed)}):", ""]
        lines += [f"- {name}" for name in report.removed]
    words = [o.source for o in report.outcomes if o.skipped == SAME_NAME_PDF]
    if words:
        lines += ["", f"Word non usati, perché c'è il PDF con lo stesso nome ({len(words)}):", ""]
        lines += [f"- {name}" for name in words]
    return [*lines, ""]


def _row(kind: str, outcomes: "Sequence[DocumentOutcome]", look: set[str]) -> str:
    worked = [o for o in outcomes if o.skipped is None and o.duplicate_of is None]
    counts = Counter(o.new for o in worked)
    cells = (kind, len(outcomes), counts[True], counts[False], len(outcomes) - len(worked),
             sum(o.source in look for o in outcomes), f"{_total(outcomes):.2f}")
    return "| " + " | ".join(str(cell) for cell in cells) + " |"


def _total(outcomes: "Iterable[DocumentOutcome]") -> float:
    return sum(o.cost_usd for o in outcomes)


def _duration(report: "RunReport") -> str:
    seconds = int((datetime.fromisoformat(report.finished_at)
                   - datetime.fromisoformat(report.started_at)).total_seconds())
    hours, minutes = divmod(max(0, seconds) // 60, 60)
    return (f"{hours} h {minutes} min" if hours
            else f"{minutes} min" if minutes else f"{max(0, seconds)} s")
