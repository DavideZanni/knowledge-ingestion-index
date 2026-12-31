"""Un processo che cade, o che supera il tempo massimo, non deve fermare il giro (MI-13)."""

import gc
import os
import threading
import time
import weakref
from concurrent.futures.process import BrokenProcessPool
from types import SimpleNamespace
from typing import Any

from ingestion.pool import DocumentTimeout, WorkerCrashed, WorkerPool

TOO_LONG_S = 25


def _nothing() -> None:
    """L'avvio del processo: qui non serve niente."""


def _work(what: str) -> str:
    if what == "cade":
        os._exit(1)
    if what == "lento":
        time.sleep(60)
    return what


def _errors(jobs: list[str], time_limit_s: float | None = None) -> list[Any]:
    """Il risultato o il tipo d'errore di ogni lavoro; se il giro si blocca il test fallisce."""
    got: list[Any] = []

    def run() -> None:
        pool = WorkerPool(_nothing, (), 2, time_limit_s=time_limit_s)
        for future in [pool.submit(_work, job) for job in jobs]:
            error = future.exception()
            got.append(future.result() if error is None else type(error))
        pool.close()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(TOO_LONG_S)
    assert not thread.is_alive(), "il giro si è bloccato"
    return got


def test_un_processo_che_cade_non_ferma_gli_altri() -> None:
    assert _errors(["a", "cade", "b", "cade", "c"]) == [
        "a", WorkerCrashed, "b", WorkerCrashed, "c"]


def test_il_tempo_massimo_non_ferma_gli_altri() -> None:
    assert _errors(["lento", "a", "b"], time_limit_s=3) == [DocumentTimeout, "a", "b"]


class _Executor:
    """Un gruppo di processi finto."""


def test_il_gruppo_rotto_resta_vivo_mentre_python_lo_chiude() -> None:
    # È la causa del blocco: se qui muore l'ultimo riferimento, la chiusura aspetta sé stessa.
    pool = WorkerPool(_nothing, (), 1)
    slot = pool._slots[0]
    executor = _Executor()
    slot.executor = executor  # type: ignore[assignment]
    alive = weakref.ref(executor)
    del executor
    task = SimpleNamespace(future=SimpleNamespace(
        set_running_or_notify_cancel=lambda: True, set_exception=lambda error: None))
    inner = SimpleNamespace(cancelled=lambda: False, exception=lambda: BrokenProcessPool())
    pool._finished(slot, task, inner)  # type: ignore[arg-type]
    gc.collect()
    assert slot.executor is None
    assert alive() is not None
