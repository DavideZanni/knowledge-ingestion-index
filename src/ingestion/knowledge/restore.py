"""Tornare a un indice di prima, e gli altri due gesti che decide una persona.

    knowledge/<programma>/hold.json         {"held": true, ...}: i giri non toccano il puntatore
    knowledge/<programma>/accept_drop.json  {"version": ...}: un calo può passare, una volta

Non si cancella e non si riscrive nessuna versione: si sposta solo `current.json`, dopo aver
riletto tutti i file della versione e ricontrollato la loro impronta.
"""

import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any

from ingestion.knowledge.build import DOCUMENT_FILES, dump_json, files_fingerprint
from ingestion.knowledge.publish import CONSENT, HOLD, LOCKS, POINTER, is_held, pointer_json
from ingestion.knowledge.run import (
    READERS,
    OutputStoreAdapter,
    RunStore,
    index_page_key,
    knowledge_root,
)

HISTORY = 5


class IndexCare:
    """L'indice di un programma. `confirmed=False` controlla tutto e non scrive niente; gli errori
    sono ValueError con un codice."""

    def __init__(self, store: RunStore, program: str, clock: Callable[[], datetime]) -> None:
        self._store = OutputStoreAdapter(store)
        self._program = program
        self._root = knowledge_root(program) + "/"
        self._clock = clock

    def _json(self, name: str) -> tuple[dict[str, Any], str] | None:
        found = self._store.read(self._root + name)
        if found is None:
            return None
        try:
            loaded = json.loads(found[0])
        except ValueError:
            loaded = None
        if not isinstance(loaded, dict):
            raise ValueError(f"unreadable:{name}")
        return loaded, found[1]

    def _pointer(self) -> tuple[dict[str, Any], str]:
        pointer = self._json(POINTER)
        if pointer is None:
            raise ValueError("no_index")
        return pointer

    def state(self) -> dict[str, Any]:
        """Versione in uso, quelle di prima e se è ferma."""
        pointer, _etag = self._pointer()
        return {"program": self._program, "version": pointer.get("version"),
                "documents": pointer.get("documents", 0), "tasks": pointer.get("tasks", 0),
                "history": pointer.get("history", []), "held": is_held(self._store, self._root)}

    def _write(self, name: str, **fields: Any) -> None:
        now = self._clock().isoformat(timespec="seconds")
        self._store.write(self._root + name, dump_json({**fields, "at": now}))

    def restore(self, version: str, *, confirmed: bool) -> bool:
        """Rimette in uso `version` e ferma l'indice. False se manca la conferma."""
        pointer, etag = self._pointer()
        fingerprint, counts = self._whole(version)
        if not confirmed:
            return False
        # Prima il fermo: un giro che pubblica adesso non deve rimettere avanti l'indice.
        self._write(HOLD, held=True, version=version, before=pointer.get("version"))
        history = [version, *(v for v in pointer.get("history", []) if v != version)]
        moved = self._store.write_if_match(self._root + POINTER, pointer_json(
            self._program, version, fingerprint, counts, history[:HISTORY]), etag)
        if not moved:
            raise ValueError("pointer_conflict")
        # La pagina dell'indice torna quella del giro che l'aveva pubblicato (stesso numero).
        page = self._store.read(f"reports/{self._program}/runs/{version}/knowledge.md")
        if page is not None:
            self._store.write(index_page_key(self._program), page[0])
        return True

    def release(self, *, confirmed: bool) -> bool:
        """Toglie il fermo: il prossimo giro pubblica di nuovo."""
        if confirmed:
            self._write(HOLD, held=False)
        return confirmed

    def accept_drop(self, *, confirmed: bool) -> bool:
        """Il prossimo giro può pubblicare un indice più piccolo di quello in uso adesso."""
        pointer, _etag = self._pointer()
        if confirmed:
            self._write(CONSENT, version=pointer["version"])
        return confirmed

    def _whole(self, version: str) -> tuple[str, dict[str, int]]:
        """Impronta e conteggi di una versione scritta tutta e mai cambiata."""
        lock = self._json(f"{LOCKS}{version}.json") if "/" not in version else None
        if lock is None:
            raise ValueError("version_unknown")
        folder = f"{self._root}v/{version}/"
        keys, complete = self._store.list_keys(folder)
        with ThreadPoolExecutor(READERS) as pool:
            found = list(pool.map(self._store.read, keys))
        files = {key[len(folder):]: item[0] for key, item in zip(keys, found, strict=True)
                 if item is not None}
        if not complete or DOCUMENT_FILES[self._program] not in files:
            raise ValueError("version_incomplete")
        if files_fingerprint(files) != lock[0].get("fingerprint"):
            raise ValueError("version_changed")
        return lock[0]["fingerprint"], _counts(self._program, files)


def _counts(program: str, files: dict[str, bytes]) -> dict[str, int]:
    def size(name: str) -> int:
        return len(json.loads(files[name])) if name in files else 0

    if program == "ej200":
        return {"documents": size("catalog.json"), "tasks": 0, "tags": 0, "sheets": 0, "dr": 0}
    return {"documents": len(json.loads(files["manifest.json"])["documents"]),
            "tasks": size("tasks.json"), "tags": size("machine_tags.json"),
            "sheets": size("process_sheets.json"), "dr": size("dr_recommendations.json")}
