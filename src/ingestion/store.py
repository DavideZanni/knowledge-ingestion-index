"""Archivio locale delle estrazioni (spec I01 §3). Non sovrascrive e non cancella mai."""

import json
import os
import tempfile
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ValidationError

from ingestion.models import (
    DocType,
    ExtractionRecord,
    Program,
    StoreConflictError,
    StoreRecordInvalidError,
)


def record_key(program: Program, doc_type: DocType, sha256: str, fingerprint: str) -> str:
    """Costruisce la chiave di archivio da programma, tipo, hash e impronta; la restituisce."""
    return f"extracted/{program}/{doc_type}/{sha256}__{fingerprint}.json"


def serialize_record(record: BaseModel) -> bytes:
    """Trasforma il record ricevuto (estrazione o riparazione) in JSON stabile (byte UTF-8)."""
    text = json.dumps(record.model_dump(mode="json"), sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"))
    return (text + "\n").encode("utf-8")


class ExtractionStore(Protocol):
    """Archivio delle estrazioni."""

    def get(self, key: str) -> ExtractionRecord | None:
        """Restituisce il record della chiave ricevuta, o None se manca."""
        ...

    def put(self, key: str, record: ExtractionRecord) -> bool:
        """Salva il record sotto la chiave; True se scritto, False se già presente."""
        ...


class LocalExtractionStore:
    """Archivio delle estrazioni su cartella locale."""

    def __init__(self, root: Path):
        self.root = Path(root)

    def get(self, key: str) -> ExtractionRecord | None:
        """Restituisce il record della chiave ricevuta, o None se il file non c'è."""
        path = self.root / key
        if not path.is_file():
            return None
        try:
            return ExtractionRecord.model_validate_json(path.read_bytes())
        except ValidationError as exc:
            raise StoreRecordInvalidError(key) from exc

    def put(self, key: str, record: ExtractionRecord) -> bool:
        """True = scritto; False = byte identici già presenti; StoreConflictError se diversi."""
        final = self.root / key
        data = serialize_record(record)
        if final.exists():
            return self._same_or_conflict(final, key, data)
        final.parent.mkdir(parents=True, exist_ok=True)
        # Temporaneo con nome unico, poi link: il nome finale appare solo completo e
        # os.link fallisce se esiste già (mai os.replace, che sovrascriverebbe).
        fd, tmp = tempfile.mkstemp(dir=final.parent, prefix=final.name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            try:
                os.link(tmp, final)
            except FileExistsError:
                return self._same_or_conflict(final, key, data)
            return True
        finally:
            os.unlink(tmp)

    @staticmethod
    def _same_or_conflict(final: Path, key: str, data: bytes) -> bool:
        if final.read_bytes() == data:
            return False
        raise StoreConflictError(key)
