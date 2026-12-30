"""Lo stesso numero scritto in due modi vale uguale; un numero diverso si vede sempre.

«R0.5», «Ø 12.5», «0.5 - 0.8», «+0.1/-0.2» e «.020» si riportano a una forma sola prima del
confronto. I numeri interi con l'unità («12 mm», «45°») si confrontano a parte: da soli sono troppo
comuni, ma con l'unità sono una misura.
"""

import re
import unicodedata
from collections.abc import Iterable

_NUM = r"\d+(?:[.,]\d+)?"
_FREE = r"(?<![\w.,/-])"                  # il numero comincia qui, non a metà di un codice
DASH_RE = re.compile("[‐-―−]")  # i trattini che non sono «-»
_SIGNS = str.maketrans({**dict.fromkeys("ΦφϕøØ⌀", "Ø"), "º": "°", "μ": "µ", "×": "x"})
# «mm²» e «mm2», «CO₂» e «CO2»: dopo una lettera è la stessa cifra. «10²» invece non è «102».
_RAISED_RE = re.compile(r"(?<=[^\W\d_])[⁰¹²³⁴-⁹₀-₉]")
_SYMBOL_FONT_RE = re.compile(r"\bÆ(?=\s?\d)")             # il diametro nel carattere Symbol
_LESS_RE = re.compile(r"<\s?=")
_MORE_RE = re.compile(r">\s?=")
_BARE_DECIMAL_RE = re.compile(r"(?<![\w.,/-])([RMØ±+<>≤≥=-]?)([.,]\d+)(?!\w*[.,/-]?\d)")
_PREFIX_RE = re.compile(r"(?<!\w)(SR|Ra|Rz|[RMØ<>≤≥=±])\s?(?=\d+[.,]\d)")
_BY_RE = re.compile(rf"(?<![\w.,/-])({_NUM})\s?x\s?(?={_NUM}(?!\w*-))")
_VALUE = r"[+±-]?\d+(?:[.,]\d+)?"
_RANGE_RE = re.compile(rf"(?<![\w.,/+±-])({_VALUE})\s?(?:÷|-|/)\s?({_VALUE})(?![\w.,/-]*\d)(?!-)")
_TOLERANCE_RE = re.compile(rf"(?<=\d)(?=[+±]{_NUM})")
_OPEN_RANGE_RE = re.compile(r"(\d[.,]\d+)\s?-\s*$")  # l'intervallo continua sulla riga dopo
_WORD_UNITS = {"mm": "mm", "cm": "cm", "µm": "µm", "um": "µm", "nm": "nm", "bar": "bar",
               "psi": "psi", "inch": "in", "in": "in", "kg": "kg", "deg": "°"}
_MEASURE_RE = re.compile(
    _FREE + r"(SR|[RMØ±+≤≥<>]|)\s?(\d{1,3})\s?"
    r"(mm|cm|µm|um|nm|bar|psi|inch|in|kg|deg|°\s?[CF]|°|%)(?!\w)",
    re.I)
_NUMBER_RE = re.compile(r"(?<![\d.,])\d+(?![\d]|[.,]\d)")
_ANY_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")


def plain_numbers(text: str) -> str:
    """Il testo con i decimali sempre scritti allo stesso modo, staccati da segni e lettere. I
    codici («72-00-01», «AB12-3»), le date e i numeri interi non cambiano."""
    if not any(ch.isdigit() for ch in text or ""):
        return text
    text = DASH_RE.sub("-", text).translate(_SIGNS)
    text = _RAISED_RE.sub(lambda m: str(unicodedata.digit(m[0])), text)
    text = _SYMBOL_FONT_RE.sub("Ø", text)
    text = _MORE_RE.sub("≥", _LESS_RE.sub("≤", text))
    text = _BARE_DECIMAL_RE.sub(r"\g<1>0\g<2>", text)
    text = _PREFIX_RE.sub(r"\1 ", text)
    text = _BY_RE.sub(r"\1 x ", text)
    text = _TOLERANCE_RE.sub(" ", text)
    return _OPEN_RANGE_RE.sub(r"\1", _RANGE_RE.sub(_split_range, text))


def _split_range(match: re.Match[str]) -> str:
    first, second = match.groups()
    if not any(mark in value for value in (first, second) for mark in ".,"):
        return match.group(0)  # due interi: può essere un codice, una data o una frazione
    # «12.5 -0.2»: il segno attaccato al secondo numero, e solo a lui, è una tolleranza.
    between = match.group(0)[len(first):len(match.group(0)) - len(second)]
    sign = "-" if between == " -" else ""
    return f"{first} {sign}{second}"


def holds_decimal(token: str, text: str) -> bool:
    """Il decimale c'è come numero intero, non come pezzo di un altro («0.5» dentro «10.5»)."""
    return re.search(rf"(?<![\d.,]){re.escape(token)}(?!\d)", text) is not None


def measures(text: str) -> dict[tuple[str, str, str], str]:
    """I numeri interi con l'unità: (segno, numero, unità) → com'è scritto."""
    text = DASH_RE.sub("-", text or "").translate(_SIGNS)
    return {(m[1].upper(), m[2], _WORD_UNITS.get(m[3].lower(), m[3])): m[0].strip()
            for m in _MEASURE_RE.finditer(text)}


def missing_measures(source: Iterable[str], other: Iterable[str]) -> list[str]:
    """Le misure di `source` che in `other` non ci sono, né con l'unità né come numero da solo
    (l'unità può stare nella testata della colonna)."""
    whole = "\n".join(other)
    known = {(number, unit) for _sign, number, unit in measures(whole)}
    alone = set(_NUMBER_RE.findall(whole))
    out: dict[str, None] = {}
    for text in source:
        for (_sign, number, unit), written in measures(text).items():
            if (number, unit) not in known and number not in alone:
                out[written] = None
    return list(out)
