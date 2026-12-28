"""Night run of the big EJ200 ingestion (D-146): what the `run` adds when the guardian
(`notte.py`) starts it. Everything here is off unless `INGESTION_NIGHT_DIR` is set, so the day
run does not change.

- progress file `<dir>/progresso.json` (atomic write: temporary file and rename), counts only:
  documents done, failed and skipped per type, cost so far, the documents in progress with an
  internal id (hash of the key, never the name), since when and at which attempt;
- SIGTERM behaves like SIGINT (Interrupt): the lock is released, nothing is published and the
  next run resumes from the documents without a note;
- a night spend cap (default 120 USD) checked before each document; the 300 USD cap stays;
- shorter time limits and adaptive retries for the AWS clients.
"""

import hashlib
import json
import os
import signal
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ingestion.llm import SPEND_CAP_MAX_USD

NIGHT_DIR_ENV = "INGESTION_NIGHT_DIR"
NIGHT_CAP_ENV = "INGESTION_NIGHT_SPEND_CAP_USD"
DEFAULT_NIGHT_CAP_USD = 120.0
# Publication only if at most this share of the documents failed (the 10% drop check stays).
MAX_FAILED_SHARE = 0.10
PROGRESS_FILE = "progresso.json"
ATTEMPTS_FILE = "tentativi.json"
HEARTBEAT_S = 60.0

# Time limits of every AWS client of the night run.
CONNECT_TIMEOUT_S = 10.0
READ_TIMEOUT_S = 300.0
MAX_ATTEMPTS = 5
# Bedrock: the 5 attempts are made by llm.ModelClient, each one through the spend ledger;
# botocore stays at one attempt (D-40: hidden retries would bypass the cap) in adaptive mode.
MODEL_OVERRIDES: Mapping[str, Any] = {
    "connect_timeout_s": CONNECT_TIMEOUT_S, "read_timeout_s": READ_TIMEOUT_S,
    "max_attempts": MAX_ATTEMPTS, "retry_mode": "adaptive"}

# Prudent estimate of a document, before it starts: a scanned page costs about 0.03 USD with
# the second reading (D-115); a fixed part covers the extraction call. Unknown pages: 20.
DOC_BASE_USD = 0.05
PAGE_USD = 0.04
UNKNOWN_PAGES = 20

STOP_NIGHT_CAP = "night_cap"
TYPES = ("RDR", "RN", "RI")
OTHER = "altro"


class NightConfigError(ValueError):
    """Night settings not valid; the message has the variable name only."""


@dataclass(frozen=True)
class NightSettings:
    """Folder of the night files and night spend cap."""

    directory: Path
    spend_cap_usd: float = DEFAULT_NIGHT_CAP_USD
    max_failed_share: float = MAX_FAILED_SHARE
    heartbeat_s: float = HEARTBEAT_S

    def __post_init__(self) -> None:
        if not 0 < self.spend_cap_usd <= SPEND_CAP_MAX_USD:
            raise NightConfigError(f"invalid {NIGHT_CAP_ENV}")

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> "NightSettings | None":
        """None (day run) unless INGESTION_NIGHT_DIR is set."""
        folder = (environ.get(NIGHT_DIR_ENV) or "").strip()
        if not folder:
            return None
        raw = (environ.get(NIGHT_CAP_ENV) or "").strip()
        try:
            cap = float(raw) if raw else DEFAULT_NIGHT_CAP_USD
        except ValueError:
            raise NightConfigError(f"invalid {NIGHT_CAP_ENV}") from None
        return cls(directory=Path(folder), spend_cap_usd=cap)


def boto_config(total_max_attempts: int = MAX_ATTEMPTS) -> Any:
    """botocore Config of the night S3 (and guardian) clients."""
    from botocore.config import Config

    return Config(connect_timeout=CONNECT_TIMEOUT_S, read_timeout=READ_TIMEOUT_S,
                  retries={"mode": "adaptive", "total_max_attempts": total_max_attempts})


def document_id(key: str) -> str:
    """Internal id of a source key: a hash, never the name."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def page_count(data: bytes) -> int | None:
    """Pages of a PDF, None when it cannot be opened."""
    import pypdfium2 as pdfium

    try:
        document = pdfium.PdfDocument(data)
    except Exception:  # noqa: BLE001 - any unreadable file: the estimate uses UNKNOWN_PAGES
        return None
    try:
        return len(document)
    finally:
        document.close()


def estimate_document_usd(data: bytes, pages: int | None = None) -> float:
    """Prudent cost of a document before it starts (upper side, see PAGE_USD)."""
    if pages is None:
        pages = page_count(data)
    return DOC_BASE_USD + PAGE_USD * (pages if pages else UNKNOWN_PAGES)


def outcome_kind(outcome: Any) -> str:
    """`saltati`, `falliti` or `fatti`. Failed: an artifact failed, no JSON at all, or a blocked
    record (pages not read, e.g. the model unavailable after its attempts)."""
    if outcome.skipped is not None or outcome.duplicate_of is not None or outcome.doc_type is None:
        return "saltati"
    if ("failed" in (outcome.json, outcome.markdown) or outcome.json == "unavailable"
            or outcome.status == "blocked"):
        return "falliti"
    return "fatti"


def type_label(doc_type: str | None) -> str:
    return doc_type if doc_type in TYPES else OTHER


def failed_share(outcomes: Iterable[Any]) -> float:
    """Share of failed documents among the documents of the run (unsupported files excluded)."""
    documents = [o for o in outcomes if o.doc_type is not None]
    if not documents:
        return 0.0
    return sum(outcome_kind(o) == "falliti" for o in documents) / len(documents)


def write_json_atomic(path: Path, payload: Any) -> None:
    """Temporary file in the same folder, then rename: a reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                         encoding="utf-8")
    for attempt in range(10):
        try:
            os.replace(temporary, path)
            return
        except PermissionError:  # Windows: the target is open in a reader for a moment
            if attempt == 9:
                raise
            time.sleep(0.05)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def install_stop_signals() -> Callable[[], None]:
    """SIGTERM and SIGINT raise KeyboardInterrupt once, like Interrupt in the notebook; later
    signals are ignored so the lock release is not cut. Returns the function that restores the
    previous handlers. Outside the main thread nothing is installed."""
    if threading.current_thread() is not threading.main_thread():
        return lambda: None
    fired = False

    def handler(signum: int, frame: Any) -> None:
        nonlocal fired
        if fired:
            return
        fired = True
        raise KeyboardInterrupt

    previous = {number: signal.getsignal(number) for number in (signal.SIGINT, signal.SIGTERM)}
    for number in previous:
        signal.signal(number, handler)

    def restore() -> None:
        for number, old in previous.items():
            signal.signal(number, old)

    return restore


class Progress:
    """Counts of the night run, written to `progresso.json` at every document start and end
    and at least every `heartbeat_s` (so a silent file means a stuck run)."""

    def __init__(self, settings: NightSettings, *, run_id: str, cost: Callable[[], float],
                 outcomes: Mapping[str, Any]) -> None:
        self._settings = settings
        self._path = settings.directory / PROGRESS_FILE
        self._attempts_path = settings.directory / ATTEMPTS_FILE
        self._cost = cost
        self._outcomes = outcomes
        self._lock = threading.RLock()
        self._running: dict[str, dict[str, Any]] = {}
        self._estimates: dict[str, float] = {}
        self._finished_keys: set[str] = set()
        self._streak = 0
        self._last_finished: str | None = None
        self._total: int | None = None
        self._not_started = 0
        self._state = "in_corso"
        self._reason: str | None = None
        self._index: str | None = None
        self._new_version: bool | None = None
        self._run_id = run_id
        self._started = _now()
        self._last_write = 0.0
        self._attempts = self._load_attempts()
        self.write()

    # --- attempts across runs ---
    def _load_attempts(self) -> dict[str, int]:
        try:
            loaded = json.loads(self._attempts_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(loaded, dict):
            return {}
        return {str(k): v for k, v in loaded.items() if isinstance(v, int) and v > 0}

    def _save_attempts(self) -> None:
        write_json_atomic(self._attempts_path, dict(sorted(self._attempts.items())))

    # --- events ---
    def set_total(self, total: int) -> None:
        with self._lock:
            self._total = total
            self._mark_known()
            self.write()

    def _mark_known(self) -> None:
        """Outcomes decided before processing (unsupported files, older revisions)."""
        for key in list(self._outcomes):
            if key not in self._finished_keys:
                self._finished_keys.add(key)
                self._last_finished = _now()

    def over_cap(self, estimate: float) -> bool:
        """Cost so far, plus the documents in progress and this one, above the night cap."""
        with self._lock:
            running = sum(self._estimates.values())
        return self._cost() + running + estimate > self._settings.spend_cap_usd

    def start(self, key: str, doc_type: str | None, estimate: float) -> None:
        identifier = document_id(key)
        with self._lock:
            attempt = self._attempts.get(identifier, 0) + 1
            self._attempts[identifier] = attempt
            self._save_attempts()
            self._running[key] = {"id": identifier, "tipo": type_label(doc_type),
                                  "dal": _now(), "tentativo": attempt}
            self._estimates[key] = estimate
            self.write()

    def finish(self, key: str) -> None:
        with self._lock:
            self._running.pop(key, None)
            self._estimates.pop(key, None)
            outcome = self._outcomes.get(key)
            if outcome is None:
                return
            if key not in self._finished_keys:
                self._finished_keys.add(key)
                self._last_finished = _now()
            kind = outcome_kind(outcome)
            if kind == "falliti":
                self._streak += 1
            elif kind == "fatti":
                self._streak = 0
                if self._attempts.pop(document_id(key), None) is not None:
                    self._save_attempts()
            self.write()

    def not_started(self, count: int) -> None:
        with self._lock:
            self._not_started = count
            self.write()

    def close(self, state: str, *, reason: str | None = None,
              knowledge: Mapping[str, Any] | None = None, run_id: str | None = None) -> None:
        with self._lock:
            self._state, self._reason = state, reason
            self._running.clear()
            self._estimates.clear()
            if knowledge is not None:
                status = knowledge.get("status")
                self._index = str(status) if status is not None else None
                self._new_version = (status == "published"
                                     and knowledge.get("version") == (run_id or self._run_id))
                if status not in {"published", "unchanged"} and knowledge.get("code"):
                    self._reason = self._reason or str(knowledge["code"])
            self.write()

    def beat(self) -> None:
        """Writes again when the last write is older than the heartbeat."""
        if time.monotonic() - self._last_write >= self._settings.heartbeat_s:
            self.write()

    @contextmanager
    def heartbeat(self) -> Iterator[None]:
        """Background writes while one document runs in this thread (one worker)."""
        stop = threading.Event()

        def loop() -> None:
            while not stop.wait(self._settings.heartbeat_s):
                try:
                    self.write()
                except Exception:  # noqa: BLE001 - a failed write is retried at the next beat
                    pass

        thread = threading.Thread(target=loop, name="night-heartbeat", daemon=True)
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join(timeout=5)

    # --- file ---
    def _outcome_snapshot(self) -> list[tuple[str, Any]]:
        for _ in range(5):
            try:
                return list(self._outcomes.items())
            except RuntimeError:  # changed by the main thread meanwhile
                continue
        return []

    def payload(self) -> dict[str, Any]:
        per_type = {name: {"fatti": 0, "falliti": 0, "saltati": 0} for name in (*TYPES, OTHER)}
        for _, outcome in self._outcome_snapshot():
            per_type[type_label(outcome.doc_type)][outcome_kind(outcome)] += 1
        finished = sum(sum(counts.values()) for counts in per_type.values())
        try:
            cost = round(self._cost(), 4)
        except Exception:  # noqa: BLE001 - the ledger is being written: keep the file going
            cost = None
        return {
            "formato": 1, "run_id": self._run_id, "inizio": self._started,
            "aggiornato": _now(), "stato": self._state, "motivo": self._reason,
            "totale": self._total, "finiti": finished, "per_tipo": per_type,
            "falliti_di_fila": self._streak, "costo_usd": cost,
            "tetto_notte_usd": self._settings.spend_cap_usd,
            "in_corso": sorted(self._running.values(), key=lambda item: item["dal"]),
            "ultimo_finito": self._last_finished, "non_iniziati": self._not_started,
            "indice": self._index, "versione_nuova": self._new_version,
        }

    def write(self) -> None:
        with self._lock:
            write_json_atomic(self._path, self.payload())
            self._last_write = time.monotonic()
