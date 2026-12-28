"""Rapporto del giro di costruzione dell'indice: conteggi e segnalazioni, senza testo."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

_LIST_LIMIT = 200


@dataclass
class IndexReport:
    """Riepilogo del giro: solo chiavi, codici e conteggi, mai testo dei documenti."""

    program: str
    version: str
    documents: int = 0
    tasks: int = 0
    tags: int = 0
    sheets: int = 0
    dr: int = 0
    toc_lines: int = 0
    without_tasks: list[str] = field(default_factory=list)
    repeated: list[tuple[str, str, int]] = field(default_factory=list)
    long_tasks: list[tuple[str, str, int]] = field(default_factory=list)
    unread_pages: dict[str, int] = field(default_factory=dict)
    shared_names: list[tuple[str, list[str]]] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    dropped: dict[str, int] = field(default_factory=dict)
    # File della sorgente non letti (solo per le cartelle: sources.py), con il motivo.
    skipped: list[tuple[str, str]] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        """Restituisce i conteggi principali del rapporto, per nome."""
        return {
            "documenti": self.documents,
            "task": self.tasks,
            "targhe": self.tags,
            "schede": self.sheets,
            "recommendation_dr": self.dr,
            "documenti_senza_task": len(self.without_tasks),
            "pagine_non_lette": sum(self.unread_pages.values()),
            "righe_di_sommario": self.toc_lines,
            "conflitti": len(self.conflicts),
            "file_scartati": len(self.skipped),
        }

    def to_json(self) -> dict[str, Any]:
        """Restituisce il rapporto come dizionario pronto per il JSON."""
        return {
            "programma": self.program,
            "versione": self.version,
            "conteggi": self.counts(),
            "documenti_senza_task": self.without_tasks,
            "codici_ripetuti": [list(item) for item in self.repeated],
            "task_lunghi": [list(item) for item in self.long_tasks],
            "pagine_non_lette": self.unread_pages,
            "nomi_in_comune": [[name, keys] for name, keys in self.shared_names],
            "conflitti": self.conflicts,
            "scartati": self.dropped,
            "file_non_letti": [list(item) for item in self.skipped],
        }

    def render(self) -> str:
        """Restituisce il rapporto come testo Markdown."""
        out = [
            f"# Indice {self.program}, versione {self.version}",
            "",
            "| Voce | Numero |",
            "|---|---|",
        ]
        out += [f"| {name} | {value} |" for name, value in self.counts().items()]

        def section(title: str, note: str, rows: Sequence[str]) -> None:
            if not rows:
                return
            out.extend(["", f"## {title}", "", note, ""])
            out.extend(f"- {row}" for row in rows[:_LIST_LIMIT])
            if len(rows) > _LIST_LIMIT:
                out.append(f"- ... e altri {len(rows) - _LIST_LIMIT}")

        section(
            "File non letti",
            "Non sono nell'indice: correggere il file e rifare il giro.",
            [f"`{name}`: {reason}" for name, reason in self.skipped],
        )
        section(
            "Documenti senza task",
            "Nessuna riga apre un task: o il documento non ne ha, o la regola del titolo non "
            "lo riconosce (vedi regole.json).",
            [f"`{key}`" for key in self.without_tasks],
        )
        section(
            "Pagine non lette",
            "Pagine senza testo valido (scansioni?): i task lì dentro non si trovano.",
            [f"`{key}`: {count}" for key, count in sorted(self.unread_pages.items())],
        )
        section(
            "Codici aperti in più punti",
            "Lo stesso codice apre un task in punti separati (sommario senza puntini, "
            "duplicato?): si è tenuto il blocco più lungo. Controllare a mano qualche caso.",
            [f"`{key}` {code}: {count} punti" for key, code, count in self.repeated],
        )
        section(
            "Task lunghi",
            "Più righe della soglia: forse la regola non vede il titolo del task successivo.",
            [f"`{key}` {code}: {count} righe" for key, code, count in self.long_tasks],
        )
        section(
            "Nomi in comune",
            "Lo stesso nome porta a documenti di codici diversi: v2 risponderà «ambiguo».",
            [f"`{name}`: {', '.join(keys)}" for name, keys in self.shared_names],
        )
        section("Conflitti", "Voci doppie: ne è rimasta una sola.", self.conflicts)
        section(
            "Righe scartate",
            "Righe dei record che non possono entrare nell'indice, per motivo.",
            [f"{reason}: {count}" for reason, count in sorted(self.dropped.items())],
        )
        return "\n".join(out) + "\n"
