"""Unico punto di chiamata al modello (spec I04, design 02 §5.6).

Chiama il modello con un client a interfaccia `converse`, ripete i guasti tecnici secondo una
tabella unica, valida l'uscita a schema con un solo nuovo tentativo e non lascia testo del
documento in log, messaggi d'errore o repr (RQ-09).
"""

import contextlib
import contextvars
import errno
import io
import json
import logging
import os
import random
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Protocol, Self

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from ingestion.answers import AnswerBook, request_key
from ingestion.models import Contract, ReasonCode

logger = logging.getLogger("ingestion.llm")

# Contesto della chiamata (file, pagine) aggiunto ai log del client: solo nomi e numeri, mai testo.
_CALL_CONTEXT: contextvars.ContextVar[Mapping[str, Any] | None] = contextvars.ContextVar(
    "ingestion_llm_call_context", default=None)


@contextlib.contextmanager
def call_context(**fields: str | int | list[int] | None) -> Iterator[None]:
    """Campi aggiunti ai log delle chiamate fatte dentro il blocco (per esempio doc e page)."""
    token = _CALL_CONTEXT.set({**(_CALL_CONTEXT.get() or {}), **fields})
    try:
        yield
    finally:
        _CALL_CONTEXT.reset(token)


def call_context_fields() -> dict[str, Any]:
    """I campi del contesto corrente (doc, page), per i log di altri moduli."""
    return dict(_CALL_CONTEXT.get() or {})


# --- Tabelle dei guasti (spec §4): unico posto dei nomi ripetibili e permanenti ----------------

_TEMPORARY: dict[str, frozenset[str]] = {
    "rate_limit": frozenset({"ThrottlingException", "TooManyRequestsException"}),
    "timeout": frozenset({
        "ModelTimeoutException", "ReadTimeoutError", "ConnectTimeoutError",
        "EndpointConnectionError", "TimeoutError"}),
    "server": frozenset({
        "ServiceUnavailableException", "InternalServerException", "ModelNotReadyException",
        "ModelErrorException"}),
    # Rete caduta o risposta interrotta a metà: si riprova, se no si perde tutto il documento.
    "connection": frozenset({
        "ConnectionError", "ConnectionClosedError", "ProxyConnectionError", "HTTPClientError",
        "SSLError", "ResponseStreamingError", "IncompleteReadError", "ConnectionResetError"}),
}
_PERMANENT: dict[str, frozenset[str]] = {
    "invalid_request": frozenset({"ValidationException"}),
    "access_denied": frozenset({"AccessDeniedException", "ResourceNotFoundException"}),
}
_REFUSAL_STOPS = frozenset({"refusal", "content_filtered", "guardrail_intervened"})
_KNOWN_NAMES = frozenset().union(*_TEMPORARY.values(), *_PERMANENT.values())

_TOOL_NAME = "emit_result"
_REMEMBER = {"cachePoint": {"type": "default"}}
_TOOL_INSTRUCTION = f"Answer only by calling the tool {_TOOL_NAME} with a valid input."
_SCHEMA_RETRY_TEXT = (
    "The previous answer did not match the required schema. Call the tool again with a valid "
    "input. Problems (path and type only):")

_GEN55 = ("sonnet-5-5", "haiku-5-5")
_QUIET_LOGGERS = ("boto3", "botocore", "urllib3")

# --- Errori -------------------------------------------------------------------------------------


class ModelSettingsError(ValueError):
    """Configurazione non valida; il messaggio ha i nomi dei campi, mai i valori."""


class ModelTemporaryError(Exception):
    """Errore temporaneo del modello (ritentabile) dopo i tentativi fatti."""

    def __init__(self, kind: str, calls: int) -> None:
        super().__init__(f"model_temporary:{kind}")
        self.kind = kind
        self.calls = calls


class ModelPermanentError(Exception):
    """Errore permanente del modello: ritentare non serve."""

    def __init__(self, kind: str, calls: int) -> None:
        super().__init__(f"model_permanent:{kind}")
        self.kind = kind
        self.calls = calls


class ModelSchemaError(Exception):
    """La risposta del modello non rispetta lo schema richiesto."""

    def __init__(self, calls: int, errors: list[dict[str, str]]) -> None:
        super().__init__("model_schema_invalid")
        self.calls = calls
        self.errors = errors


# I modi in cui una chiamata al modello può fallire; ogni altra eccezione è un bug e si propaga.
MODEL_FAILURES = (ModelTemporaryError, ModelPermanentError, ModelSchemaError)
ModelFailure = ModelTemporaryError | ModelPermanentError | ModelSchemaError


def failure_reason(exc: ModelFailure) -> ReasonCode:
    """D-47: il motivo da scrivere quando il modello non ha dato una risposta buona."""
    if isinstance(exc, ModelTemporaryError):
        return ReasonCode.model_unavailable
    if isinstance(exc, ModelPermanentError):
        return (ReasonCode.model_refused if exc.kind == "refusal"
                else ReasonCode.model_request_rejected)
    return ReasonCode.schema_invalid


def failure_kind(exc: ModelFailure) -> str:
    """Una parola sul guasto, per i conteggi: mai testo del documento."""
    return "schema" if isinstance(exc, ModelSchemaError) else exc.kind


# --- Configurazione (spec §6) -------------------------------------------------------------------

_ENV = {
    "INGESTION_MODEL_ID": "model_id",
    "INGESTION_MODEL_REGION": "region",
    "INGESTION_MODEL_MAX_ATTEMPTS": "max_attempts",
    "INGESTION_MODEL_SCHEMA_RETRIES": "schema_retries",
    "INGESTION_MODEL_BACKOFF_BASE_S": "backoff_base_s",
    "INGESTION_MODEL_BACKOFF_FACTOR": "backoff_factor",
    "INGESTION_MODEL_BACKOFF_MAX_S": "backoff_max_s",
    "INGESTION_MODEL_READ_TIMEOUT_S": "read_timeout_s",
    "INGESTION_MODEL_CONNECT_TIMEOUT_S": "connect_timeout_s",
    "INGESTION_MODEL_MAX_TOKENS": "max_tokens",
    "INGESTION_MODEL_EFFORT": "effort",
    "INGESTION_MODEL_SPEND_CAP_USD": "spend_cap_usd",
    "INGESTION_MODEL_SPEND_LEDGER": "spend_ledger_path",
    "INGESTION_MODEL_RUN_ID": "run_id",
}

SPEND_CAP_MAX_USD = 300.0  # tetto massimo deciso dalla persona
MAX_ATTEMPTS = 3  # D-41
# «Troppe richieste» non si paga e passa solo aspettando: con 3 tentativi si perdevano pagine.
BUSY_ATTEMPTS = 6


class ModelSettings(Contract):
    """Impostazioni del modello: identificativo, regione, tentativi e limiti di spesa."""

    model_id: str
    # No default (same region as Cycle Validation v2, from INGESTION_MODEL_REGION): without it
    # the real client reads that variable or refuses to start.
    region: str | None = None
    max_attempts: int = Field(default=3, ge=1, le=MAX_ATTEMPTS)
    schema_retries: int = Field(default=1, ge=0, le=1)
    backoff_base_s: float = Field(default=2.0, gt=0)
    backoff_factor: float = Field(default=2.0, ge=1)
    backoff_max_s: float = Field(default=30.0, gt=0)
    read_timeout_s: float = Field(default=900.0, gt=0)
    connect_timeout_s: float = Field(default=10.0, gt=0)
    max_tokens: int = Field(default=16000, gt=0)
    effort: Literal["low", "medium", "high"] | None = "low"
    spend_cap_usd: float = Field(default=SPEND_CAP_MAX_USD, gt=0, le=SPEND_CAP_MAX_USD)
    # Con il registro il tetto vale per tutti i processi che lo condividono; senza, per client.
    spend_ledger_path: str | None = None
    # Etichetta dell'esecuzione nelle righe del registro: il costo di una run si somma per run_id.
    run_id: str | None = Field(default=None, max_length=100, pattern=r"^[A-Za-z0-9_.:-]+$")

    def __init__(self, **data: Any) -> None:
        fields: list[str] | None = None
        try:
            super().__init__(**data)
        except ValidationError as exc:
            fields = sorted({".".join(str(p) for p in e["loc"]) or "settings"
                             for e in exc.errors()})
        if fields is not None:  # raised outside the except block: no value in cause or context
            raise ModelSettingsError("invalid_model_settings:" + ",".join(fields))

    @field_validator("model_id")
    @classmethod
    def _eu_profile_only(cls, value: str) -> str:
        if not value.startswith("eu."):
            raise ValueError("model_id must be an eu.* inference profile")
        return value

    @field_validator("region")
    @classmethod
    def _eu_region_only(cls, value: str | None) -> str | None:
        if value is not None and not value.startswith("eu-"):
            raise ValueError("region must be an EU region")
        return value

    @field_validator("spend_ledger_path")
    @classmethod
    def _ledger_path_not_blank(cls, value: str | None) -> str | None:
        # Un percorso vuoto passava in silenzio al registro in memoria del solo client.
        if value is not None and not value.strip():
            raise ValueError("spend_ledger_path must not be blank")
        return value

    @model_validator(mode="after")
    def _backoff_cap(self) -> Self:
        if self.backoff_max_s < self.backoff_base_s:
            raise ValueError("backoff_max_s must be >= backoff_base_s")
        return self

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> Self:
        """Costruisce le impostazioni dalle variabili d'ambiente date."""
        values: dict[str, Any] = {
            field: environ[var] for var, field in _ENV.items() if var in environ}
        effort = values.get("effort")
        if isinstance(effort, str) and effort.strip().lower() == "none":
            values["effort"] = None
        return cls(**values)


# --- Dati della richiesta -----------------------------------------------------------------------


class ModelText(Contract):
    """Blocco di testo di un messaggio al modello."""

    text: str = Field(repr=False)


class ModelImage(Contract):
    """Immagine di un messaggio al modello, con formato e byte."""

    format: Literal["png", "jpeg", "gif", "webp"]
    data: bytes = Field(repr=False)


class ModelMessage(Contract):
    """Messaggio al modello: ruolo e blocchi di testo o immagine."""

    role: Literal["user", "assistant"]
    blocks: list[ModelText | ModelImage] = Field(repr=False)


class ModelRequest(Contract):
    """Richiesta al modello: istruzioni di sistema, messaggi e scopo della chiamata."""

    system: str | None = Field(repr=False)
    messages: list[ModelMessage] = Field(repr=False)
    purpose: str
    # Quanto può essere lunga la risposta, quando di solito è corta: si prenota meno spesa. Se non
    # basta si richiede una volta con tutto lo spazio.
    answer_tokens: int | None = Field(default=None, gt=0)


class ModelUsage(Contract):
    """Consumo di una chiamata al modello: token e numero di chiamate."""

    input_tokens: int
    output_tokens: int
    calls: int


class ModelResult[T](Contract):
    """Risposta del modello: valore letto e consumo."""

    value: Any = Field(repr=False)
    usage: ModelUsage


class ModelRuntime(Protocol):
    """Interfaccia minima del servizio che esegue le conversazioni con il modello."""

    def converse(self, **kwargs: Any) -> dict:
        """Esegue una conversazione con il modello e restituisce la risposta grezza."""
        ...


# --- Classificazione ----------------------------------------------------------------------------


def _error_name(exc: BaseException) -> str:
    response = getattr(exc, "response", None)
    if isinstance(response, dict):
        code = response.get("Error", {}).get("Code")
        if isinstance(code, str):
            return code
    return type(exc).__name__


def classify_error(exc: BaseException) -> str | None:
    """Tipo di guasto dal solo nome dell'errore; None se non classificato."""
    name = _error_name(exc)
    for kind, names in (*_TEMPORARY.items(), *_PERMANENT.items()):
        if name in names:
            return kind
    return None


def _loggable_name(exc: BaseException) -> str:
    name = _error_name(exc)
    return name if name in _KNOWN_NAMES else type(exc).__name__


# --- Tetto di spesa -----------------------------------------------------------------------------
# Prezzi Bedrock EU (profili eu.), USD per milione di token, confermati dalla persona (D-19).
# Modello senza prezzo noto: tariffa prudente alta, così il tetto non si supera per errore.

_PRICES: dict[str, tuple[float, float]] = {
    "claude-sonnet-5-5": (2.20, 11.00),
    "claude-haiku-5-5": (0.11, 0.55),
}
_HAIKU_LONG = (100_000, 0.55, 2.75)  # sopra 100.000 token in ingresso
_UNKNOWN_PRICE = (30.0, 150.0)
# Le istruzioni uguali che Bedrock ricorda: rileggerle costa un decimo, scriverle un quarto in più.
_CACHE_READ, _CACHE_WRITE = 0.1, 1.25
_CHARS_PER_TOKEN = 2.3
_TOKENS_PER_IMAGE = 4784
_PIXELS_PER_TOKEN = 650  # davvero sono circa 750: la stima resta sopra
_TOKENS_OVERHEAD = 500
_NOT_BILLED = frozenset({"rate_limit", "invalid_request", "access_denied"})
# Il collegamento non è mai partito: la domanda non è arrivata, quindi non si paga.
_NOT_SENT = frozenset({
    "EndpointConnectionError", "ConnectTimeoutError", "ProxyConnectionError"})


def _rates(model_id: str, tokens_in: float) -> tuple[float, float]:
    for tag, price in _PRICES.items():
        if tag in model_id:
            if tag == "claude-haiku-5-5" and tokens_in > _HAIKU_LONG[0]:
                return _HAIKU_LONG[1], _HAIKU_LONG[2]
            return price
    return _UNKNOWN_PRICE


SHORT_ANSWER = 4000   # token: disegni e dati in dubbio ne usano poche centinaia
_CAP_WAITS, _CAP_WAIT_SECONDS = 30, 2.0
# Connessioni tenute aperte: boto3 ne tiene 10, e le altre chiamate insieme ne aprono una nuova.
CONNECTIONS = 64


def _image_tokens(data: bytes) -> float:
    """I token di un'immagine, un po' in eccesso: crescono con la sua grandezza. Se non si legge
    vale il massimo."""
    from PIL import Image

    try:
        with Image.open(io.BytesIO(data)) as image:
            return min(_TOKENS_PER_IMAGE, image.width * image.height / _PIXELS_PER_TOKEN)
    except (OSError, ValueError):
        return _TOKENS_PER_IMAGE


def _estimate_usd(kwargs: dict[str, Any]) -> float:
    """Limite superiore del costo di una chiamata: ingresso stimato più tutti i maxTokens."""
    chars = len(json.dumps(kwargs.get("toolConfig", {}))) + len(
        json.dumps(kwargs.get("system", [])))
    images = 0.0
    for message in kwargs["messages"]:
        for block in message["content"]:
            if "image" in block:
                images += _image_tokens(block["image"]["source"]["bytes"])
            else:
                chars += len(block.get("text", ""))
    tokens_in = chars / _CHARS_PER_TOKEN + images + _TOKENS_OVERHEAD
    rate_in, rate_out = _rates(kwargs["modelId"], tokens_in)
    max_tokens = kwargs["inferenceConfig"]["maxTokens"]
    return (tokens_in * rate_in + max_tokens * rate_out) / 1e6


def _tokens_in(usage: Mapping[str, Any]) -> tuple[int, int, int]:
    """I token in ingresso: nuovi, riletti dalla memoria di Bedrock e scritti lì."""
    new, read, written = (int(usage.get(name) or 0) for name in (
        "inputTokens", "cacheReadInputTokens", "cacheWriteInputTokens"))
    return new, read, written


def _cost_usd(model_id: str, tokens_in: int, tokens_out: int, read: int = 0,
              written: int = 0) -> float:
    rate_in, rate_out = _rates(model_id, tokens_in + read + written)
    return ((tokens_in + read * _CACHE_READ + written * _CACHE_WRITE) * rate_in
            + tokens_out * rate_out) / 1e6


class _SpendLedger:
    """Prenotazioni e costi: una riga prima della chiamata (stima), una dopo (costo reale).

    Le prenotazioni aperte contano per intero. Senza file il conto è del solo client. Lettura del
    totale e prenotazione avvengono sotto un lock tra thread e, con il file, tra processi: senza,
    chiamate concorrenti superavano il tetto e le righe scritte insieme si perdevano. Ogni riga ha
    l'ora (UTC) e, se configurata, l'etichetta della run: il tetto resta sul totale del registro."""

    def __init__(self, path: str | None, run_id: str | None = None) -> None:
        self._path = Path(path) if path else None
        self._run_id = run_id
        self._lock = _thread_lock(self._path)
        # Il conto tenuto fin qui: a ogni chiamata si leggono solo le righe nuove del registro.
        self._reserved: dict[str, float] = {}
        self._settled: dict[str, float] = {}
        self._total = 0.0
        self._read_to = 0

    @contextlib.contextmanager
    def _exclusive(self) -> Iterator[None]:
        with self._lock:
            if self._path is None:
                yield
                return
            with _file_lock(self._path):
                yield

    def _read_new(self) -> None:
        """Aggiunge al conto le righe scritte dall'ultima lettura, anche da altri processi. Chi
        scrive tiene il blocco del registro: una riga senza «a capo» in fondo è rimasta a metà e
        non si completerà più."""
        if self._path is None:
            return
        size = self._path.stat().st_size if self._path.is_file() else 0
        if size < self._read_to:  # registro cambiato: si ricomincia
            self._reserved, self._settled = {}, {}
            self._total, self._read_to = 0.0, 0
        if size == self._read_to:
            return
        with self._path.open("rb") as file:
            file.seek(self._read_to)
            data = file.read()
        self._read_to += len(data)
        for entry in ledger_entries(data.decode("utf-8", errors="replace")):
            self._count(entry)

    def _count(self, entry: dict[str, Any]) -> None:
        rid = entry["id"]
        before = self._settled.get(rid, self._reserved.get(rid)) if rid in self._reserved else 0.0
        (self._reserved if entry["type"] == "reserve" else self._settled)[rid] = entry["usd"]
        after = self._settled.get(rid, self._reserved.get(rid)) if rid in self._reserved else 0.0
        self._total += (after or 0.0) - (before or 0.0)

    def _append(self, entry: dict[str, Any]) -> None:
        entry = {**entry, "ts": datetime.now(UTC).isoformat(timespec="seconds")}
        if self._run_id is not None:
            entry["run"] = self._run_id
        if self._path is None:
            self._count(entry)
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self._path, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            # A line cut by a crash has no "\n": start on a new line, or this entry would be
            # glued to it and skipped with it (callers hold the ledger lock).
            size = os.lseek(fd, 0, os.SEEK_END)
            if size > 0:
                os.lseek(fd, size - 1, os.SEEK_SET)
            cut = size > 0 and os.read(fd, 1) != b"\n"
            line = ("\n" if cut else "") + json.dumps(entry) + "\n"
            os.write(fd, line.encode("utf-8"))  # una sola scrittura
        finally:
            os.close(fd)

    def _spent(self) -> float:
        self._read_new()
        return self._total

    def spent(self) -> float:
        with self._exclusive():
            return self._spent()

    def reserve(self, est_usd: float, cap_usd: float, purpose: str = "") -> str | None:
        with self._exclusive():
            if self._spent() + est_usd > cap_usd:
                return None
            rid = uuid.uuid4().hex
            self._append({"type": "reserve", "id": rid, "usd": est_usd,
                          **({"purpose": purpose} if purpose else {})})
            return rid

    def only_waiting(self, est_usd: float, cap_usd: float) -> bool:
        """La chiamata non ci sta solo per le prenotazioni delle altre in corso, che costeranno
        molto meno: aspettando, il posto si libera."""
        with self._exclusive():
            self._read_new()
            return (sum(self._settled.values()) + est_usd <= cap_usd
                    and self._reserved.keys() > self._settled.keys())

    def settle(self, rid: str, usd: float) -> None:
        with self._exclusive():
            self._append({"type": "settle", "id": rid, "usd": usd})


@dataclass(frozen=True)
class LedgerTotals:
    """Totali di spesa: dollari e numero di chiamate."""

    usd: float
    calls: int
    open_reservations: int
    refused: int = 0  # rifiutate e non pagate, di solito per «troppe richieste»
    # Senza risposta (di solito la rete): contate al massimo possibile, forse non si pagano.
    guessed: int = 0
    guessed_usd: float = 0.0
    # Per che cosa si è speso: scopo della domanda e modello.
    by_purpose: dict[str, float] = field(default_factory=dict)


def ledger_entries(text: str) -> list[dict[str, Any]]:
    """Righe del registro. Una riga scritta a metà (processo interrotto durante la scrittura)
    si salta con un avviso che riporta solo il suo numero."""
    entries: list[dict[str, Any]] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
            if not isinstance(entry, dict) or entry["type"] not in {"reserve", "settle"}:
                raise ValueError
            entry["id"], entry["usd"] = str(entry["id"]), float(entry["usd"])
        except (ValueError, KeyError, TypeError):
            logger.warning("spend ledger line %d unreadable: skipped", number)
            continue
        entries.append(entry)
    return entries


def ledger_totals(path: str | Path, run_id: str | None = None) -> LedgerTotals:
    """Totale del registro, o della sola run `run_id`: costo reale, prenotazioni aperte al loro
    massimo. Le righe scritte prima delle etichette di run contano solo nel totale."""
    reserved: dict[str, float] = {}
    settled: dict[str, float] = {}
    purposes: dict[str, str] = {}
    file = Path(path)
    for entry in ledger_entries(file.read_text(encoding="utf-8") if file.is_file() else ""):
        if run_id is not None and entry.get("run") != run_id:
            continue
        (reserved if entry["type"] == "reserve" else settled)[entry["id"]] = entry["usd"]
        if entry["type"] == "reserve":
            purposes[entry["id"]] = str(entry.get("purpose") or "?")
    spent: dict[str, float] = {}
    for rid, est in reserved.items():
        spent[purposes[rid]] = spent.get(purposes[rid], 0.0) + settled.get(rid, est)
    guessed = [est for rid, est in reserved.items() if est and settled.get(rid) == est]
    return LedgerTotals(usd=sum(spent.values()), by_purpose=spent, guessed=len(guessed),
                        guessed_usd=sum(guessed),
                        calls=len(reserved),
                        open_reservations=sum(rid not in settled for rid in reserved),
                        refused=sum(settled.get(rid) == 0 for rid in reserved))


_THREAD_LOCKS: dict[str, threading.Lock] = {}
_THREAD_LOCKS_GUARD = threading.Lock()


def _thread_lock(path: Path | None) -> threading.Lock:
    """Un lock per file, condiviso dai client dello stesso processo; uno proprio senza file."""
    if path is None:
        return threading.Lock()
    with _THREAD_LOCKS_GUARD:
        return _THREAD_LOCKS.setdefault(str(path.resolve()), threading.Lock())


@contextlib.contextmanager
def _file_lock(path: Path) -> Iterator[None]:
    """Lock esclusivo tra processi su `<registro>.lock` (rilasciato dal sistema se il processo
    muore). Su un file system di rete serve il supporto ai lock (per esempio EFS)."""
    lock_path = path.with_name(path.name + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        if sys.platform == "win32":
            import msvcrt
            contended = {getattr(errno, "EDEADLOCK", errno.EDEADLK), errno.EDEADLK}
            while True:
                try:
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_LOCK, 1)  # riprova da solo per circa 10 s
                    break
                except OSError as exc:
                    if exc.errno not in contended:
                        raise  # volume senza lock o altro guasto: si fallisce, mai attesa infinita
            try:
                yield
            finally:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


# --- Client -------------------------------------------------------------------------------------


class ModelClient:
    """Client del modello: invia richieste con tentativi, controllo spesa e schema."""

    def __init__(self, runtime: ModelRuntime, settings: ModelSettings, *,
                 sleep: Callable[[float], None] = time.sleep,
                 log: logging.Logger | None = None,
                 spread: Callable[[float, str], float] = lambda wait, kind: wait,
                 busy_attempts: int = 0, remember: bool = False) -> None:
        self._runtime = runtime
        self._settings = settings
        self._sleep = sleep
        self._spread = spread
        # I tentativi quando il servizio dice «troppe richieste»; per gli altri guasti i soliti.
        self._busy_attempts = max(busy_attempts, settings.max_attempts)
        # Bedrock ricorda per qualche minuto istruzioni e forma della risposta, uguali ogni volta.
        self._remember = remember
        self._log = log or logger
        self._ledger = _SpendLedger(settings.spend_ledger_path, settings.run_id)
        self.cap_reached = False  # the spend cap refused a call: the answers are incomplete
        self.cost_usd = 0.0  # spent by this client since it was made
        self._cost_lock = threading.Lock()
        self.answers: AnswerBook | None = None  # the paid answers of the document being read

    @classmethod
    def from_settings(cls, settings: ModelSettings) -> Self:
        """Crea il client collegato al servizio reale usando le impostazioni date. Senza regione
        nelle impostazioni usa INGESTION_MODEL_REGION (strumenti locali); senza nessuna delle
        due si ferma con il nome della variabile."""
        region = settings.region or (os.environ.get("INGESTION_MODEL_REGION") or "").strip()
        if not region:
            raise ModelSettingsError("missing INGESTION_MODEL_REGION")
        if not region.startswith("eu-"):
            raise ModelSettingsError("invalid INGESTION_MODEL_REGION")
        import boto3  # lazy: the module must import without boto3 and without network
        from botocore.config import Config

        for name in _QUIET_LOGGERS:
            lib = logging.getLogger(name)
            if lib.getEffectiveLevel() < logging.WARNING:
                lib.setLevel(logging.WARNING)
        config = Config(
            retries={"total_max_attempts": 1, "mode": "standard"},
            read_timeout=settings.read_timeout_s,
            connect_timeout=settings.connect_timeout_s,
            max_pool_connections=CONNECTIONS)
        runtime = boto3.client("bedrock-runtime", region_name=region, config=config)
        return cls(runtime, settings, spread=_spread_wait, busy_attempts=BUSY_ATTEMPTS,
                   remember=True)

    # --- richieste ---

    def _build(self, request: ModelRequest, schema: type[BaseModel] | None,
               retry_errors: list[dict[str, str]] | None) -> dict[str, Any]:
        messages = [_message_to_wire(m) for m in request.messages]
        if retry_errors is not None:
            lines = [_SCHEMA_RETRY_TEXT] + [
                f"- path={e['loc'] or '(root)'} type={e['type']}" for e in retry_errors]
            block = {"text": "\n".join(lines)}
            if messages and messages[-1]["role"] == "user":
                messages[-1]["content"].append(block)
            else:
                messages.append({"role": "user", "content": [block]})
        kwargs: dict[str, Any] = {
            "modelId": self._settings.model_id,
            "messages": messages,
            "inferenceConfig": {"maxTokens": min(
                self._settings.max_tokens, request.answer_tokens or self._settings.max_tokens)},
        }
        system_parts = [request.system] if request.system else []
        if schema is not None:
            system_parts.append(_TOOL_INSTRUCTION)
            kwargs["toolConfig"] = {
                "tools": [{"toolSpec": {
                    "name": _TOOL_NAME,
                    "description": "Return the structured result.",
                    "inputSchema": {"json": schema.model_json_schema()}}}],
                "toolChoice": {"auto": {}},
            }
        if system_parts:
            kwargs["system"] = [{"text": "\n\n".join(system_parts)}]
            if self._remember:
                kwargs["system"].append(_REMEMBER)
        if self._settings.effort is not None and _is_gen55(self._settings.model_id):
            kwargs["additionalModelRequestFields"] = {
                "output_config": {"effort": self._settings.effort}}
        return kwargs

    def _reserve(self, estimate: float, purpose: str) -> str | None:
        """La prenotazione della spesa; se il tetto è pieno solo di prenotazioni, si aspetta."""
        cap = self._settings.spend_cap_usd
        for _ in range(_CAP_WAITS):
            reservation = self._ledger.reserve(estimate, cap, purpose)
            if reservation is not None or not self._ledger.only_waiting(estimate, cap):
                return reservation
            self._sleep(_CAP_WAIT_SECONDS)
        return self._ledger.reserve(estimate, cap, purpose)

    def _converse_with_retries(self, kwargs: dict[str, Any], *, base_calls: int = 0,
                               purpose: str = "", schema_attempt: int = 0
                               ) -> tuple[dict, int]:
        """Una sola chiamata logica con i tentativi tecnici; ritorna (risposta, chiamate)."""
        s = self._settings
        attempt = others = 0  # `others`: i guasti che non sono «troppe richieste»
        plain = False
        while True:
            attempt += 1
            estimate = _estimate_usd(kwargs)
            reservation = self._reserve(estimate, f"{purpose} {s.model_id.rpartition('.')[2]}")
            if reservation is None:
                self.cap_reached = True
                self._record(logging.ERROR, "model spend cap reached", {
                    "purpose": purpose, "model_id": s.model_id, "attempt": attempt,
                    "schema_attempt": schema_attempt, "cap_usd": s.spend_cap_usd})
                raise ModelPermanentError("cost_cap", base_calls + attempt - 1)
            started = time.monotonic()
            failure: BaseException | None = None
            response: dict = {}
            try:
                response = self._runtime.converse(**kwargs)
            except Exception as exc:  # noqa: BLE001 - classified by name below, never logged
                failure = exc
            duration_ms = int((time.monotonic() - started) * 1000)
            if failure is None:
                usage = response.get("usage")
                if (isinstance(usage, dict) and "inputTokens" in usage
                        and "outputTokens" in usage):
                    new, *remembered = _tokens_in(usage)
                    self._settle(reservation, _cost_usd(
                        s.model_id, new, int(usage["outputTokens"]), *remembered))
                    if plain:
                        self._remember = False
                else:  # costo reale ignoto: resta la stima, mai 0
                    self._settle(reservation, estimate)
            else:  # timeout, 5xx and unknown errors may still be billed: keep the estimate
                free = (classify_error(failure) in _NOT_BILLED
                        or _error_name(failure) in _NOT_SENT)
                self._settle(reservation, 0.0 if free else estimate)
            fields: dict[str, Any] = {
                "purpose": purpose, "model_id": s.model_id, "attempt": attempt,
                "schema_attempt": schema_attempt, "duration_ms": duration_ms}
            if failure is None:
                usage = response.get("usage", {})
                self._record(logging.INFO, "model call ok", fields | {
                    "input_tokens": sum(_tokens_in(usage)),
                    **({"remembered_tokens": usage["cacheReadInputTokens"]}
                       if usage.get("cacheReadInputTokens") else {}),
                    "output_tokens": int(usage.get("outputTokens", 0))})
                return response, attempt
            kind = classify_error(failure)
            fields["error"] = _loggable_name(failure)
            if kind is None:
                self._record(logging.ERROR, "model call unclassified error", fields)
                raise failure  # bug: not retried, not converted (DI04-7)
            fields["kind"] = kind
            if kind == "invalid_request" and _REMEMBER in kwargs.get("system", []):
                # Forse questo modello non sa ricordare: si richiede senza, e se va bene basta così.
                self._record(logging.WARNING, "model call without remembered text", fields)
                kwargs = kwargs | {"system": [b for b in kwargs["system"] if b != _REMEMBER]}
                plain = True
                continue
            if kind in _PERMANENT:
                self._record(logging.WARNING, "model call permanent error", fields)
                raise ModelPermanentError(kind, base_calls + attempt)
            others += kind != "rate_limit"
            if others < s.max_attempts and attempt < self._busy_attempts:
                wait = self._spread(
                    min(s.backoff_max_s, s.backoff_base_s * s.backoff_factor ** (attempt - 1)),
                    kind)
                self._record(logging.WARNING, "model call temporary error", fields | {
                    "wait_s": wait})
                self._sleep(wait)
            else:
                self._record(logging.WARNING, "model call temporary error", fields)
                raise ModelTemporaryError(kind, base_calls + attempt)

    def _settle(self, reservation: str, usd: float) -> None:
        self._ledger.settle(reservation, usd)
        with self._cost_lock:
            self.cost_usd += usd

    def _record(self, level: int, message: str, fields: dict[str, Any]) -> None:
        self._log.log(level, "%s", message, extra={**(_CALL_CONTEXT.get() or {}), **fields})

    # --- uscita ---

    def call_text(self, request: ModelRequest) -> ModelResult[str]:
        """Invia la richiesta e restituisce la risposta come testo."""
        kwargs = self._build(request, None, None)
        response, calls = self._converse_with_retries(kwargs, purpose=request.purpose)
        _check_stop(response, calls)
        blocks = [b["text"] for b in _content(response) if "text" in b]
        if not blocks:
            raise ModelPermanentError("empty_output", calls)
        text = "".join(blocks)
        return ModelResult(value=text, usage=_usage(response, calls))

    def call_json[T: BaseModel](
            self, request: ModelRequest, schema: type[T]) -> ModelResult[T]:
        """Invia la richiesta e restituisce la risposta convalidata dallo schema dato. Una
        risposta già pagata in un giro rimasto a metà non si richiede."""
        book = self.answers
        if book is None:
            return self._ask_json(request, schema)[0]
        name, stored = book.ask(request_key(self._build(request, schema, None)))
        value = None if stored is None else _validated(stored, schema)[0]
        if stored is not None and value is not None:
            payload = stored
            result: ModelResult[T] = ModelResult(value=value, usage=ModelUsage(
                input_tokens=0, output_tokens=0, calls=0))
        else:
            try:
                result, payload = self._ask_json(request, schema)
            except Exception:
                book.failed = True
                raise
        where = call_context_fields()
        page = where.get("page")
        book.keep(name, payload, where.get("pages", []) if page is None else [page])
        return result

    def _ask_json[T: BaseModel](
            self, request: ModelRequest, schema: type[T]) -> tuple[ModelResult[T], dict]:
        """La risposta convalidata e com'era scritta."""
        calls = 0
        tokens_in = tokens_out = 0
        retry_errors: list[dict[str, str]] | None = None
        for schema_attempt in range(1 + self._settings.schema_retries):
            kwargs = self._build(request, schema, retry_errors)
            response, used = self._converse_with_retries(
                kwargs, base_calls=calls, purpose=request.purpose, schema_attempt=schema_attempt)
            if request.answer_tokens is not None and response.get("stopReason") == "max_tokens":
                # Una risposta più lunga del solito: si richiede una volta con tutto lo spazio.
                self._record(logging.WARNING, "model answer longer than expected", {
                    "purpose": request.purpose, "model_id": self._settings.model_id})
                spent = response.get("usage", {})
                tokens_in += sum(_tokens_in(spent))
                tokens_out += int(spent.get("outputTokens", 0))
                calls += used
                request = request.model_copy(update={"answer_tokens": None})
                response, used = self._converse_with_retries(
                    self._build(request, schema, retry_errors), base_calls=calls,
                    purpose=request.purpose, schema_attempt=schema_attempt)
            calls += used
            _check_stop(response, calls)
            usage = response.get("usage", {})
            tokens_in += sum(_tokens_in(usage))
            tokens_out += int(usage.get("outputTokens", 0))
            payload = _tool_input(response)
            value, errors = _parse(response, schema)
            if value is not None and payload is not None:
                return ModelResult(
                    value=value,
                    usage=ModelUsage(input_tokens=tokens_in, output_tokens=tokens_out,
                                     calls=calls)), payload
            retry_errors = errors
            self._record(logging.WARNING, "model output outside schema", {
                "purpose": request.purpose, "model_id": self._settings.model_id,
                "schema_attempt": schema_attempt, "schema_errors": len(errors),
                "schema_paths": [e["loc"] for e in errors]})
        raise ModelSchemaError(calls, retry_errors or [])


# --- Funzioni di supporto -----------------------------------------------------------------------


def _spread_wait(wait: float, kind: str) -> float:
    """Attesa un po' a caso, così i processi non riprovano tutti insieme; più lunga se il servizio
    dice «troppe richieste», che passa solo aspettando."""
    return wait * (4 if kind == "rate_limit" else 1) * random.uniform(1, 2)


def _is_gen55(model_id: str) -> bool:
    """Sonnet 5.5 and Haiku 5.5 take effort in output_config (same rule as I19)."""
    return any(f"claude-{tag}" in model_id for tag in _GEN55)


def _message_to_wire(message: ModelMessage) -> dict[str, Any]:
    content: list[dict[str, Any]] = []
    for block in message.blocks:
        if isinstance(block, ModelText):
            content.append({"text": block.text})
        else:
            content.append({"image": {"format": block.format, "source": {"bytes": block.data}}})
    return {"role": message.role, "content": content}


def _content(response: dict) -> list[dict]:
    return response.get("output", {}).get("message", {}).get("content", [])


def _usage(response: dict, calls: int) -> ModelUsage:
    usage = response.get("usage", {})
    return ModelUsage(input_tokens=sum(_tokens_in(usage)),
                      output_tokens=int(usage.get("outputTokens", 0)), calls=calls)


def _check_stop(response: dict, calls: int) -> None:
    stop = response.get("stopReason")
    if stop in _REFUSAL_STOPS:
        raise ModelPermanentError("refusal", calls)
    if stop == "max_tokens":
        raise ModelPermanentError("truncated", calls)


def _declared_names(node: Any) -> frozenset[str]:
    """Field names declared anywhere in a JSON schema (the only names allowed in a path)."""
    names: set[str] = set()
    if isinstance(node, dict):
        props = node.get("properties")
        if isinstance(props, dict):
            names.update(k for k in props if isinstance(k, str))
        for value in node.values():
            names |= _declared_names(value)
    elif isinstance(node, list):
        for value in node:
            names |= _declared_names(value)
    return frozenset(names)


def _safe_loc(loc: tuple, declared: frozenset[str]) -> str:
    """Integer indexes and declared field names only; any other key (extra, dict key, union
    tag) may come from the document and becomes '*'."""
    parts = []
    for part in loc:
        if isinstance(part, int) and not isinstance(part, bool):
            parts.append(str(part))
        elif isinstance(part, str) and part in declared:
            parts.append(part)
        else:
            parts.append("*")
    return ".".join(parts)


def _tool_uses(response: dict) -> list[dict]:
    return [b["toolUse"] for b in _content(response)
            if "toolUse" in b and b["toolUse"].get("name") == _TOOL_NAME]


def _tool_input(response: dict) -> dict | None:
    uses = _tool_uses(response)
    payload = uses[0].get("input") if uses else None
    return payload if isinstance(payload, dict) else None


def _parse[T: BaseModel](
        response: dict, schema: type[T]) -> tuple[T | None, list[dict[str, str]]]:
    if not _tool_uses(response):
        return None, [{"loc": "", "type": "missing_tool_use"}]
    payload = _tool_input(response)
    if payload is None:
        return None, [{"loc": "", "type": "bad_tool_input"}]
    return _validated(payload, schema)


def _validated[T: BaseModel](
        payload: dict, schema: type[T]) -> tuple[T | None, list[dict[str, str]]]:
    errors: list[dict[str, str]] | None = None
    value: T | None = None
    declared = _declared_names(schema.model_json_schema())
    try:
        value = schema.model_validate(payload)
    except ValidationError as exc:
        # only path and type: input and msg may carry document text
        errors = [{"loc": _safe_loc(e["loc"], declared), "type": str(e["type"])}
                  for e in exc.errors()]
    return value, errors or []
