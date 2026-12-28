"""Le risposte già pagate di un documento rimasto a metà.

Se il modello non risponde per una pagina, al giro dopo si richiede solo quella: le altre risposte
tornano da `state/<programma>/answers/<impronta del file>.json`. Si tengono solo per un documento
in cui una chiamata è fallita; quando il documento riesce, il file si svuota.
"""

import hashlib
import json
import threading
from collections import Counter
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class _Answer:
    payload: dict[str, Any]
    pages: tuple[int, ...]


def request_key(kwargs: Mapping[str, Any]) -> str:
    """Impronta della richiesta intera: modello, domanda, schema e immagini."""
    def plain(value: Any) -> str:
        if isinstance(value, bytes):
            return hashlib.sha256(value).hexdigest()
        raise TypeError(type(value).__name__)

    text = json.dumps(kwargs, sort_keys=True, ensure_ascii=False, default=plain)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class AnswerBook:
    """Le risposte di un documento: quelle salvate prima e quelle di adesso. Le pagine si leggono
    insieme: ogni accesso è protetto."""

    def __init__(self, stored: bytes | None = None) -> None:
        self._known = _load(stored)
        self._used: dict[str, _Answer] = {}
        self._asked: Counter[str] = Counter()
        self._lock = threading.Lock()
        self.failed = False  # il modello non ha risposto almeno una volta

    def ask(self, request: str) -> tuple[str, dict[str, Any] | None]:
        """Il nome di questa domanda e, se c'è, la risposta salvata. La stessa domanda fatta due
        volte vuole due risposte: la seconda ha un altro nome."""
        with self._lock:
            self._asked[request] += 1
            name = f"{request}-{self._asked[request]}"
            found = self._known.get(name)
            return name, None if found is None else found.payload

    def keep(self, name: str, payload: dict[str, Any], pages: Collection[int]) -> None:
        """Una risposta buona, con le pagine di cui parla."""
        with self._lock:
            self._used[name] = _Answer(payload, tuple(pages))

    def dump(self, bad_pages: Collection[int]) -> bytes | None:
        """Che cosa scrivere: le risposte buone se una chiamata è fallita, meno quelle delle pagine
        non riuscite; un file vuoto se non servono più; None se non c'è niente da cambiare."""
        with self._lock:
            kept = {name: {"payload": answer.payload, "pages": list(answer.pages)}
                    for name, answer in sorted(self._used.items())
                    if not set(answer.pages) & set(bad_pages)} if self.failed else {}
            if not kept and not self._known:
                return None
            return json.dumps(kept, ensure_ascii=False).encode("utf-8")


def _load(stored: bytes | None) -> dict[str, _Answer]:
    try:
        entries = json.loads(stored) if stored else {}
        return {name: _Answer(dict(entry["payload"]), tuple(entry["pages"]))
                for name, entry in entries.items()}
    except (ValueError, TypeError, KeyError, AttributeError):
        return {}  # file rovinato: si richiede tutto
