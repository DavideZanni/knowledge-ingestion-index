"""La parte del rapporto del giro che si legge per prima: come è andato, in parole semplici.

Solo conteggi, tipi e codici di motivo: nessun testo dei documenti."""

import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from ingestion.document_markdown import ONLY_NOTES
from ingestion.models import ReasonCode, reason_view

if TYPE_CHECKING:
    from ingestion.batch import DocumentOutcome, RunReport

PROGRAM_NAMES = {"civil": "civili", "ej200": "EJ200"}
MAX_ROWS = 50  # documenti elencati per ogni problema: gli altri si contano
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
    "drop_blocked": "troppe voci in meno rispetto a prima: l'indice di prima resta in uso "
                          "finché una persona non dà il consenso",
    "held": "una persona ha rimesso una versione di prima: resta quella finché non si toglie il "
            "fermo",
    "empty_blocked": "non c'è nessun documento da metterci",
    "pointer_conflict": "un altro giro l'ha aggiornato nello stesso momento",
    "failed": "il programma si è fermato mentre lo preparava",
    "skipped_listing_incomplete": "l'elenco dei file si è interrotto",
    "skipped_too_many_failures": "troppi documenti non riusciti",
    "skipped_notes_unreadable": "S3 non ha fatto leggere alcune note dei documenti",
    "skipped_interrupted": "il giro è stato fermato",
    "skipped_night_stop": "il giro è stato fermato",
    "skipped_lock_lost": "è partito un altro giro",
}
# Codice: (che cosa è successo, che cosa fare).
REASONS = {
    "file_processing_failed": ("Il programma si è fermato su questo documento",
                               "Si riprova al prossimo giro. Se resta, apri il file: può essere "
                               "rovinato."),
    "output_failed": ("Il risultato non è stato scritto su S3", "Si riprova al prossimo giro."),
    "folder_type_mismatch": ("Il contenuto non è del tipo della cartella",
                             "Controlla se il file è nella cartella giusta."),
    "numbering_gaps": ("La numerazione dei punti ha dei salti: può mancare del testo",
                       "Confronta il documento con l'originale."),
    "figure_text_not_read": ("In una figura c'è testo che non è stato letto",
                             "Guarda la figura nell'originale."),
    "legacy_doc_incomplete": ("Del vecchio file .doc si è letta solo una parte",
                              "Salvalo come DOCX o PDF e ricaricalo."),
    "unknown_document_type": ("Non si capisce che tipo di documento è",
                              "Controlla il nome e la cartella del file."),
    "unnamed_document": ("Il nome del file non è valido", "Rinomina il file."),
    "name_conflict": ("Due file hanno lo stesso nome e la stessa revisione",
                      "Lascia nella cartella solo quello giusto."),
    "structured_extraction_unavailable_offline": (
        "Per questo tipo serve il modello, che in questo giro era spento", "Niente."),
}
FAILED_BEFORE = ("Già provato più volte senza riuscirci",
                 "Non si riprova finché il file non cambia: ricaricane una copia buona.")
UNCLEAR = ("Il risultato va controllato",
           "Apri il documento: in cima dice quali pagine guardare.")
PAGES = "Apri il documento e confronta quelle pagine con l'originale."
_ON_PAGES = re.compile(r"(Pagin[ae] [^:]+): (.+)", re.DOTALL)
_SAME_PROBLEM = ("markdown_error:", "json_output_failed", "markdown_output_failed")


def in_words(reason: str) -> str:
    """Che cosa è successo, in parole; un codice che non si conosce resta com'è."""
    return problem(reason)[0]


def problem(reason: str) -> tuple[str, str]:
    """Che cosa è successo e che cosa fare."""
    if reason in REASONS:
        return REASONS[reason]
    if reason in ReasonCode.__members__.values():
        view = reason_view(ReasonCode(reason))
        return view.message.rstrip("."), view.action or PAGES
    pages = _ON_PAGES.fullmatch(reason)
    if pages is not None:
        return f"Pagine {pages[2].rstrip('.')}", PAGES
    return reason.rstrip("."), UNCLEAR[1]


def when(moment: str) -> str:
    """«28-12-2030 alle 06:05 (UTC)», da una data o dal numero di un giro."""
    for read in (datetime.fromisoformat, lambda text: datetime.strptime(text, "%Y%m%dT%H%M%SZ")):
        try:
            return read(moment).astimezone(UTC).strftime("%d-%m-%Y alle %H:%M (UTC)")
        except ValueError:
            continue
    return moment


def cell(value: object) -> str:
    """Un valore dentro una tabella Markdown."""
    return str(value).replace("|", "\\|").replace("\n", " ")


def short_names(sources: Iterable[str]) -> dict[str, str]:
    """I percorsi senza la parte iniziale uguale per tutti."""
    names = sorted(set(sources))
    folders = [PurePosixPath(name).parent.parts for name in names]
    same = 0
    for parts in zip(*folders, strict=False):
        if len(set(parts)) > 1:
            break
        same += 1
    return {name: "/".join(PurePosixPath(name).parts[same:]) for name in names}


def kind_order(kinds: Iterable[str | None]) -> list[str]:
    """I tipi presenti, in ordine alfabetico."""
    return sorted({kind for kind in kinds if kind})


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


def render_report(report: "RunReport") -> str:
    """La pagina del giro: l'esito, i numeri, che cosa guardare. Il resto è in `report.json`."""
    names = short_names([*(o.source for o in report.outcomes), *report.removed])
    look = to_look_at(report)
    program = PROGRAM_NAMES[report.program.value]
    lines = [f"# Ingestion {program}: giro del {when(report.started_at)}", "",
             f"**{headline(report)}**", "", "| | |", "|---|---|",
             f"| **Durata** | {_duration(report)} |",
             f"| **Documenti** | {_work_done(report)} |",
             f"| **Indice per la validazione** | {_index_line(report.knowledge)} |",
             f"| **Costo del modello** | {report.cost_usd:.2f} $, {report.model_calls} chiamate |",
             "", "L'elenco completo è in `documenti.md`, l'indice in `indice.md`, qui accanto."]
    kinds = kind_order(o.doc_type for o in report.outcomes)
    if kinds:
        sources = {o.source for o in look}
        lines += ["", "## I documenti per tipo", "",
                  "| Tipo | Documenti | Nuovi | Rifatti | Già pronti | Da guardare | Costo $ |",
                  "|---|--:|--:|--:|--:|--:|--:|"]
        rows = [_row(kind, [o for o in report.outcomes if o.doc_type == kind], sources)
                for kind in kinds]
        if len(kinds) > 1:
            rows.append(_row("**Totale**", [o for o in report.outcomes if o.doc_type], sources))
        lines += rows
    lines += _problems(look, names)
    lines += _names("Non ci sono più nella cartella", report.removed, names)
    lines += _names("Word non usati, perché c'è il PDF con lo stesso nome",
                    [o.source for o in report.outcomes if o.skipped == SAME_NAME_PDF], names)
    return "\n".join([*lines, "", f"Numero del giro: `{report.run_id}`"]) + "\n"


def _work_done(report: "RunReport") -> str:
    worked = [o for o in report.outcomes
              if o.doc_type and o.skipped is None and o.duplicate_of is None]
    new = sum(o.new for o in worked)
    total = sum(o.doc_type is not None for o in report.outcomes)
    return (f"{total} (nuovi {new}, rifatti {len(worked) - new}, "
            f"già pronti o non usati {total - len(worked)})")


def _index_line(knowledge: "Mapping[str, object] | None") -> str:
    status = str((knowledge or {}).get("status") or "")
    if not knowledge:
        return "non preparato in questo giro"
    if status in {"published", "unchanged"}:
        done = "aggiornato" if status == "published" else "già giusto, non è cambiato"
        return f"✅ {done}: {knowledge.get('documents', 0)} documenti"
    code = knowledge.get("code") or knowledge.get("error_type")
    return (f"⚠️ non aggiornato: {INDEX.get(status, status)}"
            + (f" (`{cell(code)}`)" if code else ""))


def _problems(look: "Sequence[DocumentOutcome]", names: Mapping[str, str]) -> list[str]:
    """I documenti da guardare, messi insieme per problema: prima i problemi più frequenti."""
    lines = ["", f"## Da guardare ({len(look)})", ""]
    if not look:
        return [*lines, "Niente."]
    groups: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for outcome in look:
        first, details = _problem_of(outcome)
        groups.setdefault(first, []).append((names[outcome.source], details))
    for (what, todo), documents in sorted(groups.items(), key=lambda g: (-len(g[1]), g[0])):
        lines += [f"### {what} ({len(documents)})", "", f"**Che cosa fare:** {todo}", "",
                  "| Documento | Altro da sapere |", "|---|---|"]
        lines += [f"| {cell(name)} | {cell(details)} |" for name, details in documents[:MAX_ROWS]]
        if len(documents) > MAX_ROWS:
            lines.append(f"| … e altri {len(documents) - MAX_ROWS} | vedi `documenti.md` |")
        lines.append("")
    return lines[:-1]


def _problem_of(outcome: "DocumentOutcome") -> tuple[tuple[str, str], str]:
    """Il problema principale di un documento e, in breve, il resto."""
    reasons = [r for r in outcome.reasons if not r.endswith(ONLY_NOTES)]
    clear = [r for r in reasons if not r.startswith(_SAME_PROBLEM)] or reasons
    first = (FAILED_BEFORE if outcome.skipped == "failed_before"
             else problem(clear[0]) if clear else UNCLEAR)
    details = []
    if outcome.kept or (outcome.skipped == "failed_before" and outcome.json == "complete"):
        details.append("resta in uso il risultato di prima")
    for reason in clear:
        pages = _ON_PAGES.fullmatch(reason)
        what = problem(reason)[0]
        if pages is not None:
            details.append(pages[1].lower() if what == first[0] else reason.rstrip("."))
        elif what != first[0]:
            details.append(what)
    if outcome.error_type and (first == UNCLEAR or "file_processing_failed" in clear):
        details.append(f"errore `{outcome.error_type}`")
    return first, "; ".join(dict.fromkeys(details))


def _names(title: str, sources: Sequence[str], names: Mapping[str, str]) -> list[str]:
    if not sources:
        return []
    return ["", f"## {title} ({len(sources)})", "", *(f"- {names[source]}" for source in sources)]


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
