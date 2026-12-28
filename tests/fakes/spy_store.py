"""Archivio spia: conta le scritture e può fallire una volta."""

from pathlib import Path

from ingestion.models import ExtractionRecord
from ingestion.store import LocalExtractionStore


class SpyStore(LocalExtractionStore):
    def __init__(self, root: Path, fail_with: type[Exception] | None = None):
        super().__init__(root)
        self.puts = 0
        self.fail_with = fail_with  # sollevata alla prima put, poi azzerata

    def put(self, key: str, record: ExtractionRecord) -> bool:
        self.puts += 1
        if self.fail_with is not None:
            error, self.fail_with = self.fail_with, None
            raise error("spy store failure")
        return super().put(key, record)
