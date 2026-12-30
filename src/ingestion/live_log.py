"""Che cosa sta facendo l'ingestion, riga per riga, mentre lavora.

Una riga per ogni documento finito (OK, AVVISO, ERRORE) e, se per un po' non finisce niente, una
riga che dice a che punto è. Solo conteggi, tipi, motivi ed errori: mai nomi né testo dei
documenti.
"""

import re
import time
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from traceback import extract_tb
from typing import TYPE_CHECKING

from ingestion.llm import ledger_totals
from ingestion.run_summary import STOPPED, problem_of

if TYPE_CHECKING:
    from ingestion.batch import DocumentOutcome, JobResult

PULSE_S = 15.0  # ogni quanto dire a che punto è, quando nessun documento finisce
_PACKAGE = Path(__file__).parent
_GOOD, _WARNING, _ERROR, _READY = "OK", "AVVISO", "ERRORE", "già pronti"


def where_it_broke(error: BaseException) -> str | None:
    """«llm.py:512 (13)»: l'ultima riga del nostro codice da cui è passato l'errore e, se c'è,
    il codice del sistema o di AWS. Mai il messaggio, che può avere testo del documento."""
    ours = [frame for frame in extract_tb(error.__traceback__)
            if _PACKAGE in Path(frame.filename).parents]
    if not ours:
        return None
    response = getattr(error, "response", None)
    code = (response.get("Error", {}).get("Code") if isinstance(response, Mapping)
            else getattr(error, "errno", None))
    known = f" ({code})" if code and re.fullmatch(r"\w{1,60}", str(code)) else ""
    return f"{Path(ours[-1].filename).name}:{ours[-1].lineno}{known}"


@dataclass
class LiveLog:
    """Il diario del giro. Senza `say` tiene solo i conti."""

    say: Callable[[str], None] | None = None
    clock: Callable[[], float] = time.monotonic
    labels: Mapping[str, str] = field(default_factory=dict)  # documento → come chiamarlo
    ledger: str | None = None  # registro della spesa, scritto anche dagli altri processi
    results: "dict[str, JobResult]" = field(default_factory=dict)  # senza il contenuto
    counts: Counter[str] = field(default_factory=Counter)
    errors: Counter[str] = field(default_factory=Counter)
    warnings: Counter[str] = field(default_factory=Counter)
    total: int = 0
    _started: float = 0.0
    _last: float = 0.0

    @property
    def pulse_s(self) -> float | None:
        """Quanto aspettare un documento prima di dire a che punto è."""
        return None if self.say is None else PULSE_S

    def start(self, total: int, workers: int) -> None:
        """Comincia il lavoro sui documenti."""
        self.total, self._started = total, self.clock()
        self._write("inizio", f"{total} documenti, {workers} insieme")

    def skip(self) -> None:
        """Un documento che non si rifà: già pronto, o uguale a un altro."""
        self.counts[_READY] += 1

    def done(self, outcome: "DocumentOutcome", result: "JobResult | None") -> None:
        """Un documento finito, bene o male."""
        parts = [self.labels.get(outcome.source, outcome.doc_type or "?")]
        if result is not None and result.pages:
            look = (f", {result.pages_to_check} da guardare" if result.pages_to_check else "")
            parts.append(f"{result.pages} pagine{look}")
        if outcome.skipped is not None:
            level, why = _WARNING, STOPPED.get(outcome.skipped, outcome.skipped)
        elif outcome.error_type or "failed" in (outcome.json, outcome.markdown):
            level, why = _ERROR, self._error(outcome, result)
        elif outcome.json != "complete" or outcome.status != "ok" or outcome.kept:
            level, why = _WARNING, problem_of(outcome)[0][0]
        else:
            level, why = _GOOD, ""
        self.counts[level] += 1
        if why:
            (self.errors if level == _ERROR else self.warnings)[why] += 1
        if result is not None:
            parts.append(f"{result.cost_usd:.4f} $, {result.seconds:.0f} s")
        self._write(f"{self._finished}/{self.total}", level, *parts, why)

    def pulse(self, working: int) -> None:
        """Nessun documento finito da un po': a che punto siamo."""
        self._write("in corso", f"finiti {self._finished}/{self.total}, {working} in lavorazione",
                    self._spent(), self._tally())

    def finish(self) -> None:
        """Il riassunto: quanti bene, quanti avvisi, quali errori."""
        self._write("fine", f"{self._finished}/{self.total} in {self.clock() - self._started:.0f} "
                            "secondi", self._spent(), self._tally())
        for level, found in ((_ERROR, self.errors), (_WARNING, self.warnings)):
            for why, count in found.most_common():
                self._write("fine", level, f"{count} volte: {why}")

    # --- interni ---

    @property
    def _finished(self) -> int:
        return sum(self.counts.values())

    @staticmethod
    def _error(outcome: "DocumentOutcome", result: "JobResult | None") -> str:
        what = outcome.error_type or problem_of(outcome)[0][0]
        place = result.error_at if result is not None else None
        kept = " (resta il risultato di prima)" if outcome.kept else ""
        return what + (f" in {place}" if place else "") + kept

    def _tally(self) -> str:
        return ", ".join(f"{name} {self.counts[name]}"
                         for name in (_GOOD, _WARNING, _ERROR, _READY)
                         if self.counts[name] or name != _READY)

    def _spent(self) -> str:
        if self.ledger is None:
            return ""
        try:
            spent = ledger_totals(self.ledger)
        except OSError:  # un altro processo lo sta usando: si dirà alla prossima riga
            return ""
        refused = f", {spent.refused} rifiutate e ripetute" if spent.refused else ""
        return f"{spent.calls} chiamate{refused}, {spent.usd:.2f} $"

    def _write(self, *parts: str) -> None:
        if self.say is not None:
            self.say(" | ".join([datetime.now().astimezone().strftime("%H:%M:%S"),
                                 *(part for part in parts if part)]))
