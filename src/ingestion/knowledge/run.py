"""Indice della conoscenza alla fine del giro `run`.

Il giro passa le cartelle dei documenti (`file_ingestion/<programma>/<tipo>/.../<nome>`) che
corrispondono ai file oggi presenti nella sorgente; qui si leggono i loro JSON dallo store, si
costruisce l'indice e lo si pubblica sotto `knowledge/<programma>/` con il puntatore
`current.json`. Nessuna chiamata al modello. Il riepilogo contiene solo codici e conteggi.

Lo store è quello degli output del giro (`get`, `put`, `put_if_absent`, `put_if_match`,
`list`): `OutputStoreAdapter` lo presenta con i cinque metodi che vuole `publish_index`. Non
cancella nulla.
"""

import json
from collections.abc import Collection, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Protocol

from ingestion.document_card import DocumentCard, card_of
from ingestion.knowledge.build import build_index, parse_aliases
from ingestion.knowledge.ingestion import read_ingestion_records
from ingestion.knowledge.publish import publish_index

ALIASES = "aliases.json"
READERS = 10  # JSON letti insieme, quante le connessioni di un client S3


class _Object(Protocol):
    data: bytes
    etag: str


class _Listing(Protocol):
    keys: list[str]
    complete: bool


class RunStore(Protocol):
    """Interfaccia dello store del giro usata dall'indice: legge, scrive ed elenca."""

    def get(self, key: str) -> _Object | None:
        """Restituisce l'oggetto della chiave, o None se non esiste."""
        ...

    def put(self, key: str, data: bytes) -> str:
        """Scrive i byte nella chiave e restituisce l'ETag."""
        ...

    def put_if_absent(self, key: str, data: bytes) -> str | None:
        """Scrive solo se la chiave non esiste; restituisce l'ETag o None."""
        ...

    def put_if_match(self, key: str, data: bytes, etag: str) -> str | None:
        """Scrive solo se l'ETag coincide; restituisce il nuovo ETag o None."""
        ...

    def list(self, prefix: str) -> _Listing:
        """Elenca le chiavi che iniziano con il prefisso."""
        ...


class OutputStoreAdapter:
    """Lo store degli output del giro con l'interfaccia `stores.Store`."""

    def __init__(self, store: RunStore) -> None:
        self._store = store

    def read(self, key: str) -> tuple[bytes, str] | None:
        """Restituisce byte ed ETag della chiave, o None se non esiste."""
        found = self._store.get(key)
        return None if found is None else (found.data, found.etag)

    def write(self, key: str, data: bytes) -> None:
        """Scrive i byte nella chiave."""
        self._store.put(key, data)

    def write_if_match(self, key: str, data: bytes, etag: str) -> bool:
        """Scrive solo se l'ETag coincide; restituisce True se ha scritto."""
        return self._store.put_if_match(key, data, etag) is not None

    def write_if_absent(self, key: str, data: bytes) -> bool:
        """Scrive solo se la chiave non esiste; restituisce True se ha scritto."""
        return self._store.put_if_absent(key, data) is not None

    def list_keys(self, prefix: str) -> tuple[list[str], bool]:
        """Restituisce le chiavi sotto il prefisso e se l'elenco è completo."""
        listing = self._store.list(prefix)
        return list(listing.keys), listing.complete


def knowledge_root(program: str) -> str:
    """Restituisce la cartella della conoscenza del programma."""
    return f"knowledge/{program}"


def index_page_key(program: str) -> str:
    """La pagina che dice che cosa c'è nell'indice in uso."""
    return f"reports/{program}/indice.md"


@dataclass(frozen=True)
class RunIndexResult:
    """Esito dell'indice del giro: riepilogo per il report e testo Markdown."""

    summary: dict[str, Any]  # solo codici e conteggi: va nel report.json del giro
    report_markdown: str
    cards: dict[str, DocumentCard] = field(default_factory=dict)  # per cartella del documento


def publish_run_index(
    store: RunStore,
    program: str,
    bundles: Iterable[str],
    *,
    version: str,
    max_drop_percent: int = 10,
    keep: int = 3,
    old_editions: Collection[str] = (),
) -> RunIndexResult:
    """Costruisce l'indice dai JSON delle cartelle `bundles` e lo pubblica.

    Una cartella senza JSON (documento senza record) finisce tra i file non letti con il
    codice `json_mancante`. `old_editions`: cartelle il cui JSON viene da un file più vecchio di
    quello di oggi, perché il nuovo non si è letto; le loro voci lo dicono. Un indice non valido
    solleva ValueError con il solo codice del controllo: chi chiama decide come riportarlo.
    """
    base = f"file_ingestion/{program}/"
    records: list[tuple[str, bytes]] = []
    missing: list[tuple[str, str]] = []
    names: list[str] = []
    for folder in sorted(set(bundles)):
        if not folder.startswith(base):
            missing.append((folder, "fuori_programma"))
            continue
        name = folder.rstrip("/").rpartition("/")[2]
        names.append(f"{folder[len(base):].rstrip('/')}/{name}.json")
    with ThreadPoolExecutor(READERS) as pool:
        objects = list(pool.map(lambda name: store.get(f"{base}{name}"), names))
    for relative, found in zip(names, objects, strict=True):
        if found is None:
            missing.append((relative, "json_mancante"))
            continue
        records.append((relative, found.data))

    root = knowledge_root(program)
    aliases_object = store.get(f"{root}/{ALIASES}")
    aliases = parse_aliases(None if aliases_object is None else aliases_object.data)
    old = {f"{folder[len(base):].rstrip('/')}/" for folder in old_editions}
    entries, skipped = read_ingestion_records(
        records, program, old_editions={name for name, _ in records
                                        if f"{name.rpartition('/')[0]}/" in old})
    index = build_index(
        program, entries, version=version, aliases=aliases, skipped=[*missing, *skipped]
    )
    result = publish_index(
        OutputStoreAdapter(store),
        root,
        index,
        max_drop_percent=max_drop_percent,
        keep=keep,
    )
    report = index.report
    summary: dict[str, Any] = {
        "status": result.status,
        "version": result.version,
        "previous": result.previous,
        "documents": report.documents,
        "tasks": report.tasks,
        "tags": report.tags,
        "sheets": report.sheets,
        "dr": report.dr,
        "conflicts": len(report.conflicts),
        "not_read": len(report.skipped),
        "dropped": dict(report.dropped),
    }
    if result.drops:
        summary["code"] = " ".join(f"{name}:{before}->{after}"
                                   for name, before, after in result.drops)
    return RunIndexResult(summary=summary, report_markdown=report.render(),
                          cards=_cards(base, records))


def _cards(base: str, records: Iterable[tuple[str, bytes]]) -> dict[str, DocumentCard]:
    """Le schede dei documenti; un JSON che non si legge è già fra i file rimasti fuori."""
    cards = {}
    for name, data in records:
        try:
            record = json.loads(data)
            if isinstance(record, Mapping):
                cards[base + name.rpartition("/")[0]] = card_of(record)
        except (ValueError, KeyError, TypeError):
            continue
    return cards
