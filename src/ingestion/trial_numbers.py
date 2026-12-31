"""I numeri delle pagine «buone» che sono solo immagine, confrontati con la lettura di prima.

Lì non c'è un testo del PDF che dica chi ha ragione: la pagina è buona perché due letture dicono lo
stesso, e se sbagliano allo stesso modo l'errore passa. Se prima l'aveva letta un altro modello, i
numeri diversi dicono dove guardare. Non decide niente: scrive l'elenco nella cartella della prova,
`numeri-diversi.md`, e a schermo vanno solo i conteggi.
"""

import json
from collections.abc import Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher
from typing import Any

from ingestion.models import PageOutcome
from ingestion.run_summary import cell
from ingestion.verify.numbers import plain_numbers
from ingestion.verify.page_numbers import (
    NUMBER_RE,
    body_and_all,
    headings_of,
    numbers_in,
    without_sheet,
)

TRIALS = "prove"
REPORT = "numeri-diversi.md"
CHECKED = "numeri-verificati.md"  # c'è se due modelli li hanno già controllati
READERS = 16           # file letti insieme
_ALIKE = 0.8           # due righe sono la stessa se, tolto il numero, si somigliano così
_LINE_CHARS = 90


@dataclass(frozen=True)
class Difference:
    """Un numero diverso: com'era prima, com'è adesso (uno dei due può mancare) e la sua riga."""

    page: int
    before: str | None = field(repr=False)
    now: str | None = field(repr=False)
    line: str = field(repr=False)

    @property
    def one_digit(self) -> bool:
        """Lo stesso numero con una cifra sola diversa: quasi sempre uno dei due è letto male."""
        return (self.before is not None and self.now is not None
                and len(self.before) == len(self.now)
                and sum(a != b for a, b in zip(self.before, self.now, strict=True)) == 1)


@dataclass
class NumbersCount:
    """Solo conteggi, per un tipo di documento."""

    documents: int = 0
    pages: int = 0         # solo immagine, buone, lette prima da un altro modello
    same_model: int = 0    # solo immagine e buone, ma prima le aveva lette lo stesso modello
    equal: int = 0         # pagine con gli stessi numeri
    numbers: int = 0
    one_digit: int = 0     # stesso posto, una cifra diversa
    changed: int = 0       # stesso posto, numero diverso
    lost: int = 0          # c'era prima e adesso no
    added: int = 0         # c'è adesso e prima no
    heading: int = 0       # è della testata: non si guarda


def _where(lines: Iterable[str], numbers: set[str]) -> list[tuple[str, str]]:
    """Ogni numero con la prima riga in cui sta."""
    left, found = set(numbers), []
    for line in lines:
        for number in sorted(numbers_in(line) & left):
            found.append((number, line))
            left.discard(number)
    return found


def _alike(line: str, other: str) -> float:
    first, second = (NUMBER_RE.sub("#", plain_numbers(text)) for text in (line, other))
    return SequenceMatcher(None, first, second, autojunk=False).ratio()


def differences(old: Mapping[str, Any], new: Mapping[str, Any], number: int) -> list[Difference]:
    """I numeri diversi di una pagina, prima quelli allo stesso posto. `old` e `new`: i due JSON."""
    pages = []
    for data in (old, new):
        extraction = data["extraction"]
        page = next(p for p in extraction["pages"] if p["page_number"] == number)
        pages.append(body_and_all(extraction, page))
    (lines, everything), (lines_now, everything_now) = pages
    lost = _where(lines, numbers_in("\n".join(lines)) - numbers_in(everything_now))
    added = _where(lines_now, numbers_in("\n".join(lines_now)) - numbers_in(everything))
    found = []
    for now, line in added:
        near = max(lost, default=None, key=lambda item: (
            _alike(item[1], line), SequenceMatcher(None, item[0], now).ratio()))
        if near is not None and _alike(near[1], line) >= _ALIKE:
            lost.remove(near)
            found.append(Difference(number, near[0], now, line))
        else:
            found.append(Difference(number, None, now, line))
    found += [Difference(number, before, None, line) for before, line in lost]
    return sorted(found, key=lambda d: (not d.one_digit, d.before is None or d.now is None))


def _of_heading(found: Difference, headings: set[str]) -> bool:
    """Un numero della testata, che una delle due letture ha lasciato fuori."""
    line = without_sheet(found.line)
    value = found.now or found.before
    return None in (found.before, found.now) and (
        line in headings or value not in numbers_in(line))


def compare(old: Mapping[str, Any], new: Mapping[str, Any],
            count: NumbersCount) -> list[Difference]:
    """I numeri diversi di un documento, contati in `count`."""
    before = {p["page_number"]: p for p in old["extraction"]["pages"] if p.get("text")}
    found: list[Difference] = []
    headings = headings_of(new) | headings_of(old)
    count.documents += 1
    for page in new["extraction"]["pages"]:
        number, text = page["page_number"], page.get("text")
        if page["outcome"] != PageOutcome.cross_checked.value or not text or number not in before:
            continue
        if text.get("model") == before[number]["text"].get("model"):
            count.same_model += 1
            continue
        every = differences(old, new, number)
        here = [d for d in every if not _of_heading(d, headings)]
        count.heading += len(every) - len(here)
        count.pages += 1
        count.equal += not here
        count.numbers += len(numbers_in("\n".join(body_and_all(new["extraction"], page)[0])))
        for difference in here:
            if difference.one_digit:
                count.one_digit += 1
            elif difference.before is None:
                count.added += 1
            elif difference.now is None:
                count.lost += 1
            else:
                count.changed += 1
        found += here
    return found


def last_trial(store: Any) -> str | None:
    """La cartella dell'ultima prova finita; niente se non ce n'è."""
    runs = [key.split("/")[1] for key in store.list(f"{TRIALS}/").keys
            if key.count("/") == 2 and key.endswith("/report.md")]
    return f"{TRIALS}/{max(runs)}/" if runs else None


@dataclass(frozen=True)
class Compared:
    """Un documento della prova con i suoi numeri diversi; `old` e `new` sono i due JSON."""

    name: str
    kind: str
    old: Mapping[str, Any] = field(repr=False)
    new: Mapping[str, Any] = field(repr=False)
    found: list[Difference] = field(repr=False)


def compared(store: Any, folder: str) -> tuple[list[Compared], dict[str, NumbersCount]]:
    """I documenti della prova confrontati con quelli in uso, e i conteggi per tipo."""
    keys = sorted(key for key in store.list(f"{folder}file_ingestion/").keys
                  if key.endswith(".json") and key.split("/")[-1] == f"{key.split('/')[-2]}.json")
    documents: list[Compared] = []
    counts: dict[str, NumbersCount] = {}

    def both(key: str) -> list[Any]:
        files = [store.get(name) for name in (key.removeprefix(folder), key)]
        return [json.loads(file.data) if file is not None else None for file in files]

    with ThreadPoolExecutor(READERS) as readers:
        for key, (old, new) in zip(keys, readers.map(both, keys), strict=True):
            if old is None or not all(
                    (data.get("extraction") or {}).get("pages") for data in (old, new)):
                continue
            kind = key.removeprefix(folder).split("/")[2].upper()
            found = compare(old, new, counts.setdefault(kind, NumbersCount()))
            documents.append(Compared(key.split("/")[-2], kind, old, new, found))
    return documents, dict(sorted(counts.items()))


def count_numbers(store: Any, folder: str) -> dict[str, dict[str, int]]:
    """Confronta i documenti della prova con quelli in uso, scrive l'elenco nella cartella della
    prova e restituisce i conteggi per tipo. Un elenco già controllato non si riscrive."""
    documents, counts = compared(store, folder)
    rows = [(document.name, found) for document in documents for found in document.found]
    pages = sum(count.pages for count in counts.values())
    if store.get(folder + CHECKED) is None:
        store.put(folder + REPORT, report(
            rows, f"{pages} pagine confrontate, {len(rows)} numeri diversi, senza contare quelli "
            "della testata.").encode())
    return {kind: asdict(count) for kind, count in sorted(counts.items())}


def report(rows: list[tuple[str, Difference]], summary: str) -> str:
    """L'elenco dei numeri diversi, una riga l'uno."""
    lines = ["# Numeri diversi nelle pagine buone che sono solo immagine", "",
             f"{summary} Chi ha ragione lo dice solo il foglio: apri il PDF a quella pagina.", "",
             "Prima le righe più sospette: lo stesso numero con una cifra sola diversa.", "",
             "| Documento | Pagina | Prima | Adesso | Riga |", "|---|--:|---|---|---|"]
    ordered = sorted(rows, key=lambda row: (
        not row[1].one_digit, row[1].before is None or row[1].now is None, row[0], row[1].page))
    for name, found in ordered:
        line = " ".join(found.line.replace("|", " ").split())
        short = line if len(line) <= _LINE_CHARS else line[:_LINE_CHARS] + "…"
        lines.append(f"| {cell(name)} | {found.page} | {found.before or '-'} | "
                     f"{found.now or '-'} | {cell(short)} |")
    return "\n".join(lines) + "\n"
