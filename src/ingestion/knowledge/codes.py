"""Normalizzazione dei codici e nomi di file, identiche a quelle di cycle-validation-v2.

`normalize_code` è la stessa di `cycle_validation.text`: due nomi uguali qui sono uguali
anche per v2. `file_name` è la stessa di `cycle_validation.kb.documents`.
"""

import hashlib
import re
import unicodedata

_WHITESPACE = re.compile(r"\s+")
DASHES = str.maketrans(dict.fromkeys("‐‑‒–—−", "-"))
_QUOTES = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"'})
_UNSAFE = re.compile(r"[^A-Za-z0-9_.-]+")
_SAFE_NAME = re.compile(r"^[A-Za-z0-9._-]+$")


def normalize_code(value: str) -> str:
    """Forma canonica di un codice: maiuscole, senza spazi, trattini unificati."""
    folded = unicodedata.normalize("NFKC", value).translate(DASHES).translate(_QUOTES)
    return _WHITESPACE.sub("", folded).upper()


def digest(*identity: str) -> str:
    """Riceve dei testi e restituisce un'impronta breve (10 caratteri esadecimali)."""
    return hashlib.sha256(repr(identity).encode("utf-8")).hexdigest()[:10]


def file_name(label: str) -> str:
    """Nome di file sicuro per `label`; se va ripulito porta anche l'impronta dell'originale,
    così due nomi che si ripuliscono allo stesso modo non finiscono nello stesso file."""
    readable = _UNSAFE.sub("_", label).strip("_")[:80]
    if readable == label:
        return f"{label}.md"
    return f"{readable or 'x'}-{digest(label)}.md"


def is_safe_name(value: str) -> bool:
    """Nome usabile come cartella o versione: niente separatori, niente `.` o `..`."""
    return bool(_SAFE_NAME.match(value)) and value not in {".", ".."}


_RDR_ISSUE_SUFFIX = re.compile(r"^(?P<base>.+?)-(?:ISSUE)?(?P<issue>[0-9A-Z]+)$")


def sheet_key(code: str) -> str:
    """Identità di una scheda SP: senza trattini, così «X-1» e «X1» sono la stessa. Gli altri segni
    contano, come nella validazione: se qui «X/1» e «X1» fossero una scheda sola, di là una delle
    due non si troverebbe."""
    return normalize_code(code).replace("-", "")


def issue_key(issue: str | None) -> str:
    """Identità di una issue EJ200: «02» e «2» sono la stessa (si scrive come nella fonte)."""
    value = normalize_code(issue or "")
    return value.lstrip("0") or value[:1]


def catalog_key(kind: str, code: str, issue: str | None) -> tuple[str, str]:
    """Identità di una voce EJ200: codice senza issue e issue. Il numero RDR porta la issue in
    coda («…R-01»): si toglie solo se coincide con la issue della voce."""
    base, wanted = normalize_code(code), issue_key(issue)
    match = _RDR_ISSUE_SUFFIX.match(base) if kind.upper() == "RDR" and wanted else None
    if match is not None and issue_key(match["issue"]) == wanted:
        base = match["base"]
    return base, wanted
