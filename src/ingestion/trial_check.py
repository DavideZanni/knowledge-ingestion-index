"""Chi ha ragione nei numeri diversi da prima, senza che li guardi una persona.

`trial_numbers` trova i numeri diversi nelle pagine buone che sono solo immagine. Qui ogni numero si
nasconde nella sua riga e due modelli diversi, che non sanno che cosa era stato letto, dicono che
cosa c'è sul foglio ingrandito. Se dicono lo stesso è deciso; se no il numero resta da guardare.
Documenti, risultati e indice non cambiano: si scrivono solo due elenchi nella cartella della
prova, e a schermo vanno solo i conteggi.
"""

import logging
import tempfile
import threading
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ingestion import batch
from ingestion.documents import closer_look
from ingestion.extractors.repair_doubts import CloserLook, GapAnswer, same_value
from ingestion.llm import MODEL_FAILURES, ledger_totals
from ingestion.readers.pdf import PageReadError, PdfReader, UnreadableDocument
from ingestion.trial_numbers import (
    CHECKED,
    REPORT,
    Compared,
    Difference,
    compared,
    last_trial,
    report,
)
from ingestion.verify.page_numbers import page_lines

log = logging.getLogger(__name__)

DEFAULT_CAP_USD = 2.0
_WORDS = {"now": "giusto adesso", "before": "giusto prima, sbagliato o perso adesso",
          "both": "sul foglio ci sono tutti e due, adesso ne manca uno",
          "neither": "sul foglio non c'è nessuno dei due", "unsure": "non deciso"}


@dataclass
class CheckReport:
    """Solo conteggi: nessun nome e nessun numero letto."""

    folder: str | None = None
    pages: int = 0
    numbers: int = 0      # i numeri diversi da controllare
    heading: int = 0      # quelli della testata, che non si controllano
    read: int = 0         # tutti i numeri delle pagine confrontate
    kinds: dict[str, dict[str, int]] = field(default_factory=dict)  # tipo → esito → quanti
    calls: int = 0
    cost_usd: float = 0.0
    failed: int = 0       # pagine che non si sono potute guardare


def _said(answers: tuple[GapAnswer | None, GapAnswer | None], value: str) -> bool | None:
    """Il valore è sul foglio in quel posto? None se i due modelli non dicono lo stesso."""
    one, two = answers
    if one is None or two is None:
        return None
    if one.value is None and two.value is None:
        return False
    return same_value(two.value, value) if same_value(one.value, two.value) else None


def verdict(found: Difference, answers: Mapping[str, tuple[GapAnswer | None, GapAnswer | None]]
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


def _page(document: Compared, number: int, found: Sequence[Difference], look: CloserLook
          ) -> list[str]:
    """Gli esiti dei numeri diversi di una pagina."""
    lines = {"now": page_lines(document.new, number), "before": page_lines(document.old, number)}
    asked = [(at, which, value) for at, difference in enumerate(found)
             for which, value in (("now", difference.now), ("before", difference.before))
             if value is not None]
    said = look.read_hidden(number, [(value, lines[which], which == "now")
                                     for _at, which, value in asked])
    answers: list[dict[str, tuple[GapAnswer | None, GapAnswer | None]]] = [{} for _ in found]
    for (at, which, _value), pair in zip(asked, said, strict=True):
        answers[at][which] = pair
    return [verdict(difference, given) for difference, given in zip(found, answers, strict=True)]


def check_numbers(config: batch.RunConfig, factory: batch.RunFactory, *,
                  confirmed: bool) -> CheckReport:
    """Controlla i numeri diversi dell'ultima prova; senza `confirmed` dice solo quanti sono."""
    done = CheckReport()
    with tempfile.TemporaryDirectory() as scratch:
        ledger = str(Path(scratch) / "spend_numbers.jsonl")
        services = factory(config, "numbers", ledger)
        done.folder = last_trial(services.store)
        if done.folder is None:
            return done
        documents, counts = compared(services.store, done.folder)
        done.heading = sum(count.heading for count in counts.values())
        done.read = sum(count.numbers for count in counts.values())
        work = [(document, number, [d for d in document.found if d.page == number])
                for document in documents
                for number in sorted({d.page for d in document.found})]
        done.pages, done.numbers = len(work), sum(len(found) for _d, _n, found in work)
        if not confirmed or not work:
            return done
        backend = services.backend_factory()
        if backend is None:
            raise batch.RunConfigError("no model")
        pdfs = _Pdfs(services.source)

        def one(item: tuple[Compared, int, list[Difference]]) -> list[str] | None:
            document, number, found = item
            look = closer_look(backend, pdfs.of(document))
            if look is None:
                raise batch.RunConfigError("two different models are needed")
            try:
                return _page(document, number, found, look)
            except (*MODEL_FAILURES, PageReadError, UnreadableDocument) as exc:
                log.warning("numbers check page failed error_type=%s", type(exc).__name__)
                return None

        try:
            with ThreadPoolExecutor(max(1, config.workers)) as pool:
                esits = list(pool.map(one, work))
        finally:
            pdfs.close()
            spent = ledger_totals(ledger)
            done.calls, done.cost_usd = spent.calls, round(spent.usd, 4)
        rows: list[tuple[str, Difference, str]] = []
        for (document, _number, found), outcomes in zip(work, esits, strict=True):
            done.failed += outcomes is None
            for difference, outcome in zip(found, outcomes or ["unsure"] * len(found),
                                           strict=True):
                kind = done.kinds.setdefault(document.kind, dict.fromkeys(_WORDS, 0))
                kind[outcome] += 1
                rows.append((document.name, difference, outcome))
        _write(services.store, done.folder, rows)
    return done


def _write(store: Any, folder: str, rows: Sequence[tuple[str, Difference, str]]) -> None:
    """`numeri-diversi.md` tiene solo quelli da guardare; gli altri sono in un elenco a parte."""
    decided = ["# Numeri controllati da due modelli", "",
               "Ogni numero era nascosto: i due modelli hanno detto che cosa c'è sul foglio."]
    for outcome, words in _WORDS.items():
        some = [(name, found) for name, found, given in rows if given == outcome]
        if some:
            table = report(some, "").splitlines()
            decided += ["", f"## {words.capitalize()} ({len(some)})", "",
                        *table[next(n for n, line in enumerate(table) if line.startswith("|")):]]
    store.put(folder + CHECKED, ("\n".join(decided) + "\n").encode())
    left = [(name, found) for name, found, outcome in rows if outcome != "now"]
    store.put(folder + REPORT, report(
        left, f"{len(rows)} numeri diversi controllati da due modelli, {len(left)} da "
        "guardare.").encode())


class _Pdfs:
    """I PDF aperti una volta sola. PDFium lavora per una pagina alla volta, di qualunque PDF."""

    def __init__(self, source: Any) -> None:
        self._source, self._open = source, dict[str, Any]()
        self._busy = threading.Lock()

    def of(self, document: Compared) -> Callable[..., Any]:
        """Chi disegna le pagine di quel documento."""
        key = document.new["document"]["source"]["key"]

        def draw(what: str, *args: Any) -> Any:
            with self._busy:
                if key not in self._open:
                    self._open[key] = PdfReader().open(self._source.read(key).data)
                return getattr(self._open[key], what)(*args)

        return draw

    def close(self) -> None:
        """Chiude tutto."""
        for session in self._open.values():
            session.close()
