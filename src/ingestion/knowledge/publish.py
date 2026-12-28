"""Pubblicazione di un indice come fotografia completa con puntatore.

    <radice>/current.json        {"format": 1, "version": ..., "path": "v/<versione>/", ...}
    <radice>/v/<versione>/...    i file dell'indice
    <radice>/locks/<versione>.json  lucchetto della versione (If-None-Match), mai cancellato

Chi legge (cycle-validation-v2) apre `current.json` e legge la cartella indicata da `path`,
relativo alla cartella del puntatore. Il puntatore si sposta solo dopo che tutti i file della
nuova versione sono scritti e ritrovati nell'elenco, con una scrittura condizionata: due giri
contemporanei non si sovrascrivono. Nulla si cancella: una versione scritta a metà dopo un
errore resta dov'è e il puntatore non la vede.
"""

import json
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Any, Literal

from ingestion.knowledge.build import DOCUMENT_FILES, KnowledgeIndex, dump_json
from ingestion.knowledge.stores import Store

POINTER = "current.json"
LOCKS = "locks/"
# Written by a person: {"version": "<current version>"} lets one drop through. Publishing changes
# the current version, so the consent ends by itself and nothing has to be deleted.
CONSENT = "accept_drop.json"
# Written by `index --to`: while {"held": true} no run moves the pointer.
HOLD = "hold.json"
MIN_MISSING = 5
COUNTS = ("documents", "tasks", "tags", "sheets", "dr")
Status = Literal["published", "unchanged", "drop_blocked", "empty_blocked", "pointer_conflict",
                 "held"]


@dataclass(frozen=True)
class PublishResult:
    """Esito di una pubblicazione: stato, versione nuova e precedente, documenti."""

    status: Status
    version: str | None
    previous: str | None
    documents: int
    # drop_blocked: the groups that dropped, as (name, before, after).
    drops: tuple[tuple[str, int, int], ...] = ()


@dataclass(frozen=True)
class _Pointer:
    version: str
    fingerprint: str
    documents: int
    tasks: int
    # Un puntatore scritto prima che ci fossero vale 0: non blocca nulla.
    tags: int
    sheets: int
    dr: int
    history: list[str]
    etag: str


def _read_pointer(store: Store, key: str) -> _Pointer | None:
    found = store.read(key)
    if found is None:
        return None
    data, etag = found
    try:
        loaded: Any = json.loads(data)
        return _Pointer(
            version=str(loaded["version"]),
            fingerprint=str(loaded.get("fingerprint", "")),
            documents=int(loaded.get("documents", 0)),
            tasks=int(loaded.get("tasks", 0)),
            tags=int(loaded.get("tags", 0)),
            sheets=int(loaded.get("sheets", 0)),
            dr=int(loaded.get("dr", 0)),
            history=[str(item) for item in loaded.get("history", [loaded["version"]])],
            etag=etag,
        )
    except (json.JSONDecodeError, UnicodeDecodeError, KeyError, TypeError, ValueError) as exc:
        raise ValueError("pointer_invalid") from exc


def _dropped_too_much(before: int, after: int, max_drop_percent: int) -> bool:
    """Over the percentage and at least `MIN_MISSING` entries missing: 8 of 9 is normal life.
    A group that empties or loses more than half stops whatever its size."""
    if after * 100 >= before * (100 - max_drop_percent):
        return False
    return before - after >= MIN_MISSING or after == 0 or after * 2 < before


def _drops(current: _Pointer, index: KnowledgeIndex, max_drop_percent: int
           ) -> tuple[tuple[str, int, int], ...]:
    counts = ((name, getattr(current, name), getattr(index, name))
              for name in COUNTS)
    return tuple(row for row in counts if _dropped_too_much(row[1], row[2], max_drop_percent))


def _consent(store: Store, root: str, version: str) -> bool:
    found = store.read(root + CONSENT)
    if found is None:
        return False
    try:
        loaded = json.loads(found[0])
    except ValueError:
        return False
    return isinstance(loaded, dict) and loaded.get("version") == version


def is_held(store: Store, root: str) -> bool:
    """A person put an older version back: the runs leave it there. An unreadable file holds."""
    found = store.read(root + HOLD)
    if found is None:
        return False
    try:
        loaded = json.loads(found[0])
    except ValueError:
        return True
    return not (isinstance(loaded, dict) and loaded.get("held") is False)


def pointer_json(program: str, version: str, fingerprint: str, counts: Mapping[str, int],
                 history: Sequence[str]) -> bytes:
    """`current.json` for a version; `history` starts with the version itself."""
    return dump_json({"format": 1, "program": program, "version": version,
                      "path": f"v/{version}/", "fingerprint": fingerprint,
                      **{name: counts[name] for name in COUNTS}, "history": list(history)})


def publish_index(
    store: Store,
    root: str,
    index: KnowledgeIndex,
    *,
    max_drop_percent: int = 10,
    keep: int = 3,
    workers: int = 8,
) -> PublishResult:
    """Pubblica `index` sotto `root` (per esempio `knowledge/civil/`).

    - `empty_blocked`: l'indice non ha documenti, non si scrive nulla (anche al primo giro);
    - `unchanged`: la versione corrente ha lo stesso contenuto, non si scrive nulla;
    - `drop_blocked`: documenti, task, targhe, schede o DR calano oltre `max_drop_percent` (e
      mancano almeno 5 voci, o più di metà): non si scrive nulla, finché una persona non
      acconsente (`accept_drop.json`, vale una volta);
    - `held`: una persona ha rimesso una versione vecchia (`index --to`): resta quella;
    - `pointer_conflict`: un altro giro ha spostato il puntatore nel frattempo; la versione
      scritta resta orfana e non viene letta da nessuno;
    - `published`: puntatore spostato sulla nuova versione.

    Prima di scrivere si prende il lucchetto della versione (`If-None-Match`): due giri con la
    stessa versione non scrivono insieme e una versione già scritta non si riscrive
    (ValueError `version_locked`). I file si caricano in parallelo (`workers` alla volta); il
    manifest (o il catalogo) dopo tutti gli altri; poi si controlla che l'elenco della versione
    contenga esattamente i file dell'indice (ValueError `version_incomplete`) e solo allora si
    sposta il puntatore. `keep` è la lunghezza della storia nel puntatore.
    """
    if keep < 1:
        raise ValueError("keep: almeno 1")
    root = root.rstrip("/") + "/"
    pointer_key = root + POINTER
    current = _read_pointer(store, pointer_key)
    previous = current.version if current else None

    if index.documents == 0:
        return PublishResult("empty_blocked", previous, previous, 0)
    if current and current.fingerprint == index.fingerprint:
        return PublishResult("unchanged", current.version, previous, index.documents)
    if is_held(store, root):
        return PublishResult("held", previous, previous, index.documents)
    drops = _drops(current, index, max_drop_percent) if current else ()
    if current and drops and not _consent(store, root, current.version):
        return PublishResult("drop_blocked", current.version, previous, index.documents, drops)

    folder = f"v/{index.version}/"
    lock = dump_json({"version": index.version, "fingerprint": index.fingerprint})
    if not store.write_if_absent(f"{root}{LOCKS}{index.version}.json", lock):
        raise ValueError(f"version_locked:{index.version}")
    existing, _ = store.list_keys(root + folder)
    if existing:
        raise ValueError(f"version_exists:{index.version}")

    last = DOCUMENT_FILES[index.program]
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for _ in pool.map(
            lambda path: store.write(root + folder + path, index.files[path]),
            sorted(path for path in index.files if path != last),
        ):
            pass
    store.write(root + folder + last, index.files[last])
    _check_complete(store, root + folder, index)

    history = [index.version, *(current.history if current else [])]
    pointer = pointer_json(index.program, index.version, index.fingerprint,
                           {name: getattr(index, name) for name in COUNTS}, history[:keep])
    moved = (
        store.write_if_match(pointer_key, pointer, current.etag)
        if current
        else store.write_if_absent(pointer_key, pointer)
    )
    if not moved:
        return PublishResult("pointer_conflict", None, previous, index.documents)
    return PublishResult("published", index.version, previous, index.documents)


def _check_complete(store: Store, prefix: str, index: KnowledgeIndex) -> None:
    """The version folder must list exactly the files of the index before the pointer moves."""
    keys, complete = store.list_keys(prefix)
    if not complete or {key[len(prefix):] for key in keys} != set(index.files):
        raise ValueError(f"version_incomplete:{index.version}")
