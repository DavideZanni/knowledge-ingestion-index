"""Il comando `markdown`: riscrive i Markdown già fatti nella forma di oggi.

Serve perché un giro non rifà un documento già letto. Legge il file di partenza e il JSON già
pronto: nessuna chiamata al modello, 0 $. Non tocca JSON, note e indice.
"""

import logging
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from ingestion import batch
from ingestion.document_markdown import render_document_markdown
from ingestion.documents import load_record, markdown_artifacts, verified_assets
from ingestion.models import DocType
from ingestion.pool import WorkerPool

log = logging.getLogger(__name__)


@dataclass
class MarkdownReport:
    """Solo conteggi."""

    ready: int = 0  # documenti con un risultato fatto da questo stesso file
    written: int = 0
    same: int = 0  # già nella forma di oggi
    untouched: int = 0  # file nuovi, cambiati, doppi o senza JSON: ci pensa il giro
    failed: int = 0
    stopped: str | None = None

    def summary(self) -> dict[str, Any]:
        """Il riepilogo a schermo."""
        return dict(vars(self))


def remake(kind: DocType, name: str, data: bytes, record: bytes) -> bytes | None:
    """Il Markdown di un documento, dal file e dal suo JSON."""
    markdown = markdown_artifacts(kind, name, data, load_record(kind, record)).markdown
    if markdown is None:
        return None
    return render_document_markdown(verified_assets(markdown, lambda _: False)).encode("utf-8")


def _nothing() -> None:
    """I processi non hanno niente da preparare."""


def rewrite_markdown(config: batch.RunConfig, factory: batch.RunFactory, *,
                     confirmed: bool) -> MarkdownReport:
    """Riscrive tutti i Markdown del programma; senza `confirmed` conta i documenti e basta."""
    report = MarkdownReport()
    run_id = batch.new_run_id(datetime.now(UTC))
    services = factory(config, run_id, "")
    job = batch.Run(config, services, run_id)
    if confirmed:
        job.acquire()  # mai insieme a un giro: scrivono gli stessi file
    try:
        documents, complete = job.list_sources()
        if not complete:
            report.stopped = "listing_incomplete"
            return report
        chosen = job.plan(documents)
        with ThreadPoolExecutor(batch.NOTE_READERS) as readers:
            plans = [plan for plan, current in zip(
                chosen, readers.map(job.made_from_today, chosen), strict=True) if current]
        report.ready = len(plans)
        report.untouched = len(documents) - len(plans)
        if confirmed:
            _rewrite(plans, job, report, config)
    finally:
        if confirmed:
            job.release()
    return report


def _rewrite(plans: list[Any], job: batch.Run, report: MarkdownReport,
             config: batch.RunConfig) -> None:
    pool = WorkerPool(_nothing, (), config.workers,
                      time_limit_s=config.document_timeout.total_seconds())
    open_jobs: deque[tuple[Any, Future]] = deque()
    try:
        for plan in plans:
            if job.lock.lost:
                report.stopped = "lock_lost"
                break
            try:
                base = f"{plan.folder}/{plan.name}"
                record = job.store.get(f"{base}.json")
                if record is None:
                    report.failed += 1
                    continue
                data = job.services.source.read(
                    plan.document.info.key, version_id=plan.document.info.version_id).data
            except Exception as exc:  # noqa: BLE001 - solo il tipo; gli altri vanno avanti
                log.warning("markdown not rewritten error_type=%s", type(exc).__name__)
                report.failed += 1
                continue
            open_jobs.append((plan, pool.submit(remake, plan.document.doc_type,
                                                plan.document.name, data, record.data)))
            while len(open_jobs) >= 2 * config.workers:
                _store(*open_jobs.popleft(), job, report)
        while open_jobs:
            _store(*open_jobs.popleft(), job, report)
    finally:
        pool.close(cancel=True)


def _store(plan: Any, future: Future, job: batch.Run, report: MarkdownReport) -> None:
    key = f"{plan.folder}/{plan.name}.md"
    try:
        page = future.result()
        if page is None:
            report.failed += 1
            return
        before = job.store.get(key)
        if before is not None and before.data == page:
            report.same += 1
            return
        job.store.put(key, page)
        report.written += 1
    except Exception as exc:  # noqa: BLE001 - solo il tipo; gli altri vanno avanti
        log.warning("markdown not rewritten error_type=%s", type(exc).__name__)
        report.failed += 1
