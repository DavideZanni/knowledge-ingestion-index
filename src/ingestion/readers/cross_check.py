"""Controllo incrociato di codici e numeri tra testo PDFium e pdfplumber (spec I02 §3.4, 03 §4.1 D).

Il risultato è solo informativo (DI02-8): non cambia l'esito della pagina.
"""

import re
from collections import Counter

from ingestion.models import BBox, Contract, TableCell, TextLine

_DASH = "\\-\u2010-\u2015\u2212"  # ASCII hyphen, U+2010..U+2015, minus sign
_TOKEN_RE = re.compile(
    rf"(?<![\w.,{_DASH}])"
    rf"(?:\d{{2}}(?:[{_DASH}]\d{{2,3}}){{2,4}}"  # task codes 99-99-99, 99-99-99-999-999
    r"|[A-Z]{1,6}\d[A-Z0-9]*"                      # alphanumeric codes with a digit
    r"|\d+[.,]\d+)"                                # decimals
    rf"(?![\w{_DASH}])"
)
_DASH_RE = re.compile(r"[‐-―−]")
_SPACE_RE = re.compile(r"[  ]")
MIN_TOKENS = 5  # sotto questa soglia la quota di accordo è rumore (ricognizione D-26)


class PageCrossCheck(Contract):
    """Risultato del confronto tra testo nativo e lettura di una pagina."""

    page_number: int
    tokens_pdfium: int
    agreement: float
    missing_in_pdfplumber: list[str]
    only_in_pdfplumber: list[str]
    suspect_tables: list[int]
    significant: bool


def extract_tokens(text: str) -> list[str]:
    """Estrae dal testo i token da confrontare; restituisce la lista (vuota se non c'è testo)."""
    return [m.group(0) for m in _TOKEN_RE.finditer(text or "")]


def normalize_token(token: str) -> str:
    """Forma usata solo per il confronto; i token restituiti restano quelli originali."""
    return _SPACE_RE.sub("", _DASH_RE.sub("-", token))


def _unmatched(tokens: list[str], other: list[str]) -> list[str]:
    available = Counter(normalize_token(t) for t in other)
    out = []
    for t in tokens:
        key = normalize_token(t)
        if available[key] > 0:
            available[key] -= 1
        else:
            out.append(t)
    return out


def _squeezed(lines: list[TextLine]) -> str:
    return "".join(normalize_token(line.text).replace(" ", "") for line in lines)


def _count_in(squeezed: str, key: str) -> int:
    """Occorrenze di `key` nel testo senza spazi: i codici con lettere possono avere un prefisso
    o un suffisso attaccato (confine di cella), i numeri e i codici-task solo confini netti."""
    if any(c.isalpha() for c in key):
        return squeezed.count(key)
    return len(re.findall(rf"(?<![\d.,\-]){re.escape(key)}(?![\d.,\-])", squeezed))


def _glued(key: str, other_keys: set[str]) -> bool:
    """Codice con lettere incollato a una parola dall'altra fonte (`WS11` + `SALDATURA`)."""
    return any(len(k) >= 3 and k in key and key.replace(k, "", 1).isalpha() for k in other_keys)


def _rescue(tokens: list[str], unmatched: list[str], other_tokens: list[str],
            squeezed: str) -> list[str]:
    """Toglie da `unmatched` i token i cui caratteri compaiono contigui nell'altra fonte
    (parole spezzate o incollate: pagine ruotate, celle adiacenti)."""
    exact = Counter(map(normalize_token, tokens)) - Counter(map(normalize_token, unmatched))
    other_keys = {normalize_token(t) for t in other_tokens if any(c.isalpha() for c in t)}
    spare: dict[str, int] = {}
    out = []
    for t in unmatched:
        key = normalize_token(t)
        if key not in spare:
            spare[key] = _count_in(squeezed, key) - exact[key]
        if spare[key] > 0:
            spare[key] -= 1
        elif not (any(c.isalpha() for c in key) and _glued(key, other_keys)):
            out.append(t)
    return out


def _inside(line: TextLine, box: BBox) -> bool:
    if line.bbox is None:
        return False
    cx, cy = (line.bbox.x0 + line.bbox.x1) / 2, (line.bbox.top + line.bbox.bottom) / 2
    return box.x0 <= cx <= box.x1 and box.top <= cy <= box.bottom


def cross_check(page_number: int, pdfium_lines: list[TextLine], plumber_words: list[TextLine],
                cells: list[TableCell], table_boxes: list[BBox],
                plumber_flow: list[TextLine] | None = None) -> PageCrossCheck:
    """`plumber_flow`: le stesse parole in ordine di flusso del contenuto, per i codici che
    l'ordinamento per altezza di pdfplumber spezza su righe sovrapposte."""
    pdfium = [t for line in pdfium_lines for t in extract_tokens(line.text)]
    plumber = [t for w in plumber_words for t in extract_tokens(w.text)]
    plumber_text = _squeezed(plumber_words) + "|" + _squeezed(plumber_flow or [])
    missing = _rescue(pdfium, _unmatched(pdfium, plumber), plumber, plumber_text)
    only = _rescue(plumber, _unmatched(plumber, pdfium), pdfium, _squeezed(pdfium_lines))
    suspect = []
    for i, box in enumerate(table_boxes):
        in_table = [t for line in pdfium_lines if _inside(line, box)
                    for t in extract_tokens(line.text)]
        in_cells = [t for c in cells if c.table_index == i for t in extract_tokens(c.text)]
        if _unmatched(in_table, in_cells):
            suspect.append(i)
    return PageCrossCheck(
        page_number=page_number,
        tokens_pdfium=len(pdfium),
        agreement=(len(pdfium) - len(missing)) / len(pdfium) if pdfium else 1.0,
        missing_in_pdfplumber=missing,
        only_in_pdfplumber=only,
        suspect_tables=suspect,
        significant=len(pdfium) >= MIN_TOKENS,
    )
