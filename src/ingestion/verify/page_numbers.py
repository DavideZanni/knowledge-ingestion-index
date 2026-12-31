"""I numeri di una pagina già letta, presi dal JSON di un documento.

Servono a confrontare due letture della stessa pagina: quella di prima e quella di adesso."""

import re
from collections import defaultdict
from collections.abc import Mapping
from typing import Any

from ingestion.verify.numbers import plain_numbers

NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")
_SHEET_RE = re.compile(r"\b(?:sheet|foglio|page|pagina|pag)\b\D{0,25}\d+(?:\s*(?:/|of|di)\s*\d+)?",
                       re.IGNORECASE)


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


def lost_lines(old: Mapping[str, Any], new: Mapping[str, Any], number: int) -> list[str]:
    """Le righe della lettura di prima con un numero che la pagina adesso non ha più, da nessuna
    parte. La testata non conta."""
    (lines, _all), (_lines, now) = (
        body_and_all(data["extraction"], page) for data in (old, new)
        for page in data["extraction"]["pages"] if page["page_number"] == number)
    headings, there = headings_of(old) | headings_of(new), numbers_in(now)
    return [line for line in lines if without_sheet(line) not in headings
            and numbers_in(without_sheet(line)) - there]


def without_sheet(line: str) -> str:
    """La riga senza il numero del foglio, che cambia a ogni pagina."""
    return _SHEET_RE.sub("#", " ".join(line.split()))
