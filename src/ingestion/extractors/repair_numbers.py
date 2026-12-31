"""I numeri di una pagina buona che la lettura di prima, di un altro modello, scriveva diversi.

Due letture dello stesso modello possono sbagliare allo stesso modo, e la pagina passa per buona.
Qui due modelli diversi, che non sanno che cosa era stato letto, guardano sul foglio solo quei
numeri. Se dicono lo stesso si corregge: un numero letto male si cambia, una riga persa si rimette.
Se il numero c'è ma non si riesce a rimetterlo, la pagina è da guardare. Nei log mai valori.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from ingestion.extractors.repair_doubts import CloserLook, GapAnswer, places_of, same_value
from ingestion.verify.page_numbers import Difference, numbers_in, page_lines

Pair = tuple[GapAnswer | None, GapAnswer | None]


def _said(answers: Pair, value: str) -> bool | None:
    """Il valore è sul foglio in quel posto? None se i due modelli non dicono lo stesso."""
    one, two = answers
    if one is None or two is None:
        return None
    if one.value is None and two.value is None:
        return False
    return same_value(two.value, value) if same_value(one.value, two.value) else None


def verdict(found: Difference, answers: Mapping[str, Pair]
            ) -> str:
    """Chi ha ragione, da quello che i due modelli hanno letto senza sapere niente."""
    now = _said(answers["now"], found.now) if found.now is not None else None
    before = _said(answers["before"], found.before) if found.before is not None else None
    if found.before is not None and all(a is not None and a.handwritten
                                        for a in answers["before"]):
        before = False    # scritto a mano: non si trascrive, quindi non è un numero perso
    if (found.now is not None and now is None) or (found.before is not None and before is None):
        return "unsure"
    if found.now is None:
        return "before" if before else "now"
    if found.before is None:
        return "now" if now else "neither"
    return {(True, False): "now", (False, True): "before", (True, True): "both",
            (False, False): "neither"}[bool(now), bool(before)]


@dataclass(frozen=True)
class Answer:
    """Chi ha ragione su un numero, e che cosa c'è davvero al posto di quello di adesso (se i due
    modelli dicono lo stesso)."""

    outcome: str
    printed: str | None = field(default=None, repr=False)


def who_is_right(old: Mapping[str, Any], new: Mapping[str, Any], number: int,
                 found: Sequence[Difference], look: CloserLook) -> list[Answer]:
    """Gli esiti dei numeri diversi di una pagina."""
    lines = {"now": page_lines(new, number), "before": page_lines(old, number)}
    asked = [(at, which, value) for at, difference in enumerate(found)
             for which, value in (("now", difference.now), ("before", difference.before))
             if value is not None]
    said = look.read_hidden(number, [(value, lines[which], which == "now")
                                     for _at, which, value in asked])
    answers: list[dict[str, Pair]] = [{} for _ in found]
    for (at, which, _value), pair in zip(asked, said, strict=True):
        answers[at][which] = pair
    return [Answer(verdict(difference, given), _printed(given.get("now")))
            for difference, given in zip(found, answers, strict=True)]


def _printed(pair: Pair | None) -> str | None:
    one, two = pair or (None, None)
    if one is None or two is None:
        return None
    same = same_value(one.value, two.value) and not (one.handwritten and two.handwritten)
    return two.value if same else None


def settle_numbers(old: Mapping[str, Any], new: Mapping[str, Any], number: int,
                   found: Sequence[Difference], look: CloserLook) -> tuple[str, list[str]]:
    """La trascrizione corretta, e che cosa resta in dubbio."""
    markdown = new["extraction"]["page_markdown"][str(number)]
    old_lines = page_lines(old, number)
    doubts: list[str] = []
    lost: set[str] = set()
    for difference, answer in zip(found, who_is_right(old, new, number, found, look), strict=True):
        if answer.outcome in {"now", "unsure"}:
            continue       # niente dice con certezza il contrario
        if answer.outcome == "both" or difference.now is None:
            lost.add(difference.before or "")
            continue
        fixed = _replaced(markdown, difference, answer.printed)
        if fixed is None:
            doubts.append(f"non confermato: {difference.now}")
        else:
            markdown = fixed
    if lost:
        back = _put_back(markdown, old_lines, lost)
        if back is None:
            rows = [line for line in old_lines if numbers_in(line) & lost]
            back = look.put_back(number, markdown, rows, lost)
        if back is None:
            doubts += [f"manca: {value}" for value in sorted(lost)]
        else:
            markdown = back
    return markdown, doubts


def _replaced(markdown: str, found: Difference, printed: str | None) -> str | None:
    """Il numero giusto al posto di quello letto male; niente se non è un numero come l'altro."""
    if printed is None or found.now is None or not re.fullmatch(r"[\d.,]+", printed):
        return None
    lines = markdown.splitlines()
    at = lines.index(found.line) if found.line in lines else None
    where = places_of(found.line, found.now)
    if at is None or len(where) != 1:
        return None
    (start, end), = where
    lines[at] = f"{found.line[:start]}{printed}{found.line[end:]}"
    return "\n".join(lines)


def _put_back(markdown: str, old_lines: Sequence[str], lost: set[str]) -> str | None:
    """Le righe perse rimesse senza modello: solo se la riga di prima e quella dopo ci sono, una
    volta sola e una accanto all'altra, e in mezzo non manca altro."""
    old = [line for line in old_lines if line.strip()]
    lines = markdown.splitlines()
    for at, row in enumerate(old):
        if not numbers_in(row) & lost:
            continue
        if not numbers_in(row) <= numbers_in("\n".join(lines)) | lost:
            return None         # la riga ha anche un numero che nessuno ha confermato
        full = [n for n, line in enumerate(lines) if line.strip()]
        keys = [_key(lines[n]) for n in full]
        above = _key(old[at - 1]) if at else ""
        below = next((_key(line) for line in old[at + 1:] if not numbers_in(line) & lost), None)
        if keys.count(above) != 1 or (below is not None and keys.count(below) != 1):
            return None
        here = keys.index(above)
        if (keys.index(below) != here + 1) if below is not None else here != len(keys) - 1:
            return None
        both_rows = row.lstrip().startswith("|") and lines[full[here]].lstrip().startswith("|")
        lines[full[here] + 1:full[here] + 1] = [row] if both_rows else ["", row]
    return "\n".join(lines)


def _key(line: str) -> str:
    return re.sub(r"[\s*]+", "", line).casefold().replace(",", ".")
