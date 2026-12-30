"""Il comando `trial`: rilegge pochi documenti veri per vedere come vengono, senza toccare niente.

Un giro salta i documenti già letti, quindi non serve per provare. Qui si scelgono pochi
documenti, si leggono da capo e si scrive tutto in una cartella a parte, `prove/<numero>/`:
documenti, indice e memoria dei giri restano come sono. In `prove/<numero>/report.md` c'è il
confronto con il risultato di prima.
"""

import hashlib
import json
import logging
import os
import tempfile
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from itertools import zip_longest
from pathlib import Path
from typing import Any

from ingestion import batch
from ingestion.document_card import PARTIAL, READ, TO_CHECK, DocumentCard, card_of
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

log = logging.getLogger(__name__)

TRIALS = "prove"
DEFAULT_CAP_USD = 5.0
_STATES = {READ: "ok", TO_CHECK: "to_check", PARTIAL: "incomplete"}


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
class TrialReport:
    """Solo conteggi: nessun nome e nessun testo."""

    found: int = 0  # documenti che si possono provare
    chosen: Counter[str] = field(default_factory=Counter)  # quelli scelti, per tipo
    before: Counter[str] = field(default_factory=Counter)
    now: Counter[str] = field(default_factory=Counter)
    cost_usd: float = 0.0
    seconds: int = 0
    folder: str | None = None
    stopped: str | None = None

    def summary(self) -> dict[str, Any]:
        """Il riepilogo a schermo."""
        return {"found": self.found, "chosen": dict(self.chosen), "before": dict(self.before),
                "now": dict(self.now), "cost_usd": round(self.cost_usd, 4),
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
                  limit: int, confirmed: bool) -> TrialReport:
    """Rilegge al massimo `limit` documenti il cui nome contiene `name`; senza `confirmed` dice
    solo quali tipi sceglierebbe."""
    report, started = TrialReport(), datetime.now(UTC)
    run_id = batch.new_run_id(started)
    with tempfile.TemporaryDirectory() as scratch:
        ledger = str(Path(scratch) / f"spend_{run_id}.jsonl")
        services = factory(config, run_id, ledger)
        folder = f"{TRIALS}/{run_id}/"
        aside = TrialStore(services.store, folder)
        job = batch.Run(config, replace(services, store=aside), run_id)
        documents, complete = job.list_sources()
        if not complete:
            report.stopped = "listing_incomplete"
            return report
        plans = [plan for plan in job.plan(documents)
                 if (config.only is None or plan.document.doc_type in config.only)
                 and (not name or name.casefold() in plan.document.name.casefold())]
        job.outcomes.clear()  # nel rapporto solo i documenti della prova
        chosen = choose(plans, limit)
        report.found = len(plans)
        report.chosen.update(plan.document.doc_type.value for plan in chosen)
        if not confirmed or not chosen:
            return report
        report.folder = folder
        try:
            job.execute(chosen)
        finally:
            spent = ledger_totals(ledger)
            report.cost_usd, report.stopped = spent.usd, job.stopped
            report.seconds = round((datetime.now(UTC) - started).total_seconds())
            if os.path.isfile(ledger):
                aside.put("spesa.jsonl", Path(ledger).read_bytes())
        outcomes = [job.outcomes[key] for key in sorted(job.outcomes)]
        run = batch.RunReport(run_id=run_id, program=config.program, listing_complete=True,
                              started_at=started.isoformat(), stopped=job.stopped,
                              finished_at=datetime.now(UTC).isoformat(), outcomes=outcomes)
        aside.put("report.md", _page(run, chosen, services.store, aside, report).encode())
    return report


def _card(store: Any, plan: Any) -> DocumentCard | None:
    """La scheda del documento in quell'archivio; niente se non c'è o non si legge."""
    try:
        stored = store.get(f"{plan.folder}/{plan.name}.json")
        return None if stored is None else card_of(json.loads(stored.data))
    except Exception as exc:  # noqa: BLE001 - il confronto è un aiuto: non ferma la prova
        log.warning("trial comparison skipped error_type=%s", type(exc).__name__)
        return None


def _page(run: batch.RunReport, plans: Sequence[Any], store: Any, aside: TrialStore,
          report: TrialReport) -> str:
    """Il rapporto della prova: prima e adesso, poi che cosa guardare."""
    names = short_names(plan.document.info.key for plan in plans)
    lines = [f"# Piccola prova {PROGRAM_NAMES[run.program.value]} del {when(run.started_at)}", "",
             f"{len(plans)} documenti riletti, {report.cost_usd:.2f} $, {report.seconds} secondi. "
             "Documenti e indice in uso non sono cambiati."]
    if run.stopped is not None:
        lines += ["", f"**Fermata prima della fine:** {STOPPED.get(run.stopped, run.stopped)}."]
    lines += ["", "## Prima e adesso", "",
              "| Documento | Tipo | Prima | Adesso | Pagine da guardare |",
              "|---|---|---|---|---|"]
    for plan in sorted(plans, key=lambda p: (p.document.doc_type.value, p.document.info.key)):
        old, new = _card(store, plan), _card(aside, plan)
        report.before[_STATES[old.state] if old else "missing"] += 1
        report.now[_STATES[new.state] if new else "missing"] += 1
        lines.append(f"| {cell(names[plan.document.info.key])} | {plan.document.doc_type.value} | "
                     f"{old.state if old else 'non c\'era'} | "
                     f"{new.state if new else 'nessun risultato'} | "
                     f"{new.to_look_at if new else ''} |")
    return "\n".join([*lines, *problems_section(to_look_at(run), names)]) + "\n"
