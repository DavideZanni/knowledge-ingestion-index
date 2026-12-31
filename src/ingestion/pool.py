"""Processi separati per il giro: un documento per processo alla volta.

Un file rotto può far cadere il suo processo (memoria finita, errore dentro PDFium). Con un gruppo
unico (`ProcessPoolExecutor` con N processi) il gruppo resta rotto e fallisce tutto ciò che viene
dopo. Qui ogni posto ha il suo processo: se cade fallisce solo il documento che stava leggendo, il
processo si ricrea e gli altri documenti in coda non se ne accorgono. Un documento che supera il
tempo massimo si ferma allo stesso modo.
"""

import signal
import threading
from collections import deque
from collections.abc import Callable, Sequence
from concurrent.futures import Future, ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass
from multiprocessing import get_context
from typing import Any


class WorkerCrashed(Exception):
    """Il processo è caduto mentre lavorava il documento."""


class DocumentTimeout(Exception):
    """Il documento ha superato il tempo massimo: il suo processo è stato chiuso."""


def _start_child(initializer: Callable[..., None], initargs: tuple[Any, ...]) -> None:
    # Ctrl+C arriva a tutti: decide il processo principale, che chiude gli altri.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    initializer(*initargs)


@dataclass(frozen=True)
class _Task:
    future: Future
    function: Callable[..., Any]
    args: tuple[Any, ...]


class _Slot:
    """Un posto: il suo processo e il documento che sta leggendo."""

    def __init__(self) -> None:
        self.executor: ProcessPoolExecutor | None = None
        self.task: _Task | None = None
        self.timed_out = False
        self.timer: threading.Timer | None = None

    def kill(self) -> None:
        processes = getattr(self.executor, "_processes", None) or {}
        for process in list(processes.values()):
            process.kill()


class WorkerPool:
    """`workers` processi indipendenti con una coda sola."""

    def __init__(self, initializer: Callable[..., None], initargs: tuple[Any, ...],
                 workers: int, *, time_limit_s: float | None = None) -> None:
        self._start = (initializer, initargs)
        self._time_limit_s = time_limit_s
        # Processi nuovi e puliti: una copia (fork) di un programma con più fili può bloccarsi.
        self._context = get_context("spawn")
        self._slots: Sequence[_Slot] = tuple(_Slot() for _ in range(workers))
        self._queue: deque[_Task] = deque()
        self._lock = threading.RLock()
        self._closed = False
        # I processi caduti: Python li sta ancora chiudendo. Se qui si perde l'ultimo riferimento,
        # in alcune versioni (3.12.3, 3.13.0) la chiusura aspetta sé stessa e il giro si ferma.
        self._broken: list[ProcessPoolExecutor] = []

    def submit(self, function: Callable[..., Any], *args: Any) -> Future:
        """Mette in coda un lavoro; il risultato arriva nel Future restituito."""
        task = _Task(Future(), function, args)
        with self._lock:
            if self._closed:
                raise RuntimeError("pool closed")
            self._queue.append(task)
            self._dispatch()
        return task.future

    def close(self, cancel: bool = False) -> None:
        """Aspetta i lavori rimasti; con `cancel` li abbandona e chiude subito i processi."""
        with self._lock:
            self._closed = True
            executors = [slot.executor for slot in self._slots if slot.executor is not None]
            if cancel:
                abandoned = [*self._queue, *(s.task for s in self._slots if s.task is not None)]
                self._queue.clear()
                for slot in self._slots:
                    if slot.timer is not None:
                        slot.timer.cancel()
                    slot.kill()
                for task in abandoned:
                    task.future.cancel()
        for executor in executors:
            executor.shutdown(wait=not cancel, cancel_futures=cancel)

    # -- interni --
    def _dispatch(self) -> None:
        for slot in self._slots:
            while self._queue and slot.task is None:
                self._run(slot, self._queue.popleft())

    def _run(self, slot: _Slot, task: _Task) -> None:
        slot.task, slot.timed_out = task, False
        try:
            try:
                inner = self._executor(slot).submit(task.function, *task.args)
            except BrokenProcessPool:  # caduto da fermo: non è colpa di questo documento
                self._set_aside(slot)
                inner = self._executor(slot).submit(task.function, *task.args)
        except Exception as error:  # noqa: BLE001 - il processo non parte: il posto resta libero
            self._set_aside(slot)
            slot.task = None
            task.future.set_exception(error)
            return
        if self._time_limit_s is not None:
            slot.timer = threading.Timer(self._time_limit_s, self._expire, (slot, task))
            slot.timer.daemon = True
            slot.timer.start()
        inner.add_done_callback(lambda done: self._finished(slot, task, done))

    def _set_aside(self, slot: _Slot) -> None:
        """Il posto avrà un processo nuovo; quello caduto resta qui fino alla fine del giro."""
        if slot.executor is not None:
            self._broken.append(slot.executor)
            slot.executor = None

    def _executor(self, slot: _Slot) -> ProcessPoolExecutor:
        if slot.executor is None:
            slot.executor = ProcessPoolExecutor(
                max_workers=1, mp_context=self._context, initializer=_start_child,
                initargs=self._start)
        return slot.executor

    def _expire(self, slot: _Slot, task: _Task) -> None:
        with self._lock:
            if slot.task is task:
                slot.timed_out = True
                slot.kill()

    def _finished(self, slot: _Slot, task: _Task, inner: Future) -> None:
        with self._lock:
            if slot.timer is not None:
                slot.timer.cancel()
                slot.timer = None
            error = None if inner.cancelled() else inner.exception()
            if isinstance(error, BrokenProcessPool):
                error = DocumentTimeout() if slot.timed_out else WorkerCrashed()
                self._set_aside(slot)  # si chiude da solo: chiamarlo da qui lo bloccherebbe
            slot.task = None
            if not self._closed:
                self._dispatch()
        if inner.cancelled() or not task.future.set_running_or_notify_cancel():
            task.future.cancel()
        elif error is not None:
            task.future.set_exception(error)
        else:
            task.future.set_result(inner.result())
