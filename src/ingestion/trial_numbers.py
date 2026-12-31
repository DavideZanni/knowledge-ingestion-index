"""I numeri delle pagine «buone» che sono solo immagine, confrontati con la lettura di prima.

Lì non c'è un testo del PDF che dica chi ha ragione: la pagina è buona perché due letture dicono lo
stesso, e se sbagliano allo stesso modo l'errore passa. Se prima l'aveva letta un altro modello, i
numeri diversi dicono dove guardare. Non decide niente: scrive l'elenco nella cartella della prova,
`numeri-diversi.md`, e a schermo vanno solo i conteggi.
"""

import json
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from typing import Any

from ingestion.run_summary import cell
from ingestion.verify.page_numbers import Difference, by_page, numbers_in, page_lines

TRIALS = "prove"
REPORT = "numeri-diversi.md"
CHECKED = "numeri-verificati.md"  # c'è se due modelli li hanno già controllati
READERS = 16           # file letti insieme
_LINE_CHARS = 90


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


def compare(old: Mapping[str, Any], new: Mapping[str, Any],
            count: NumbersCount) -> list[Difference]:
    """I numeri diversi di un documento, contati in `count`."""
    found: list[Difference] = []
    count.documents += 1
    for number, page in by_page(old, new).items():
        if page is None:
            count.same_model += 1
            continue
        count.heading += page.heading
        count.pages += 1
        count.equal += not page.found
        count.numbers += len(numbers_in("\n".join(page_lines(new, number))))
        for difference in page.found:
            if difference.one_digit:
                count.one_digit += 1
            elif difference.before is None:
                count.added += 1
            elif difference.now is None:
                count.lost += 1
            else:
                count.changed += 1
        found += page.found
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
