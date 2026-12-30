"""Il comando `trial`: rilegge pochi documenti veri per vedere come vengono, senza toccare niente.

Un giro salta i documenti già letti, quindi non serve per provare. Qui si scelgono pochi
documenti, si leggono da capo e si scrive tutto in una cartella a parte, `prove/<numero>/`:
documenti, indice e memoria dei giri restano come sono. In `prove/<numero>/report.md` c'è il
confronto con il risultato di prima: gli stati, e quanti numeri del Markdown di prima ci sono
ancora. Così si vede anche se un altro modello legge altrettanto bene. In `numeri.json` ci sono gli
stessi conteggi, senza nomi, per i grafici.
"""

import hashlib
import json
import logging
import os
import re
import tempfile
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from itertools import zip_longest
from pathlib import Path
from typing import Any

from ingestion import batch
from ingestion.document_card import PARTIAL, READ, TO_CHECK, DocumentCard, card_of
from ingestion.live_log import LiveLog
from ingestion.llm import ledger_totals
from ingestion.publish.snapshot import Listing, StoredObject
from ingestion.run_summary import (
    PROGRAM_NAMES,
    STOPPED,
    cell,
    problems_section,
    short_names,
    to_look_at,
    when,
)
from ingestion.verify.numbers import plain_numbers

log = logging.getLogger(__name__)

TRIALS = "prove"
DEFAULT_CAP_USD = 5.0
_STATES = {READ: "ok", TO_CHECK: "to_check", PARTIAL: "incomplete"}
_SAME_FILE = "duplicate"  # lo stesso file di un altro documento della prova: si legge una volta
_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")


@dataclass(frozen=True)
class TrialStore:
    """L'archivio visto dalla prova: tutto quello che legge e scrive sta nella sua cartella."""

    store: batch.OutputStore
    folder: str

    def get(self, key: str) -> StoredObject | None:
        """Legge un file della prova."""
        return self.store.get(self.folder + key)

    def put(self, key: str, data: bytes) -> str:
        """Scrive un file della prova."""
        return self.store.put(self.folder + key, data)

    def put_if_absent(self, key: str, data: bytes) -> str | None:
        """Scrive un file della prova, solo se non c'è."""
        return self.store.put_if_absent(self.folder + key, data)

    def put_if_match(self, key: str, data: bytes, etag: str) -> str | None:
        """Scrive un file della prova, solo se non è cambiato."""
        return self.store.put_if_match(self.folder + key, data, etag)

    def list(self, prefix: str) -> Listing:
        """Elenca i file della prova, con i nomi che hanno in un giro."""
        found = self.store.list(self.folder + prefix)
        return replace(found, keys=[key.removeprefix(self.folder) for key in found.keys])


@dataclass
class KindCount:
    """I conteggi di un tipo di documento."""

    found: int = 0  # quelli che si possono provare
    documents: int = 0  # quelli scelti
    cost_usd: float = 0.0
    pages: int = 0  # quelle del risultato di prima
    ok_before: int = 0
    ok_now: int = 0
    numbers: int = 0  # numeri diversi nei Markdown di prima, documento per documento
    kept: int = 0  # quelli che ci sono anche adesso
    added: int = 0  # numeri di adesso che prima non c'erano


@dataclass
class TrialReport:
    """Solo conteggi: nessun nome e nessun testo."""

    found: int = 0  # documenti che si possono provare
    chosen: Counter[str] = field(default_factory=Counter)  # quelli scelti, per tipo
    before: Counter[str] = field(default_factory=Counter)
    now: Counter[str] = field(default_factory=Counter)
    kinds: defaultdict[str, KindCount] = field(default_factory=lambda: defaultdict(KindCount))
    calls: int = 0  # chiamate al modello
    refused: int = 0  # quelle rifiutate e non pagate, di solito per «troppe richieste»
    cost_usd: float = 0.0
    seconds: int = 0
    folder: str | None = None
    stopped: str | None = None
    documents: list[dict[str, Any]] = field(default_factory=list)  # una riga l'uno, senza nomi

    def summary(self) -> dict[str, Any]:
        """Il riepilogo a schermo."""
        return {"found": self.found, "chosen": dict(self.chosen), "before": dict(self.before),
                "now": dict(self.now),
                "kinds": {kind: asdict(count) for kind, count in self.kinds.items()},
                "calls": self.calls, "refused": self.refused, "cost_usd": round(self.cost_usd, 4),
                "seconds": self.seconds, "folder": self.folder, "stopped": self.stopped}


def choose(plans: Sequence[Any], limit: int) -> list[Any]:
    """Un po' per tipo e senza preferenze, ma sempre gli stessi: due prove si confrontano."""
    kinds: defaultdict[str, list[Any]] = defaultdict(list)
    for plan in sorted(plans, key=lambda p: hashlib.sha256(
            p.document.info.key.encode()).hexdigest()):
        kinds[plan.document.doc_type.value].append(plan)
    turns = zip_longest(*(kinds[kind] for kind in sorted(kinds)))
    return [plan for turn in turns for plan in turn if plan is not None][:limit]


def try_documents(config: batch.RunConfig, factory: batch.RunFactory, *, name: str | None,
                  limit: int, confirmed: bool, live: LiveLog | None = None) -> TrialReport:
    """Rilegge al massimo `limit` documenti il cui nome contiene `name`; senza `confirmed` dice
    solo quali tipi sceglierebbe. `live` racconta il lavoro mentre va."""
    report, started = TrialReport(), datetime.now(UTC)
    run_id = batch.new_run_id(started)
    with tempfile.TemporaryDirectory() as scratch:
        ledger = str(Path(scratch) / f"spend_{run_id}.jsonl")
        services = factory(config, run_id, ledger)
        folder = f"{TRIALS}/{run_id}/"
        aside = TrialStore(services.store, folder)
        job = batch.Run(config, replace(services, store=aside), run_id, live)
        documents, complete = job.list_sources()
        if not complete:
            report.stopped = "listing_incomplete"
            return report
        plans: list[Any] = [
            plan for plan in job.plan(documents)
            if (config.only is None or plan.document.doc_type in config.only)
            and (not name or name.casefold() in plan.document.name.casefold())]
        job.outcomes.clear()  # nel rapporto solo i documenti della prova
        chosen = sorted(choose(plans, limit),
                        key=lambda p: (p.document.doc_type.value, p.document.info.key))
        job.live.ledger = ledger
        job.live.labels = {plan.document.info.key: f"{plan.document.doc_type.value} n. {number}"
                           for number, plan in enumerate(chosen, start=1)}
        report.found = len(plans)
        report.chosen.update(plan.document.doc_type.value for plan in chosen)
        for plan in plans:
            report.kinds[plan.document.doc_type.value].found += 1
        for plan in chosen:
            card, count = _card(services.store, plan), report.kinds[plan.document.doc_type.value]
            count.documents += 1
            count.pages += (card.pages or 0) if card else 0
        if not confirmed or not chosen:
            return report
        report.folder = folder
        try:
            job.execute(chosen)
        finally:
            spent = ledger_totals(ledger)
            report.cost_usd, report.calls, report.stopped = spent.usd, spent.calls, job.stopped
            report.seconds = round((datetime.now(UTC) - started).total_seconds())
            report.refused = spent.refused
            if os.path.isfile(ledger):
                aside.put("spesa.jsonl", Path(ledger).read_bytes())
        outcomes = [job.outcomes[key] for key in sorted(job.outcomes)]
        run = batch.RunReport(run_id=run_id, program=config.program, listing_complete=True,
                              started_at=started.isoformat(), stopped=job.stopped,
                              finished_at=datetime.now(UTC).isoformat(), outcomes=outcomes)
        aside.put("report.md", _page(run, chosen, services.store, aside, report,
                                     job.live).encode())
        aside.put("numeri.json", json.dumps(
            {**report.summary(), "started_at": run.started_at, "model": config.model_id,
             "documents": report.documents}, ensure_ascii=False, indent=2).encode())
    return report


def _card(store: Any, plan: Any) -> DocumentCard | None:
    """La scheda del documento in quell'archivio; niente se non c'è o non si legge."""
    try:
        stored = store.get(f"{plan.folder}/{plan.name}.json")
        return None if stored is None else card_of(json.loads(stored.data))
    except Exception as exc:  # noqa: BLE001 - il confronto è un aiuto: non ferma la prova
        log.warning("trial comparison skipped error_type=%s", type(exc).__name__)
        return None


def _numbers(store: Any, plan: Any) -> set[str] | None:
    """I numeri scritti nel Markdown del documento; niente se non c'è o non si legge."""
    try:
        stored = store.get(f"{plan.folder}/{plan.name}.md")
        return None if stored is None else set(
            _NUMBER_RE.findall(plain_numbers(stored.data.decode("utf-8"))))
    except Exception as exc:  # noqa: BLE001 - il confronto è un aiuto: non ferma la prova
        log.warning("trial comparison skipped error_type=%s", type(exc).__name__)
        return None


def _page(run: batch.RunReport, plans: Sequence[Any], store: Any, aside: TrialStore,
          report: TrialReport, live: LiveLog) -> str:
    """Il rapporto della prova: prima e adesso, poi che cosa guardare."""
    names = short_names(plan.document.info.key for plan in plans)
    lines = [f"# Piccola prova {PROGRAM_NAMES[run.program.value]} del {when(run.started_at)}", "",
             f"{len(plans)} documenti riletti, {report.cost_usd:.2f} $, {report.seconds} secondi. "
             "Documenti e indice in uso non sono cambiati."]
    if run.stopped is not None:
        lines += ["", f"**Fermata prima della fine:** {STOPPED.get(run.stopped, run.stopped)}."]
    lines += ["", "## Prima e adesso", "",
              "| N. | Documento | Tipo | Prima | Adesso | Numeri di prima ritrovati | "
              "Numeri nuovi | Costo ($) | Pagine da guardare |",
              "|--:|---|---|---|---|---|---|---|---|"]
    outcomes = {outcome.source: outcome for outcome in run.outcomes}
    costs = {source: outcome.cost_usd for source, outcome in outcomes.items()}
    for number, plan in enumerate(plans, start=1):
        old, new = _card(store, plan), _card(aside, plan)
        outcome = outcomes.get(plan.document.info.key)
        result = live.results.get(plan.document.info.key)
        same = new is None and outcome is not None and outcome.duplicate_of is not None
        before = _STATES[old.state] if old else "missing"
        now = _STATES[new.state] if new else _SAME_FILE if same else "missing"
        report.before[before] += 1
        report.now[now] += 1
        count = report.kinds[plan.document.doc_type.value]
        cost = costs.get(plan.document.info.key, 0.0)
        count.cost_usd = round(count.cost_usd + cost, 6)
        count.ok_before += old is not None and old.state == READ
        count.ok_now += new is not None and new.state == READ
        had, has = _numbers(store, plan), _numbers(aside, plan)
        found = added = ""
        report.documents.append({
            "number": number, "kind": plan.document.doc_type.value, "before": before, "now": now,
            "pages": old.pages if old else None,
            "to_look_at_before": len(old.not_read + old.doubtful) if old else None,
            "to_look_at_now": len(new.not_read + new.doubtful) if new else None,
            "numbers": len(had) if had is not None and has is not None else None,
            "kept": len(had & has) if had is not None and has is not None else None,
            "cost_usd": cost, "seconds": result.seconds if result else None,
            "error_type": outcome.error_type if outcome else None,
            "error_at": result.error_at if result else None})
        if had is not None and has is not None:
            count.numbers += len(had)
            count.kept += len(had & has)
            count.added += len(has - had)
            found, added = f"{len(had & has)} su {len(had)}", str(len(has - had))
        state = new.state if new else "uguale a un altro" if same else "nessun risultato"
        values = (number, cell(names[plan.document.info.key]), plan.document.doc_type.value,
                  old.state if old else "non c'era", state, found, added, f"{cost:.4f}",
                  new.to_look_at if new else "")
        lines.append("| " + " | ".join(str(value) for value in values) + " |")
    return "\n".join([*lines, *problems_section(to_look_at(run), names)]) + "\n"
