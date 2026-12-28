"""Rapporto del giro di costruzione dell'indice: conteggi e segnalazioni, senza testo."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

_LIST_LIMIT = 200
_PROGRAMS = {"civil": "dei documenti civili", "ej200": "EJ200"}
_WHY = {
    "json_mancante": "il documento non è ancora stato letto",
    "json_invalido": "il JSON non si apre",
    "forma_non_valida": "il JSON non ha la forma prevista",
    "fuori_programma": "è di un altro programma",
    "tm_row_no_tag": "targa senza numero",
    "tm_row_cancelled": "targa annullata",
    "sp_row_no_code": "scheda senza codice",
    "sp_row_cancelled": "scheda annullata",
    "dr_row_no_serial": "riga di un DR senza numero di serie",
    "dr_row_no_decision": "riga di un DR senza decisione",
    "dr_row_bad_conditions": "riga di un DR con le condizioni non chiare",
    "rdr_not_rdr": "il documento è fra le RDR, ma dentro non sembra una RDR",
    "rdr_no_code": "RDR senza numero",
    "repair_not_rn_ri": "il documento è fra le RN o le RI, ma dentro non lo sembra",
    "repair_no_code": "RN o RI senza codice",
}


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
        """Restituisce il rapporto come testo Markdown: prima i numeri, poi che cosa guardare."""
        counts = (("Documenti", self.documents), ("Task", self.tasks), ("Targhe", self.tags),
                  ("Schede di processo", self.sheets), ("Raccomandazioni dei DR", self.dr))
        out = [
            f"# Indice {_PROGRAMS.get(self.program, self.program)}",
            "",
            "È quello che legge la validazione.",
            "",
            "| Che cosa c'è | Quanti |",
            "|---|--:|",
        ]
        out += [f"| {name} | {value} |" for name, value in counts if value or name == "Documenti"]
        numbers = len(out)

        def section(title: str, note: str, rows: Sequence[str]) -> None:
            if not rows:
                return
            out.extend(["", f"### {title} ({len(rows)})", "", note, ""])
            out.extend(f"- {row}" for row in rows[:_LIST_LIMIT])
            if len(rows) > _LIST_LIMIT:
                out.append(f"- ... e altri {len(rows) - _LIST_LIMIT}")

        section(
            "Documenti rimasti fuori",
            "Correggere il file e rifare il giro.",
            [f"`{name}`: {_WHY.get(reason, reason)}" for name, reason in self.skipped],
        )
        section(
            "Documenti con pagine non lette",
            "I task di quelle pagine non si trovano.",
            [f"`{key}`: {count}" for key, count in sorted(self.unread_pages.items())],
        )
        section(
            "Documenti senza task",
            "O il documento non ne ha, o il titolo del task è scritto in un modo non previsto.",
            [f"`{key}`" for key in self.without_tasks],
        )
        section(
            "Documenti doppi",
            "Lo stesso documento c'era due volte: ne è rimasta una copia, la più completa.",
            [f"`{item.partition(':')[2] or item}`" for item in self.conflicts],
        )
        section(
            "Task che compaiono più volte",
            "Si è tenuto il testo più lungo.",
            [f"`{key}`, task {code}: {count} volte" for key, code, count in self.repeated],
        )
        section(
            "Task molto lunghi",
            "Forse non si è visto il titolo del task dopo.",
            [f"`{key}`, task {code}: {count} righe" for key, code, count in self.long_tasks],
        )
        section(
            "Nomi uguali per documenti diversi",
            "Con questo nome la validazione risponde «ambiguo».",
            [f"`{name}`: {', '.join(keys)}" for name, keys in self.shared_names],
        )
        section(
            "Altro che non è nell'indice",
            "Per motivo, con il numero di volte.",
            [f"{_WHY.get(reason, reason)}: {count}"
             for reason, count in sorted(self.dropped.items())],
        )
        if len(out) == numbers:
            return "\n".join([*out, "", "Niente da guardare."]) + "\n"
        return "\n".join([*out[:numbers], "", "## Da guardare", *out[numbers:]]) + "\n"
