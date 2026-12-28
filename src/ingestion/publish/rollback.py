"""Ritorno a una fotografia precedente, fermo e piano di pulizia (I11, spec §2.6-2.7).

Il rollback non cancella e non modifica fotografie ne' estrazioni: scrive solo il fermo, il
puntatore (con scrittura condizionata) e un registro, tutti oggetti nuovi tranne il puntatore.
La porta `ObjectStore` non ha `delete` (M5 no): `plan_prune` calcola e non esegue; solo il fermo
si toglie, e solo se lo store offre `delete` (`release_hold`). Messaggi e registro portano id,
chi, codice di motivo da elenco chiuso e ora, mai testo libero.
"""

import hashlib
import json
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import ValidationError

from ingestion.models import Contract, Program
from ingestion.publish import snapshot as snap
from ingestion.publish.snapshot import (
    CheckOutcome,
    ObjectStore,
    PointerConflictError,
    PointerFile,
    SnapshotWriteError,
)

REASON_CODES = ("regression", "wrong_content", "unplanned_removal", "operator_request")
REASON_TARGET_INVALID = "rollback_target_invalid"
DEFAULT_KEEP = 20
_HISTORY, _ROLLBACKS, _RELEASES = "history", "rollbacks", "hold_releases"
_NOT_SNAPSHOTS = frozenset({_HISTORY, _ROLLBACKS, _RELEASES})


class RollbackTargetError(Exception):
    """Destinazione non valida: il puntatore non si sposta. Porta solo id e nome del controllo."""

    reason = REASON_TARGET_INVALID

    def __init__(self, snapshot: str | None, check: str):
        self.snapshot, self.check = snapshot, check
        super().__init__(f"rollback target {snapshot or '-'} invalid: {check}")


class HoldReleaseUnsupportedError(Exception):
    """Lo store non sa cancellare il fermo: la porta di produzione non ha `delete`."""


class RollbackResult(Contract):
    """Esito di un ripristino (rollback) dello snapshot."""

    status: Literal["rolled_back", "noop", "refused"]
    from_snapshot: str | None
    to_snapshot: str | None
    checks: list[CheckOutcome]
    verified: bool


class PrunePlan(Contract):
    """Piano di pulizia: snapshot da tenere e da eliminare."""

    keep: list[str]
    delete: list[str]
    orphans: list[str]
    listing_complete: bool = True


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def snapshot_ids(keys: Iterable[str], base: str) -> set[str]:
    """Id delle fotografie sotto `base`: esclude puntatore, fermo, marcatori e registri."""
    prefix = f"{base}/"
    found: set[str] = set()
    for key in keys:
        if not key.startswith(prefix):
            continue
        head, sep, _ = key[len(prefix):].partition("/")
        if sep and head and head not in _NOT_SNAPSHOTS:
            found.add(head)
    return found


def _json(store: ObjectStore, key: str) -> dict[str, Any] | None:
    stored = store.get(key)
    if stored is None:
        return None
    try:
        value = json.loads(stored.data)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _read_pointer(store: ObjectStore, key: str) -> tuple[str, str] | None:
    stored = store.get(key)
    if stored is None:
        return None
    try:
        return PointerFile.model_validate_json(stored.data).snapshot, stored.etag
    except ValidationError:
        return None


def rollback(store: ObjectStore, *, prefix: str, program: Program, to: str | None = None,
             max_drop_percent: float = snap.DEFAULT_MAX_DROP_PERCENT,
             clock: Callable[[], datetime], requested_by: str, reason_code: str,
             allow_unmarked: bool = False) -> RollbackResult:
    """Riporta il programma a uno snapshot precedente (per default il precedente).

    Riceve store, programma, chi lo chiede e il motivo; restituisce l'esito.
    """
    if not requested_by.strip():
        raise ValueError("requested_by must not be empty")
    if reason_code not in REASON_CODES:
        raise ValueError("reason_code is not in the closed list")
    base = snap.kb_prefix(prefix, program)
    pointer_key = f"{base}/{snap.POINTER_NAME}"

    # 1. corrente ed etag
    read = _read_pointer(store, pointer_key)
    if read is None:
        raise RollbackTargetError(None, "current_pointer")
    current, etag = read

    # 2. destinazione: la precedente nella catena dei marcatori, o un id marcato
    if to is None:
        marker = _json(store, f"{base}/{_HISTORY}/{current}.json")
        if marker is None:
            raise RollbackTargetError(current, "no_marker")
        target = marker.get("previous")
        if not isinstance(target, str) or not target:
            raise RollbackTargetError(current, "no_previous")
    else:
        target = to
        if (target != current and not allow_unmarked
                and _json(store, f"{base}/{_HISTORY}/{target}.json") is None):
            raise RollbackTargetError(target, "not_marked")

    # 3. riverifica della destinazione (il calo non si applica: e' un contenuto gia' valido)
    def verify() -> list[CheckOutcome]:
        return snap.verify_snapshot(store, f"{base}/{target}", program=program,
                                    previous_entries=[], deleted_keys=frozenset(),
                                    max_drop_percent=max_drop_percent)

    checks = verify()
    blocking = [c for c in checks if c.level == "blocco"]
    if blocking:
        raise RollbackTargetError(target, blocking[0].name)
    if target == current:
        return RollbackResult(status="noop", from_snapshot=current, to_snapshot=current,
                              checks=checks, verified=True)

    # 4. fermo, 5. puntatore con scrittura condizionata (nessun nuovo tentativo)
    now = clock()
    record = {"from": current, "to": target, "requested_by": requested_by,
              "reason_code": reason_code, "at": _iso(now)}
    hold_key = f"{base}/{snap.HOLD_NAME}"
    try:
        store.put_if_absent(hold_key, snap._dump(record))  # `None`: gia' fermo, resta com'e'
    except Exception:
        raise SnapshotWriteError(hold_key) from None
    try:
        moved = store.put_if_match(pointer_key, snap._dump({"snapshot": target,
                                                            "etag_prev": etag}), etag)
    except Exception:
        raise SnapshotWriteError(pointer_key) from None
    if moved is None:
        raise PointerConflictError(pointer_key)

    # 6. rilettura e verifica
    after = _read_pointer(store, pointer_key)
    after_checks = verify()
    verified = (after is not None and after[0] == target
                and all(c.level != "blocco" for c in after_checks))
    checks = after_checks
    if not verified:
        checks = [*checks, CheckOutcome(name="rollback_verify", level="blocco",
                                        reason=REASON_TARGET_INVALID,
                                        detail="pointer or snapshot not as expected after move")]

    # 7. registro: un guasto non annulla il rollback, resta visibile
    ledger_key = f"{base}/{_ROLLBACKS}/{now.astimezone(UTC):%Y%m%dT%H%M%SZ}-{current}-{target}.json"
    try:
        store.put_if_absent(ledger_key, snap._dump({"kind": "rollback", **record}))
    except Exception:
        checks = [*checks, CheckOutcome(name="rollback_ledger", level="solo_report",
                                        reason="ledger_write_failed",
                                        detail="rollback ledger not written")]
    return RollbackResult(status="rolled_back", from_snapshot=current, to_snapshot=target,
                          checks=checks, verified=verified)


def release_hold(store: ObjectStore, *, prefix: str, program: Program,
                 clock: Callable[[], datetime], released_by: str) -> bool:
    """Toglie il fermo (azione di una persona). `False` se non c'era. Serve `store.delete`."""
    if not released_by.strip():
        raise ValueError("released_by must not be empty")
    base = snap.kb_prefix(prefix, program)
    hold_key = f"{base}/{snap.HOLD_NAME}"
    hold = _json(store, hold_key)
    if store.get(hold_key) is None:
        return False
    delete = getattr(store, "delete", None)
    if delete is None:
        raise HoldReleaseUnsupportedError(hold_key)
    now = clock()
    entry = {"kind": "hold_release", "released_by": released_by, "at": _iso(now),
             "from": (hold or {}).get("from"), "to": (hold or {}).get("to")}
    payload = snap._dump(entry)
    release_prefix = f"{base}/{_RELEASES}/{now.astimezone(UTC):%Y%m%dT%H%M%SZ}"
    key = f"{release_prefix}.json"
    try:
        if store.put_if_absent(key, payload) is None:
            existing = store.get(key)
            if existing is not None and existing.data == payload:
                delete(hold_key)
                return True
            digest = hashlib.sha256(payload).hexdigest()[:12]
            key = f"{release_prefix}-{digest}.json"
            if store.put_if_absent(key, payload) is None:
                existing = store.get(key)
                if existing is None or existing.data != payload:
                    raise SnapshotWriteError(key)
        delete(hold_key)
    except Exception:
        raise SnapshotWriteError(hold_key) from None
    return True


def _last_rollback_target(store: ObjectStore, base: str, keys: list[str]) -> str | None:
    for key in sorted((k for k in keys if k.startswith(f"{base}/{_ROLLBACKS}/")), reverse=True):
        target = (_json(store, key) or {}).get("to")
        if isinstance(target, str):
            return target
    return None


def plan_prune(store: ObjectStore, prefix: str, program: Program,
               keep: int = DEFAULT_KEEP) -> PrunePlan:
    """Cosa si potrebbe cancellare: solo calcolo, nessuna scrittura.

    Si tengono le `keep` fotografie piu' recenti che sono state correnti (quelle con marcatore), la
    corrente e la destinazione dell'ultimo rollback (o del fermo). Le orfane (senza marcatore) si
    segnalano ma non si propongono mai per la cancellazione: potrebbero essere una pubblicazione
    in corso.
    """
    base = snap.kb_prefix(prefix, program)
    listing = store.list(f"{base}/")
    if not listing.complete:
        return PrunePlan(keep=[], delete=[], orphans=[], listing_complete=False)
    ids = snapshot_ids(listing.keys, base)
    marker_prefix = f"{base}/{_HISTORY}/"
    marked = {k.removeprefix(marker_prefix).removesuffix(".json")
              for k in listing.keys if k.startswith(marker_prefix) and k.endswith(".json")}
    protected = set(sorted(marked, reverse=True)[:keep])
    current = _read_pointer(store, f"{base}/{snap.POINTER_NAME}")
    if current is not None:
        protected.add(current[0])
    destination = _last_rollback_target(store, base, listing.keys)
    if destination is None:
        destination = (_json(store, f"{base}/{snap.HOLD_NAME}") or {}).get("to")
    if isinstance(destination, str):
        protected.add(destination)
    return PrunePlan(
        keep=sorted(protected, reverse=True),
        delete=sorted(((marked & ids) - protected), reverse=True),
        orphans=sorted(ids - marked - protected, reverse=True))
