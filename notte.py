"""Guardiano della notte per la grande ingestion EJ200 (D-146).

Lancia il giro `run` come processo figlio (stessi parametri della cella 5 del notebook:
programma, worker, cartelle QA di test), lo controlla ogni 60 secondi leggendo
`notte/progresso.json` e lo ferma per sempre se qualcosa va storto: SIGINT, fino a 10 minuti di
attesa, poi SIGTERM e infine SIGKILL. Dopo una fermata scrive `notte/FERMATO` con il motivo; finché
quel file c'è il guardiano non parte, e non rilancia mai il giro da solo.

A schermo e in `notte/stato.json` vanno solo conteggi: mai nomi di file, chiavi o link.

    python notte.py --program ej200 [--workers N] [--prova] [--tetto-usd 120]
                    [--max-ore 10] [--max-minuti-fermo 30] [--max-minuti-documento 40]
"""

import argparse
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from ingestion.batch import (  # noqa: E402
    EJ200_SAMPLE_PREFIXES,
    SAMPLE_OUTPUT_PREFIX,
    SAMPLE_ROOT,
    classify_key,
)
from ingestion.models import Program  # noqa: E402
from ingestion.night import (  # noqa: E402
    NIGHT_CAP_ENV,
    NIGHT_DIR_ENV,
    OTHER,
    PROGRESS_FILE,
    TYPES,
    boto_config,
    write_json_atomic,
)
from ingestion.source import ObjectInfo  # noqa: E402

NIGHT_DIR = ROOT / "notte"
STATE_FILE = "stato.json"
STOPPED_FILE = "FERMATO"
RUN_LOG = "giro.log"
PID_FILE = "guardiano.pid"
TASK_DEFINITION = ROOT / "docs" / "allegati_deploy_qa" / "{program}" / "4_task-definition.json"
GB = 1024 ** 3
MANUAL_STOP = "fermato a mano"


# --- Limiti -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Limits:
    """Soglie della notte; i valori di base sono quelli chiesti dalla persona."""

    max_hours: float = 10.0
    max_idle_minutes: float = 30.0
    max_document_minutes: float = 40.0
    max_attempts: int = 3
    failed_in_a_row: int = 10
    max_failed_share: float = 0.30
    min_documents_for_share: int = 30
    silent_progress_minutes: float = 15.0
    min_free_gb: float = 2.0
    max_memory_share: float = 0.90
    start_free_gb: float = 5.0
    max_sample_pdf: int = 400
    spend_cap_usd: float = 120.0
    check_every_s: float = 60.0
    sigint_wait_s: float = 600.0
    sigterm_wait_s: float = 120.0


@dataclass(frozen=True)
class Resources:
    """Disco libero (GB) e quota di memoria usata (0-1); None = non misurabile."""

    free_gb: float | None
    memory_share: float | None


@dataclass(frozen=True)
class SampleCounts:
    """Oggetti nel campione e PDF per tipo (solo numeri)."""

    objects: int
    pdf_by_type: Mapping[str, int]

    @property
    def pdf_total(self) -> int:
        return sum(self.pdf_by_type.values())


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _minutes(later: datetime, earlier: datetime) -> float:
    return (later - earlier).total_seconds() / 60


def _totals(progress: Mapping[str, Any]) -> dict[str, int]:
    totals = {"fatti": 0, "falliti": 0, "saltati": 0}
    per_type = progress.get("per_tipo")
    if isinstance(per_type, Mapping):
        for counts in per_type.values():
            if isinstance(counts, Mapping):
                for name in totals:
                    value = counts.get(name)
                    totals[name] += value if isinstance(value, int) else 0
    return totals


def check(progress: Mapping[str, Any] | None, *, now: datetime, started: datetime,
          last_change: datetime, sample_objects: int, resources: Resources,
          limits: Limits) -> str | None:
    """Motivo per fermare il giro, oppure None. Funzione pura: tutti i dati arrivano da fuori."""
    if _minutes(now, started) > limits.max_hours * 60:
        return f"tempo totale oltre {limits.max_hours:g} ore"
    if resources.free_gb is not None and resources.free_gb < limits.min_free_gb:
        return f"disco libero sotto {limits.min_free_gb:g} GB"
    if resources.memory_share is not None and resources.memory_share > limits.max_memory_share:
        return f"memoria oltre il {limits.max_memory_share:.0%}"
    silent = _minutes(now, last_change) > limits.silent_progress_minutes
    if progress is None:
        if silent:
            return f"progresso.json manca da {limits.silent_progress_minutes:g} minuti"
        return None
    if silent:
        return f"progresso.json non cambia da {limits.silent_progress_minutes:g} minuti"
    cost = progress.get("costo_usd")
    if isinstance(cost, int | float) and cost > limits.spend_cap_usd:
        return f"costo oltre il tetto della notte ({limits.spend_cap_usd:g} USD)"
    running = progress.get("in_corso")
    for item in running if isinstance(running, list) else []:
        if not isinstance(item, Mapping):
            continue
        attempt = item.get("tentativo")
        if isinstance(attempt, int) and attempt > limits.max_attempts:
            return f"giro in tondo: un documento oltre {limits.max_attempts} tentativi"
        since = _parse_time(item.get("dal"))
        if since is not None and _minutes(now, since) > limits.max_document_minutes:
            return f"un documento in corso da più di {limits.max_document_minutes:g} minuti"
    totals = _totals(progress)
    finished = sum(totals.values())
    if finished > sample_objects:
        return "giro in tondo: documenti finiti più di quelli nel campione"
    streak = progress.get("falliti_di_fila")
    if isinstance(streak, int) and streak >= limits.failed_in_a_row:
        return f"{limits.failed_in_a_row} documenti falliti di fila"
    processed = totals["fatti"] + totals["falliti"]
    if (processed >= limits.min_documents_for_share
            and totals["falliti"] > limits.max_failed_share * processed):
        return (f"più del {limits.max_failed_share:.0%} di documenti falliti "
                f"(dopo {processed} documenti)")
    last_done = _parse_time(progress.get("ultimo_finito")) or started
    if _minutes(now, max(last_done, started)) > limits.max_idle_minutes:
        return f"nessun documento finito da {limits.max_idle_minutes:g} minuti"
    return None


# --- Configurazione del giro (come la cella 3 del notebook) -------------------------------------


class NotReady(Exception):
    """Un controllo prima della partenza non è passato; il messaggio è il motivo."""


def load_settings(program: str, workers: int | None,
                  path_template: Path = TASK_DEFINITION) -> dict[str, str]:
    """Variabili della task definition QA del programma, senza notifica SNS; solo campione e
    output di test (mai le cartelle di produzione)."""
    if program != Program.ej200.value:
        raise NotReady('il guardiano è solo per la notte EJ200: PROGRAM deve essere "ej200"')
    path = Path(str(path_template).format(program=program))
    container = json.loads(path.read_text(encoding="utf-8"))["containerDefinitions"][0]
    settings = {item["name"]: item["value"] for item in container["environment"]}
    settings.pop("INGESTION_NOTIFY_TOPIC_REF", None)
    if workers is not None:
        if workers < 1:
            raise NotReady("WORKERS deve essere almeno 1")
        settings["INGESTION_RUN_WORKERS"] = str(workers)
    if container.get("command") != ["run", "--program", program] or \
            settings.get("INGESTION_PROGRAM") != program:
        raise NotReady(f"la task definition non è quella del programma {program}")
    prefixes = [p for p in settings.get("INGESTION_SOURCE_PREFIXES", "").split(",") if p]
    if (not prefixes or not all(p.startswith(SAMPLE_ROOT) for p in prefixes)
            or set(prefixes) != set(EJ200_SAMPLE_PREFIXES)):
        raise NotReady("le cartelle della sorgente non sono quelle del campione QA di test")
    if settings.get("INGESTION_STORE_PREFIX") != SAMPLE_OUTPUT_PREFIX:
        raise NotReady("la cartella di uscita non è quella di test QA")
    for name in ("INGESTION_SOURCE_BUCKET", "INGESTION_STORE_BUCKET"):
        bucket = settings.get(name, "").casefold()
        if not bucket.endswith("-qa") or "prod" in bucket:
            raise NotReady("il bucket non è quello di QA")
    return settings


# --- Servizi esterni (iniettabili nei test) -----------------------------------------------------


class Child(Protocol):
    """La parte di subprocess.Popen usata dal guardiano."""

    pid: int
    returncode: int | None

    def poll(self) -> int | None: ...
    def wait(self, timeout: float | None = None) -> int: ...
    def send_signal(self, sig: int) -> None: ...
    def terminate(self) -> None: ...
    def kill(self) -> None: ...


class AwsChecks(Protocol):
    """Letture S3 di sola lettura del guardiano."""

    def lock_held(self) -> bool: ...
    def sample_counts(self) -> SampleCounts: ...


class S3Checks:
    """Lucchetto del giro e conteggio dei PDF del campione, in sola lettura."""

    def __init__(self, settings: Mapping[str, str], program: str) -> None:
        import boto3

        from ingestion.aws_adapters import S3ObjectStore, S3SourceBucket

        client = boto3.client("s3", config=boto_config())
        self._store = S3ObjectStore(client, settings["INGESTION_STORE_BUCKET"],
                                    settings["INGESTION_STORE_PREFIX"])
        self._source = S3SourceBucket(client, settings["INGESTION_SOURCE_BUCKET"])
        self._prefixes = [p for p in settings["INGESTION_SOURCE_PREFIXES"].split(",") if p]
        self._program = program

    def lock_held(self) -> bool:
        held = self._store.get(f"state/{self._program}/run.lock")
        if held is None:
            return False
        try:
            return json.loads(held.data).get("released") is not True
        except (ValueError, AttributeError):
            return True

    def sample_counts(self) -> SampleCounts:
        return count_sample(
            (info for prefix in self._prefixes for info in self._source.list(prefix)),
            Program(self._program))


def count_sample(infos: Any, program: Program) -> SampleCounts:
    """Conta gli oggetti del campione e i PDF per tipo; i nomi non escono da qui."""
    objects = 0
    per_type = {name: 0 for name in (*TYPES, OTHER)}
    for info in infos:
        if not isinstance(info, ObjectInfo) or info.key.endswith("/"):
            continue
        objects += 1
        document = classify_key(info, program)
        if document.doc_type is not None and info.key.casefold().endswith(".pdf"):
            name = document.doc_type.value
            per_type[name if name in per_type else OTHER] += 1
    return SampleCounts(objects=objects, pdf_by_type=per_type)


def free_gb(paths: Sequence[Path]) -> float | None:
    values = []
    for path in paths:
        try:
            values.append(shutil.disk_usage(path).free / GB)
        except OSError:
            continue
    return min(values) if values else None


def _read_number(path: Path) -> int | None:
    try:
        text = path.read_text(encoding="ascii").strip()
    except OSError:
        return None
    return int(text) if text.isdigit() else None


def memory_share() -> float | None:
    """Memoria usata del contenitore (cgroup v2 o v1), altrimenti della macchina."""
    for current, limit in ((Path("/sys/fs/cgroup/memory.current"),
                            Path("/sys/fs/cgroup/memory.max")),
                           (Path("/sys/fs/cgroup/memory/memory.usage_in_bytes"),
                            Path("/sys/fs/cgroup/memory/memory.limit_in_bytes"))):
        used, top = _read_number(current), _read_number(limit)
        if used is not None and top is not None and 0 < top < 1 << 60:
            return used / top
    try:
        lines = Path("/proc/meminfo").read_text(encoding="ascii").splitlines()
    except OSError:
        return None
    info = {line.split(":")[0]: int(line.split()[1]) for line in lines if len(line.split()) >= 2
            and line.split()[1].isdigit()}
    if info.get("MemTotal") and "MemAvailable" in info:
        return 1 - info["MemAvailable"] / info["MemTotal"]
    return None


def pid_alive(pid: int) -> bool:
    if os.name == "nt":  # the guardian runs on SageMaker (Linux): not checked here
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def other_local_run() -> bool:
    """Un altro `ingestion.cli run` su questa macchina (Linux: /proc)."""
    proc = Path("/proc")
    if not proc.is_dir():
        return False
    for entry in proc.iterdir():
        if not entry.name.isdigit() or int(entry.name) == os.getpid():
            continue
        try:
            parts = (entry / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if b"ingestion.cli" in parts and b"run" in parts:
            return True
    return False


def launch(command: Sequence[str], env: Mapping[str, str], log_path: Path) -> Child:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("ab") as log:
        log.write(f"\n=== giro avviato {datetime.now(UTC).isoformat(timespec='seconds')} "
                  "===\n".encode())
        log.flush()
        # Own session: an Interrupt of the notebook reaches the guardian, which stops the run.
        return subprocess.Popen(list(command), cwd=ROOT, env=dict(env), stdout=log,
                                stderr=subprocess.STDOUT, start_new_session=os.name != "nt")


@dataclass
class Services:
    """Tutto ciò che il guardiano usa fuori da sé: nei test si sostituisce."""

    aws: Callable[[Mapping[str, str]], AwsChecks]
    launch: Callable[[Sequence[str], Mapping[str, str], Path], Child] = launch
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(UTC))
    sleep: Callable[[float], None] = time.sleep
    resources: Callable[[Path], Resources] = field(
        default=lambda folder: Resources(free_gb([folder, Path(tempfile.gettempdir())]),
                                         memory_share()))
    other_local_run: Callable[[], bool] = other_local_run
    pid_alive: Callable[[int], bool] = pid_alive
    out: Callable[[str], None] = print


# --- Guardiano ----------------------------------------------------------------------------------


def _yes(value: bool) -> str:
    return "sì" if value else "no"


def state_lines(state: Mapping[str, Any]) -> list[str]:
    """Le righe a schermo: solo conteggi."""
    lines = [f"Inizio: {state.get('inizio') or '-'}",
             f"Durata: {state.get('durata_minuti', 0)} minuti"]
    per_type = state.get("per_tipo") or {}
    for name in (*TYPES, OTHER):
        counts = per_type.get(name) or {}
        if name == OTHER and not any(counts.values()):
            continue
        lines.append(f"{name}: fatti {counts.get('fatti', 0)}, falliti "
                     f"{counts.get('falliti', 0)}, saltati {counts.get('saltati', 0)}")
    cost = state.get("costo_usd")
    lines.append(f"Costo: {cost if cost is not None else '-'} USD")
    lines.append(f"Esito: {state.get('esito')}")
    lines.append(f"Lucchetto: {state.get('lucchetto')}")
    index = state.get("indice")
    if index == "published":
        lines.append("Indice: published")
    elif index in (None, "non pubblicato"):
        lines.append("Indice: non pubblicato")
    else:
        lines.append(f"Indice: non pubblicato ({index})")
    lines.append(f"Versione nuova: {_yes(state.get('versione_nuova') is True)}")
    return lines


class Guardian:
    """Controlla un giro della notte; non lo rilancia mai."""

    def __init__(self, program: str, *, workers: int | None = None, limits: Limits | None = None,
                 services: Services, folder: Path = NIGHT_DIR,
                 command: Sequence[str] | None = None,
                 settings: Mapping[str, str] | None = None) -> None:
        self.program = program
        self.workers = workers
        self.limits = limits or Limits()
        self.services = services
        self.folder = folder
        self.command = list(command) if command is not None else [
            sys.executable, "-m", "ingestion.cli", "run", "--program", program]
        self._settings = dict(settings) if settings is not None else None
        self._stop_request: str | None = None
        self._started: datetime | None = None

    # --- percorsi ---
    def _path(self, name: str) -> Path:
        return self.folder / name

    def request_stop(self, reason: str = MANUAL_STOP) -> None:
        """Chiamata dal gestore dei segnali del guardiano (Interrupt del notebook)."""
        self._stop_request = self._stop_request or reason

    # --- controlli prima di partire ---
    def precheck(self) -> tuple[dict[str, str], SampleCounts]:
        stopped = self._path(STOPPED_FILE)
        if stopped.exists():
            raise NotReady("c'è notte/FERMATO: leggi il motivo, poi toglilo a mano")
        pid = _read_number(self._path(PID_FILE))
        if pid is not None and pid != os.getpid() and self.services.pid_alive(pid):
            raise NotReady("un altro guardiano è in corso")
        if self.services.other_local_run():
            raise NotReady("un altro giro è in corso su questa macchina")
        settings = (self._settings if self._settings is not None
                    else load_settings(self.program, self.workers))
        self.folder.mkdir(parents=True, exist_ok=True)
        disk = self.services.resources(self.folder).free_gb
        if disk is not None and disk < self.limits.start_free_gb:
            raise NotReady(f"disco libero sotto {self.limits.start_free_gb:g} GB")
        try:
            aws = self.services.aws(settings)
            if aws.lock_held():
                raise NotReady("c'è il lucchetto del giro: un altro giro è in corso o si è "
                               "interrotto (scade dopo 24 ore)")
            counts = aws.sample_counts()
        except NotReady:
            raise
        except Exception as exc:  # noqa: BLE001 - only the error type: no names, no keys
            raise NotReady(f"controllo S3 non riuscito ({type(exc).__name__})") from None
        if counts.pdf_total == 0:
            raise NotReady("nessun PDF nel campione")
        for name, number in counts.pdf_by_type.items():
            if number > self.limits.max_sample_pdf:
                raise NotReady(f"troppi PDF {name} nel campione: {number} "
                               f"(massimo {self.limits.max_sample_pdf})")
        if counts.pdf_total > self.limits.max_sample_pdf:
            raise NotReady(f"troppi PDF nel campione: {counts.pdf_total} "
                           f"(massimo {self.limits.max_sample_pdf})")
        return settings, counts

    # --- giro ---
    def run(self, *, prova: bool = False) -> int:
        try:
            settings, counts = self.precheck()
        except NotReady as exc:
            reason = str(exc)
            if prova:
                self.services.out(f"Pronto per la notte: no ({reason})")
            else:
                self.services.out(f"Non parto: {reason}")
            if not self._path(STOPPED_FILE).exists():
                self._write_state({"esito": f"non partito: {reason}", "lucchetto": "-"})
            return 1
        sample_line = ", ".join(f"{k} {v}" for k, v in counts.pdf_by_type.items() if v)
        if prova:
            self.services.out(f"PDF nel campione: {counts.pdf_total} ({sample_line})")
            self.services.out("Pronto per la notte: sì")
            self._write_state({"esito": "prova: pronto per la notte", "lucchetto": "assente"})
            return 0
        self.services.out(f"Parto: {counts.pdf_total} PDF nel campione ({sample_line})")
        return self._night(settings, counts)

    def _env(self, settings: Mapping[str, str]) -> dict[str, str]:
        env = {**os.environ, **settings}
        env.pop("INGESTION_NOTIFY_TOPIC_REF", None)
        paths = [str(SRC), *filter(None, [os.environ.get("PYTHONPATH")])]
        env.update({"PYTHONPATH": os.pathsep.join(paths), "PYTHONUNBUFFERED": "1",
                    NIGHT_DIR_ENV: str(self.folder),
                    NIGHT_CAP_ENV: f"{self.limits.spend_cap_usd:g}"})
        return env

    def _night(self, settings: Mapping[str, str], counts: SampleCounts) -> int:
        self._path(PROGRESS_FILE).unlink(missing_ok=True)  # an old night must not look alive
        self._path(PID_FILE).write_text(str(os.getpid()), encoding="ascii")
        try:
            child = self.services.launch(self.command, self._env(settings), self._path(RUN_LOG))
            self._started = self.services.clock()
            reason, how = self._watch(child, counts)
            return self._finish(child, reason, how, settings)
        finally:
            self._path(PID_FILE).unlink(missing_ok=True)

    def _read_progress(self) -> dict[str, Any] | None:
        try:
            loaded = json.loads(self._path(PROGRESS_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return loaded if isinstance(loaded, dict) else None

    def _watch(self, child: Child, counts: SampleCounts) -> tuple[str | None, str | None]:
        assert self._started is not None
        last_seen: str | None = None
        last_change = self._started
        while child.poll() is None:
            now = self.services.clock()
            progress = self._read_progress()
            fingerprint = json.dumps(progress, sort_keys=True) if progress is not None else None
            if fingerprint is not None and fingerprint != last_seen:
                last_seen, last_change = fingerprint, now
            reason = self._stop_request or check(
                progress, now=now, started=self._started, last_change=last_change,
                sample_objects=counts.objects,
                resources=self.services.resources(self.folder), limits=self.limits)
            self._write_state(self._summary(progress, "in corso", "presente (giro in corso)"))
            if reason is not None:
                return reason, self._stop(child)
            self.services.out(" · ".join(self._short(progress)))
            self.services.sleep(self.limits.check_every_s)
        return None, None

    def _wait_exit(self, child: Child, seconds: float) -> bool:
        try:
            child.wait(timeout=seconds)
        except subprocess.TimeoutExpired:
            return False
        return True

    def _stop(self, child: Child) -> str:
        """SIGINT (come Interrupt), poi SIGTERM, poi SIGKILL. Restituisce l'ultimo segnale."""
        try:
            child.send_signal(signal.SIGINT)
        except (ValueError, OSError):  # Windows: no SIGINT to a child process
            child.terminate()
        if self._wait_exit(child, self.limits.sigint_wait_s):
            return "SIGINT"
        child.terminate()
        if self._wait_exit(child, self.limits.sigterm_wait_s):
            return "SIGTERM"
        child.kill()
        child.wait()
        return "SIGKILL"

    def _lock_state(self, settings: Mapping[str, str], how: str | None) -> str:
        try:
            held = self.services.aws(settings).lock_held()
        except Exception as exc:  # noqa: BLE001 - only the type
            held = None
            error = type(exc).__name__
        else:
            error = ""
        if held is False:
            return "assente"
        if held is True:
            return "presente: il prossimo giro parte solo dopo 24 ore o se lo togli a mano"
        if how == "SIGKILL":
            return f"può restare (giro ucciso con SIGKILL; controllo non riuscito {error})"
        return f"non controllato ({error})"

    def _finish(self, child: Child, reason: str | None, how: str | None,
                settings: Mapping[str, str]) -> int:
        progress = self._read_progress()
        code = child.returncode
        finished = (reason is None and progress is not None and progress.get("stato") == "finito"
                    and code in (0, 1))
        if reason is None and not finished:
            if progress is not None and progress.get("motivo") == "night_cap":
                reason = "il giro si è fermato da solo: tetto della notte raggiunto"
            elif progress is not None and progress.get("stato") in {"fermato", "interrotto"}:
                reason = f"il giro si è fermato da solo ({progress.get('stato')})"
            else:
                reason = f"il giro è uscito con codice {code}"
        lock = self._lock_state(settings, how)
        if how == "SIGKILL" and lock == "assente":
            lock = "assente (giro ucciso con SIGKILL)"
        outcome = "finito" if finished else f"fermato: {reason}"
        state = self._summary(progress, outcome, lock)
        if not finished:
            state["indice"] = state.get("indice") or "non pubblicato"
            note = ("Il guardiano non riparte finché questo file c'è. Il giro non ha pubblicato "
                    "l'indice; i documenti già fatti si saltano al prossimo giro.")
            if how == "SIGKILL":
                note += " Ucciso con SIGKILL: il lucchetto può restare."
            stopped: dict[str, Any] = {
                "motivo": reason, "quando": self.services.clock().isoformat(timespec="seconds"),
                "segnale": how, "lucchetto": lock, "nota": note}
            write_json_atomic(self._path(STOPPED_FILE), stopped)
        self._write_state(state)
        for line in state_lines(state):
            self.services.out(line)
        return 0 if finished else 1

    # --- stato ---
    def _summary(self, progress: Mapping[str, Any] | None, outcome: str,
                 lock: str) -> dict[str, Any]:
        now = self.services.clock()
        per_type = (progress or {}).get("per_tipo") or {}
        return {
            "inizio": self._started.isoformat(timespec="seconds") if self._started else None,
            "durata_minuti": int(_minutes(now, self._started)) if self._started else 0,
            "per_tipo": {name: {k: int(v) for k, v in (per_type.get(name) or {}).items()
                                if isinstance(v, int)} for name in (*TYPES, OTHER)},
            "costo_usd": (progress or {}).get("costo_usd"),
            "esito": outcome, "lucchetto": lock,
            "indice": (progress or {}).get("indice"),
            "versione_nuova": (progress or {}).get("versione_nuova") is True,
            "aggiornato": now.isoformat(timespec="seconds"),
        }

    def _short(self, progress: Mapping[str, Any] | None) -> list[str]:
        totals = _totals(progress or {})
        assert self._started is not None
        return [f"{int(_minutes(self.services.clock(), self._started))} min",
                f"fatti {totals['fatti']}", f"falliti {totals['falliti']}",
                f"saltati {totals['saltati']}",
                f"costo {(progress or {}).get('costo_usd', '-')} USD"]

    def _write_state(self, state: Mapping[str, Any]) -> None:
        base: dict[str, Any] = {"inizio": None, "durata_minuti": 0, "per_tipo": {},
                                "costo_usd": None, "indice": None, "versione_nuova": False}
        write_json_atomic(self._path(STATE_FILE),
                          {**base, **state,
                           "aggiornato": self.services.clock().isoformat(timespec="seconds")})


# --- Riga di comando ----------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="notte.py", description=__doc__.splitlines()[0])
    parser.add_argument("--program", default="ej200")
    parser.add_argument("--workers", type=int)
    parser.add_argument("--prova", action="store_true",
                        help="solo i controlli prima della partenza, senza spendere")
    parser.add_argument("--tetto-usd", type=float, default=Limits.spend_cap_usd)
    parser.add_argument("--max-ore", type=float, default=Limits.max_hours)
    parser.add_argument("--max-minuti-fermo", type=float, default=Limits.max_idle_minutes)
    parser.add_argument("--max-minuti-documento", type=float,
                        default=Limits.max_document_minutes)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if not 0 < args.tetto_usd <= 300:
        print("Non parto: il tetto della notte deve stare tra 0 e 300 USD")
        return 2
    limits = Limits(spend_cap_usd=args.tetto_usd, max_hours=args.max_ore,
                    max_idle_minutes=args.max_minuti_fermo,
                    max_document_minutes=args.max_minuti_documento)
    guardian = Guardian(args.program, workers=args.workers, limits=limits,
                        services=Services(aws=lambda settings: S3Checks(settings, args.program)))

    def on_signal(signum: int, frame: Any) -> None:
        guardian.request_stop()

    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, on_signal)

    def sleep(seconds: float) -> None:  # wakes up at once when a stop is requested
        end = time.monotonic() + seconds
        while guardian._stop_request is None and time.monotonic() < end:
            time.sleep(min(1.0, max(0.0, end - time.monotonic())))

    guardian.services.sleep = sleep
    return guardian.run(prova=args.prova)


if __name__ == "__main__":
    raise SystemExit(main())
