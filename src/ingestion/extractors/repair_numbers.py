"""I numeri di una pagina buona che la lettura di prima, di un altro modello, scriveva diversi.

Due letture dello stesso modello possono sbagliare allo stesso modo, e la pagina passa per buona.
Qui due modelli diversi, che non sanno che cosa era stato letto, guardano sul foglio solo quei
numeri. Se dicono lo stesso si corregge: un numero letto male si cambia, una riga persa si rimette.
Se il numero c'è ma non si riesce a rimetterlo, la pagina è da guardare. Se i due modelli non
trovano una misura è da guardare; se non trovano un numero di paragrafo o un numero intero, che da
soli si ritrovano male, non vuol dire che è sbagliato e non cambia niente. Nei log mai valori.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from ingestion.extractors.repair_doubts import CloserLook, GapAnswer, places_of, same_value
from ingestion.verify.numbers import measures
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


def verdict(found: Difference, answers: Mapping[str, Pair]) -> str:
    """Chi ha ragione, da quello che i due modelli hanno letto senza sapere niente."""
    now = _said(answers["now"], found.now) if found.now is not None else None
    before = _said(answers["before"], found.before) if found.before is not None else None
    if found.before is not None and all(a is not None and a.handwritten
                                        for a in answers["before"]):
        before = False    # scritto a mano: non si trascrive, quindi non è un numero perso
    if (found.now is not None and now is None) or (found.before is not None and before is None):
        return "unsure"
    if now is False and not before and _not_seen(answers["now"]) and not _is_measure(found):
        return "unsure"   # «non lo trovo» non è «è sbagliato»
    if found.now is None:
        return "before" if before else "now"
    if found.before is None:
        return "now" if now else "neither"
    return {(True, False): "now", (False, True): "before", (True, True): "both",
            (False, False): "neither"}[bool(now), bool(before)]


def _not_seen(answers: Pair) -> bool:
    return all(a is not None and a.value is None for a in answers)


def _is_measure(found: Difference) -> bool:
    """Il numero di adesso è un decimale, o un intero con la sua unità."""
    value = found.now or ""
    return bool(re.fullmatch(r"\d+\.\d+", value)) or any(
        value == number for _sign, number, _unit in measures(found.line))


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


@dataclass(frozen=True)
class _Fix:
    """Un numero letto male: la riga, il posto e quello che c'è sul foglio."""

    row: int
    start: int
    end: int
    printed: str = field(repr=False)


def settle_numbers(old: Mapping[str, Any], new: Mapping[str, Any], number: int,
                   found: Sequence[Difference], look: CloserLook) -> tuple[str, list[str]]:
    """La trascrizione corretta, e che cosa resta in dubbio."""
    markdown = new["extraction"]["page_markdown"][str(number)]
    old_lines = page_lines(old, number)
    doubts: list[str] = []
    lost: set[str] = set()
    fixes: list[_Fix] = []
    for difference, answer in zip(found, who_is_right(old, new, number, found, look), strict=True):
        if answer.outcome in {"now", "unsure"}:
            continue       # niente dice con certezza il contrario
        if answer.outcome == "both" or difference.now is None:
            lost.add(difference.before or "")
            continue
        fix = _fix_of(markdown, difference, answer.printed)
        if fix is None:
            doubts.append(f"non confermato: {difference.now}")
        else:
            fixes.append(fix)
    markdown = _fixed(markdown, fixes)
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


def _fix_of(markdown: str, found: Difference, printed: str | None) -> _Fix | None:
    """Dove va il numero giusto; niente se non è un numero come l'altro o se il posto è incerto."""
    if printed is None or found.now is None or not re.fullmatch(r"[\d.,]+", printed):
        return None
    lines = markdown.splitlines()
    where = places_of(found.line, found.now)
    if found.line not in lines or len(where) != 1:
        return None
    return _Fix(lines.index(found.line), *where[0], printed)


def _fixed(markdown: str, fixes: Sequence[_Fix]) -> str:
    """Il testo con i numeri giusti; in una riga dall'ultimo, così i posti degli altri valgono."""
    if not fixes:
        return markdown
    lines = markdown.splitlines()
    for fix in sorted(fixes, key=lambda f: -f.start):
        line = lines[fix.row]
        lines[fix.row] = f"{line[:fix.start]}{fix.printed}{line[fix.end:]}"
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
