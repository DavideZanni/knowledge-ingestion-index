"""Lucchetto del giro su S3: un giro solo per programma.

Il lucchetto non si cancella mai (il ruolo non può): si rilascia scrivendo `released: true`. Mentre
il giro lavora un filo lo riscrive ogni `BEAT` (segno di vita): se il giro muore senza rilasciare,
dopo `SILENT` un altro giro può prenderlo. Un lucchetto senza segno di vita viene dalla versione
prima di questa e vale 24 ore.

Ogni lucchetto ha un codice casuale: il nome del giro è al secondo, e due partenze insieme avrebbero
lo stesso. Il codice serve anche quando S3 scrive ma la risposta si perde.
"""

import json
import logging
import threading
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any, Protocol

log = logging.getLogger("ingestion.batch")

BEAT = timedelta(minutes=5)
SILENT = timedelta(minutes=30)


class RunLocked(Exception):
    """Un altro giro dello stesso programma è in corso."""


class _Object(Protocol):
    data: bytes
    etag: str


class LockStore(Protocol):
    """Le letture e scritture condizionate che servono al lucchetto."""

    def get(self, key: str) -> _Object | None:
        """Legge l'oggetto, o None se non esiste."""
        ...

    def put_if_absent(self, key: str, data: bytes) -> str | None:
        """Scrive solo se non esiste."""
        ...

    def put_if_match(self, key: str, data: bytes, etag: str) -> str | None:
        """Scrive solo se l'etag è ancora quello."""
        ...


class RunLock:
    """Prende, tiene in vita e rilascia il lucchetto di un giro."""

    def __init__(self, store: Any, key: str, run_id: str, clock: Callable[[], datetime],
                 stale: timedelta, beat: timedelta = BEAT) -> None:
        self._store: LockStore = store
        self._key = key
        self._run_id = run_id
        self._clock = clock
        self._stale = stale
        self._beat = beat
        self._token = uuid.uuid4().hex
        self._started = ""
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.lost = False  # un altro giro lo ha preso

    def acquire(self) -> None:
        """Prende il lucchetto o solleva RunLocked; poi parte il segno di vita."""
        self._started = self._clock().isoformat()
        self._take()
        self._thread = threading.Thread(target=self._keep_alive, name="run-lock", daemon=True)
        self._thread.start()

    def release(self) -> None:
        """Rilascia il lucchetto, solo se è ancora di questo giro."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=30)
        held = self._store.get(self._key)
        if held is not None and self._mine(held):
            self._store.put_if_match(self._key, self._body(released=True), held.etag)

    def still_mine(self) -> bool:
        """Rilegge il lucchetto: vero se è ancora di questo giro."""
        held = self._store.get(self._key)
        self.lost = held is None or not self._mine(held)
        return not self.lost

    # -- interni --
    def _body(self, *, released: bool = False) -> bytes:
        body = {"run_id": self._run_id, "token": self._token, "started_at": self._started,
                "beat_at": self._clock().isoformat()}
        return json.dumps({**body, "released": True} if released else body).encode()

    def _mine(self, held: _Object) -> bool:
        return _loaded(held).get("token") == self._token

    def _take(self) -> None:
        if self._written(lambda: self._store.put_if_absent(self._key, self._body())):
            return
        held = self._store.get(self._key)
        if held is None:  # tolto a mano nel frattempo
            if self._written(lambda: self._store.put_if_absent(self._key, self._body())):
                return
            raise RunLocked
        free, abandoned = self._free(held)
        if not free:
            raise RunLocked
        # Rilasciato, o di un giro morto: si prende solo se nessuno è arrivato prima.
        if not self._written(
                lambda: self._store.put_if_match(self._key, self._body(), held.etag)):
            raise RunLocked
        if abandoned:
            log.warning("stale run lock taken over run_id=%s", self._run_id)

    def _written(self, write: Callable[[], str | None]) -> bool:
        """Vero se la scrittura è riuscita, anche quando la risposta di S3 si è persa."""
        failure: Exception | None = None
        try:
            if write() is not None:
                return True
        except Exception as exc:  # noqa: BLE001 - si guarda che cosa c'è scritto davvero
            failure = exc
        held = self._store.get(self._key)
        if held is not None and self._mine(held):
            return True
        if failure is not None:
            raise failure
        return False

    def _free(self, held: _Object) -> tuple[bool, bool]:
        """(si può prendere, era di un giro morto)."""
        lock = _loaded(held)
        if lock.get("released") is True:
            return True, False
        try:
            limit = SILENT if "beat_at" in lock else self._stale
            seen = datetime.fromisoformat(lock.get("beat_at") or lock["started_at"])
            return self._clock() - seen >= limit, True
        except (ValueError, KeyError, TypeError):
            return True, True  # illeggibile: vale come abbandonato

    def _keep_alive(self) -> None:
        while not self._stop.wait(self._beat.total_seconds()):
            try:
                held = self._store.get(self._key)
                if held is None or not self._mine(held):
                    self.lost = True
                    log.error("run lock lost run_id=%s", self._run_id)
                    return
                self._store.put_if_match(self._key, self._body(), held.etag)
            except Exception as exc:  # noqa: BLE001 - si riprova al prossimo segno
                log.warning("run lock beat failed error_type=%s", type(exc).__name__)


def _loaded(held: _Object) -> dict[str, Any]:
    try:
        loaded = json.loads(held.data)
    except ValueError:
        return {}
    return loaded if isinstance(loaded, dict) else {}
