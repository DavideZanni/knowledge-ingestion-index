"""Voci dell'indice, indipendenti da come sono state estratte.

Chi integra (la pipeline di ingestion, oppure `sources.py` per una cartella di file) converte
i propri record in queste voci; `build.py` le trasforma nei file letti da cycle-validation-v2.
Le voci non portano mai motivi in forma di testo libero: `Entries.dropped` conta i motivi
per codice (`dr_row_no_serial`, ...), così report e log non contengono testo dei documenti.
"""

import re
from collections import Counter
from dataclasses import dataclass, field


@dataclass(frozen=True)
class ManualDoc:
    """Manuale civile (SPM, RM) o procedura DR: testo a righe con i marcatori di pagina."""

    key: str
    lines: tuple[str, ...]
    code: str | None = None
    version: str | None = None
    title: str = ""
    kind: str | None = None
    published: bool = True
    partial: bool = False
    aliases: tuple[str, ...] = ()
    status: str = ""  # record status, only for ingestion_report.json
    # Testate e piè di pagina: confermano il codice di un data module LEAP, non vanno nel testo.
    header_lines: tuple[str, ...] = ()


@dataclass(frozen=True)
class TagRow:
    """Una targa con la sua funzione."""

    tag: str
    function: str | None = None
    needs_review: bool = False
    reasons: tuple[str, ...] = ()  # codes for uncertainty.json, never document text


@dataclass(frozen=True)
class SheetRow:
    """Riga di una tabella SP. `table_id` e `edition_rank` servono solo a tenere l'edizione
    più recente di ogni tabella: non finiscono nel file scritto."""

    code: str
    edition: str | None = None
    treatment: str | None = None
    engine_families: tuple[str, ...] = ()
    table_id: str = ""
    edition_rank: tuple[int, str] = (0, "")
    needs_review: bool = False
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class DrRow:
    """Una recommendation DR per un numero di serie."""

    serial_number: str
    conditions: tuple[int, ...]
    procedure: str
    reference: str | None = None
    tasks: tuple[str, ...] = ()
    # Vuoto = lo deduce build_index dai task (solo se stanno tutti in un solo manuale).
    manual: str | None = None
    needs_review: bool = False
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class CatalogDoc:
    """Pubblicazione EJ200 (RN, EF, RDR): una voce del catalogo e il suo testo."""

    code: str
    kind: str
    document_id: str
    lines: tuple[str, ...]
    issue: str | None = None
    title: str = ""
    published: bool = True
    partial: bool = False
    references: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()
    status: str = ""  # record status, only for ingestion_report.json


@dataclass
class Entries:
    """Raccolta delle voci lette da una sorgente: manuali, targhe, schede, DR, catalogo."""

    manuals: list[ManualDoc] = field(default_factory=list)
    tags: list[TagRow] = field(default_factory=list)
    sheets: list[SheetRow] = field(default_factory=list)
    dr: list[DrRow] = field(default_factory=list)
    catalog: list[CatalogDoc] = field(default_factory=list)
    dropped: Counter[str] = field(default_factory=Counter)

    def extend(self, other: "Entries") -> None:
        """Aggiunge a questa raccolta tutte le voci di un'altra."""
        self.manuals.extend(other.manuals)
        self.tags.extend(other.tags)
        self.sheets.extend(other.sheets)
        self.dr.extend(other.dr)
        self.catalog.extend(other.catalog)
        self.dropped.update(other.dropped)


def status_flags(status: str, has_content: bool = True) -> tuple[bool, bool]:
    """(published, partial) dallo stato del record. `needs_review` e `blocked` sono parziali ma
    pubblicati: l'incompletezza è un'informazione, non un blocco. Non si pubblica solo un
    documento senza contenuto (file che non si apre o senza testo)."""
    if not has_content:
        return False, False
    return True, status in {"needs_review", "blocked"}


# v2 riconosce come "non applicabili" `accept as is` e `reject` (resolve/dr.py).
DR_PROCEDURES = {"repair": "Repair", "accept_as_is": "Accept as is", "reject": "Reject"}
_SEPARATORS = re.compile(r"[\s\-]+")


def dr_procedure(decision: str | None) -> str | None:
    """Riceve una decisione e restituisce il nome della procedura, o None se non nota."""
    if not decision:
        return None
    return DR_PROCEDURES.get(_SEPARATORS.sub("_", decision.strip()).casefold())


_INTEGER = re.compile(r"\s*\d+\s*")


def dr_condition(value: object) -> int:
    """Numero di condizione DR: un intero, anche scritto «3» o 3.0. Un valore non intero
    (1.9) o un booleano è un ValueError: prima diventavano 1 in silenzio."""
    if isinstance(value, bool):
        raise ValueError("dr_condition")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and _INTEGER.fullmatch(value):
        return int(value)
    raise ValueError("dr_condition")


_EDITION = re.compile(r"ed\.?\s*(\d+)", re.IGNORECASE)
_DATE = re.compile(r"(?<!\d)(\d{8})(?!\d)")


def edition_rank(label: str | None) -> tuple[int, str]:
    """Ordine delle edizioni SP: numero dell'edizione, poi data AAAAMMGG (`ed42_20260504`)."""
    if not label:
        return 0, ""
    number = _EDITION.search(label)
    date = _DATE.search(label)
    return (int(number.group(1)) if number else 0, date.group(1) if date else "")
