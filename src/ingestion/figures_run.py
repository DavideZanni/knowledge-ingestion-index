"""Il comando `figures`: legge disegni e foto di pochi documenti scelti, quando lo lancia una
persona. Non tocca né i risultati dei giri né l'indice: scrive solo `<nome>.disegni.md`."""

import hashlib
import json
import logging
import os
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ingestion import batch, figures
from ingestion.llm import ledger_totals

log = logging.getLogger(__name__)


@dataclass
class FiguresReport:
    """Solo conteggi: nessun testo e nessun nome di documento."""

    waiting: int = 0  # documenti ancora da leggere, prima di cominciare
    documents: int = 0
    pages: int = 0
    failed: int = 0  # documenti o pagine non letti
    dimensions: Counter[str] = field(default_factory=Counter)
    photos: int = 0
    cost_usd: float = 0.0
    stopped: str | None = None

    def summary(self) -> dict[str, Any]:
        """Il riepilogo a schermo."""
        return {"waiting": self.waiting, "documents": self.documents, "pages": self.pages,
                "failed": self.failed, "confirmed": self.dimensions[figures.CONFIRMED],
                "to_check": self.dimensions[figures.TO_CHECK], "photos": self.photos,
                "cost_usd": round(self.cost_usd, 4), "stopped": self.stopped}


def _mark(plan: Any, config: batch.RunConfig) -> str:
    """La prima riga del file: stesso PDF, stessa domanda e stessi modelli = già fatto."""
    made = f"{plan.document.info.etag} {config.model_id} {config.cross_model_id}"
    return (f"<!-- {figures.PROMPT_VERSION} "
            f"{hashlib.sha256(made.encode()).hexdigest()[:16]} -->")


def read_figures(config: batch.RunConfig, factory: batch.RunFactory, *, name: str | None,
                 limit: int, confirmed: bool) -> FiguresReport:
    """Legge al massimo `limit` documenti (RN, RI e RDR) il cui nome contiene `name`."""
    report = FiguresReport()
    run_id = batch.new_run_id(datetime.now(UTC))
    with tempfile.TemporaryDirectory() as scratch:
        ledger = str(Path(scratch) / f"spend_{run_id}.jsonl")
        services = factory(config, run_id, ledger)
        job = batch.Run(config, services, run_id)
        documents, complete = job.list_sources()
        if not complete:
            report.stopped = "listing_incomplete"
            return report
        kinds = figures.FIGURE_KINDS & (config.only or figures.FIGURE_KINDS)
        todo = []
        for plan in job.plan(documents):
            if plan.document.doc_type not in kinds or (
                    name and name.casefold() not in plan.document.name.casefold()):
                continue
            done = services.store.get(f"{plan.folder}/{plan.name}{figures.SUFFIX}")
            if done is None or done.data.partition(b"\n")[0] != _mark(plan, config).encode():
                todo.append(plan)
        report.waiting = len(todo)
        backend = services.backend_factory() if confirmed and todo else None
        try:
            for plan in todo[:limit] if backend is not None else ():
                if not _one(plan, _mark(plan, config), services, backend, report):
                    break
        finally:
            report.cost_usd = ledger_totals(ledger).usd
            if os.path.isfile(ledger):
                services.store.put(f"state/{config.program.value}/spend/figures-{run_id}.jsonl",
                                   Path(ledger).read_bytes())
    return report


def _already_read(plan: Any, store: batch.OutputStore) -> dict[str, str] | None:
    """Le pagine trascritte dall'ultimo giro, solo se vengono da questo stesso PDF."""
    note, record = (store.get(f"{plan.folder}/{plan.name}{end}") for end in (".source.json",
                                                                             ".json"))
    if note is None or record is None:
        return None
    if json.loads(note.data).get("etag") != plan.document.info.etag:
        return None
    return json.loads(record.data)["extraction"].get("page_markdown")


def _one(plan: Any, mark: str, services: batch.RunServices, backend: Any,
         report: FiguresReport) -> bool:
    """Un documento; False se non ha senso andare avanti (soldi finiti, modello fermo)."""
    base = f"{plan.folder}/{plan.name}"
    try:
        data = services.source.read(plan.document.info.key).data
        pages = figures.read_document(data, _already_read(plan, services.store), backend)
    except Exception as exc:  # noqa: BLE001 - un file rotto non ferma gli altri; solo il tipo
        log.warning("figures not read error_type=%s", type(exc).__name__)
        report.failed += 1
        return True
    if getattr(backend.client, "cap_reached", False) or getattr(
            backend.cross_client, "cap_reached", False):
        report.stopped = "cost_cap"
        return False
    failed = [page for page in pages if page.failed]
    report.failed += len(failed)
    if pages and len(failed) == len(pages):
        report.stopped = failed[0].failed  # niente da scrivere: il modello non risponde
        return False
    # Con una pagina non letta il segno manca: la prossima volta il documento si rifà.
    text = figures.render(plan.name, "<!-- incompleto -->" if failed else mark, pages)
    services.store.put(f"{base}{figures.SUFFIX}", text.encode("utf-8"))
    report.documents += 1
    report.pages += len(pages) - len(failed)
    for page in pages:
        report.dimensions.update(page.states())
        report.photos += sum(figure.kind == "photo" for figure, _states in page.figures)
    return True
