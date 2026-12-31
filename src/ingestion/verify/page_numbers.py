"""I numeri di una pagina già letta, presi dal JSON di un documento.

Servono a confrontare due letture della stessa pagina: quella di prima, di un altro modello, e
quella di adesso. Il confronto non decide chi ha ragione: dice dove guardare.
"""

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any

from ingestion.models import PageOutcome, Program
from ingestion.verify.numbers import plain_numbers

NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")
_SHEET_RE = re.compile(r"\b(?:sheet|foglio|page|pagina|pag)\b\D{0,25}\d+(?:\s*(?:/|of|di)\s*\d+)?",
                       re.IGNORECASE)
_ALIKE = 0.8           # due righe sono la stessa se, tolto il numero, si somigliano così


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


def numbers_in(text: str) -> set[str]:
    """I numeri di un testo, con il punto dei decimali."""
    return {found.replace(",", ".") for found in NUMBER_RE.findall(plain_numbers(text))}


def body_and_all(extraction: Mapping[str, Any], page: Mapping[str, Any]) -> tuple[list[str], str]:
    """Le righe del corpo, senza quelle dei disegni, e tutto quello che la pagina dice."""
    text = page.get("text") or {}
    written = (extraction.get("page_markdown") or {}).get(str(page["page_number"]))
    plain = [part["text"] for name in ("lines", "cells") for part in text.get(name) or []]
    lines = written.splitlines() if written else plain
    figures = [f"{size['value']} {size.get('tolerance') or ''}" if size else figure.get("text")
               for figure in page.get("figures") or []
               for size in (*(figure.get("dimensions") or []), None)]
    others = [*(text.get("header_footer") or []),
              *(span["text"] for span in text.get("deleted_text") or [])]
    return ([line for line in lines if not line.lstrip().startswith(">")],
            "\n".join(filter(None, [*lines, *plain, *others, *figures])))


def page_lines(record: Mapping[str, Any], number: int) -> list[str]:
    """Le righe di una pagina, quelle in cui si cercano i numeri."""
    extraction = record["extraction"]
    page = next(p for p in extraction["pages"] if p["page_number"] == number)
    return body_and_all(extraction, page)[0]


def headings_of(new: Mapping[str, Any]) -> set[str]:
    """Le righe uguali su più pagine di un documento, a parte il numero del foglio."""
    pages: defaultdict[str, set[int]] = defaultdict(set)
    for page in new["extraction"]["pages"]:
        if page.get("text"):
            lines = [*body_and_all(new["extraction"], page)[0],
                     *(page["text"].get("header_footer") or [])]
            for line in lines:
                pages[without_sheet(line)].add(page["page_number"])
    return {line for line, where in pages.items() if len(where) > 1}


def without_sheet(line: str) -> str:
    """La riga senza il numero del foglio, che cambia a ogni pagina, e senza i trattini in fondo e
    all'inizio: la testata può stare in una riga sola o in due."""
    return _SHEET_RE.sub("#", " ".join(line.split())).strip(" #|*-–—")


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
    """Un numero della testata, o del nome del motore, che una delle due letture non ha scritto."""
    line = without_sheet(found.line)
    value = found.now or found.before
    return None in (found.before, found.now) and (
        line in headings or line.casefold() in set(Program) or value not in numbers_in(line))


@dataclass(frozen=True)
class PageDifferences:
    """I numeri diversi di una pagina, e quanti altri erano solo della testata."""

    found: list[Difference] = field(repr=False)
    heading: int = 0


def by_page(old: Mapping[str, Any], new: Mapping[str, Any]) -> dict[int, PageDifferences | None]:
    """Le pagine buone perché due letture dicono lo stesso, confrontate con quelle di prima. None se
    prima le aveva lette lo stesso modello: non può confermare sé stesso."""
    before = {p["page_number"]: p for p in old["extraction"]["pages"] if p.get("text")}
    headings = headings_of(new) | headings_of(old)
    pages: dict[int, PageDifferences | None] = {}
    for page in new["extraction"]["pages"]:
        number, text = page["page_number"], page.get("text")
        if page["outcome"] != PageOutcome.cross_checked.value or not text or number not in before:
            continue
        if text.get("model") == before[number]["text"].get("model"):
            pages[number] = None
            continue
        every = differences(old, new, number)
        found = [d for d in every if not _of_heading(d, headings)]
        pages[number] = PageDifferences(found, len(every) - len(found))
    return pages
