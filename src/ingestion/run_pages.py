"""Le pagine da aprire dopo un giro, sempre con lo stesso nome:

    LEGGIMI.md                        dove trovare ogni cosa
    reports/<programma>/ultimo.md     com'è andato l'ultimo giro (`run_summary.py`)
    reports/<programma>/documenti.md  tutti i documenti, con il loro stato
    reports/<programma>/indice.md     che cosa legge la validazione (`knowledge/report.py`)

Codici, nomi di file e conteggi: mai il testo dei documenti.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING

from ingestion.document_card import PARTIAL, READ, STATES, TO_CHECK, DocumentCard
from ingestion.run_summary import (
    PROGRAM_NAMES,
    SAME_NAME_PDF,
    cell,
    in_words,
    kind_order,
    short_names,
    when,
)

if TYPE_CHECKING:
    from ingestion.batch import DocumentOutcome, RunReport

START_HERE = "LEGGIMI.md"
START_PAGE = """# Dove trovare le cose

`<programma>` è `civil` (motori civili) oppure `ej200`.

| Che cosa cerchi | Che cosa aprire |
|---|---|
| com'è andato l'ultimo giro | `reports/<programma>/ultimo.md` |
| quali documenti ci sono e quali sono da controllare | `reports/<programma>/documenti.md` |
| che cosa legge la validazione | `reports/<programma>/indice.md` |
| un documento da leggere | `file_ingestion/<programma>/<tipo>/<documento>/<documento>.md` |
| i giri di prima | `reports/<programma>/runs/<data>/report.md` |
| com'è andata una piccola prova | `prove/<data>/report.md` |

## Che cosa c'è in ogni cartella

| Cartella | A che cosa serve | Per chi |
|---|---|---|
| `reports` | i rapporti | **per te** |
| `file_ingestion` | i documenti letti, uno per cartella | **per te** |
| `knowledge` | l'indice della validazione | per il programma: non toccare |
| `state` | la memoria dei giri | per il programma: non toccare |
| `prove` | le piccole prove: non le legge nessuno, si possono cancellare | **per te** |

## I file di un documento

| File | Che cos'è |
|---|---|
| `<documento>.md` | il testo, da leggere: in cima dice codice, revisione e pagine da controllare |
| `<documento>.disegni.md` | quote e foto dei disegni; c'è solo se qualcuno le ha chieste |
| `<documento>.json` | gli stessi dati, per il programma |
| `<documento>.source.json` | da quale file viene, per non rifarlo ogni volta |
"""

_NOT_USED = {
    "older_revision": "c'è una revisione più nuova",
    SAME_NAME_PDF: "Word: c'è il PDF con lo stesso nome",
}


def documents_page(report: "RunReport", cards: Mapping[str, DocumentCard]) -> str:
    """Tutti i documenti del programma. `cards`: la scheda per cartella del documento."""
    names = short_names(o.source for o in report.outcomes)
    used = [o for o in report.outcomes if _is_used(o)]
    states = {o.source: _state(o) for o in used}
    lines = [f"# Documenti {PROGRAM_NAMES[report.program.value]}", "",
             f"Aggiornato con il giro del {when(report.started_at)}.", ""]
    kinds = kind_order(o.doc_type for o in used)
    if kinds:
        lines += [f"| Tipo | Documenti | {READ} | {TO_CHECK} | {PARTIAL} |",
                  "|---|--:|--:|--:|--:|"]
        rows = [(kind, [o for o in used if o.doc_type == kind]) for kind in kinds]
        if len(rows) > 1:
            rows.append(("**Totale**", used))
        for name, group in rows:
            counts = Counter(states[o.source] for o in group)
            lines.append(f"| {name} | {len(group)} | {counts[READ]} | {counts[TO_CHECK]} | "
                         f"{counts[PARTIAL]} |")
        lines += ["", "Per leggere un documento apri la sua cartella: il file che finisce con "
                      "`.md`."]
    for kind in kinds:
        group = sorted((o for o in used if o.doc_type == kind),
                       key=lambda o: (not _code(o, cards), _code(o, cards).casefold(),
                                      o.source))
        base = _common_folder(group)
        found = [cards[o.bundle] for o in group if o.bundle is not None and o.bundle in cards]
        version = found[0].version_name if found else "Revisione"
        lines += ["", f"## {kind} ({len(group)})", "", f"Cartella: `{base}`", "",
                  f"| Stato | Codice | {version} | Pagine | Documento | Da sapere |",
                  "|:-:|---|---|--:|---|---|"]
        lines += [_row(o, cards.get(o.bundle or ""), states[o.source], base) for o in group]
    lines += _not_used([o for o in report.outcomes if not _is_used(o)], names)
    return "\n".join(lines) + "\n"


def _is_used(outcome: "DocumentOutcome") -> bool:
    return (outcome.doc_type is not None and outcome.bundle is not None
            and outcome.duplicate_of is None and outcome.skipped not in _NOT_USED
            and "name_conflict" not in outcome.reasons)


def _state(outcome: "DocumentOutcome") -> str:
    if outcome.json != "complete":
        return PARTIAL
    return STATES.get(outcome.status or "", TO_CHECK)


def _code(outcome: "DocumentOutcome", cards: Mapping[str, DocumentCard]) -> str:
    card = cards.get(outcome.bundle or "")
    return card.code or "" if card is not None else ""


def _common_folder(outcomes: "Sequence[DocumentOutcome]") -> str:
    """`file_ingestion/<programma>/<tipo>/`: le cartelle in più stanno nel nome."""
    return "/".join((outcomes[0].bundle or "").split("/")[:3]) + "/"


def _row(outcome: "DocumentOutcome", card: DocumentCard | None, state: str, base: str) -> str:
    notes = []
    if outcome.kept or outcome.old_edition:
        notes.append("il file nuovo non si è letto: c'è il risultato di prima")
    elif outcome.json != "complete":
        notes.append("non letto: il perché è in `ultimo.md`")
    if card is not None and card.to_look_at:
        notes.append(card.to_look_at)
    values = ((card.code, card.version, card.pages) if card is not None else (None,) * 3)
    folder = (outcome.bundle or "").removeprefix(base)
    return "| " + " | ".join([state.split()[0], *(cell(value or "—") for value in values),
                              cell(folder), cell("; ".join(notes))]) + " |"


def _not_used(outcomes: "Sequence[DocumentOutcome]", names: Mapping[str, str]) -> list[str]:
    if not outcomes:
        return []
    lines = ["", f"## File non usati ({len(outcomes)})", "", "| File | Perché |", "|---|---|"]
    for outcome in outcomes:
        if outcome.duplicate_of is not None:
            why = f"è uguale a {names[outcome.duplicate_of]}"
        elif outcome.skipped in _NOT_USED:
            why = _NOT_USED[outcome.skipped]
        else:
            why = "; ".join(in_words(reason) for reason in outcome.reasons)
        lines.append(f"| {cell(names[outcome.source])} | {cell(why)} |")
    return lines
