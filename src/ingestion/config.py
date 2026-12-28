"""Configurazione del giro, validata all'avvio (spec I01 §3, RQ-10)."""

from collections.abc import Mapping
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ingestion.models import DocType, Family, Program

_ENV = {
    "INGESTION_PROGRAM": "program",
    "INGESTION_SOURCE_PREFIX": "source_prefix",
    "INGESTION_STORE_ROOT": "store_root",
}


class Settings(BaseModel):
    """Configurazione del giro: programma, prefisso sorgente e cartella dell'archivio."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    program: Program = Program.civil
    source_prefix: str = "landing_area/"
    store_root: Path
    supported_types: frozenset[DocType] = frozenset({DocType.SPM, DocType.RM})
    allowed_extensions: frozenset[str] = frozenset({".pdf", ".doc", ".docx"})
    family_prefixes: dict[str, Family] = Field(
        default_factory=lambda: {"SIGLA_GENX": Family.GENX, "LEAP": Family.LEAP})

    @model_validator(mode="after")
    def _store_outside_source(self) -> Self:
        if not self.source_prefix.endswith("/"):
            raise ValueError("source_prefix must end with '/'")
        parts = [p.casefold() for p in self.store_root.parts]
        prefix = [p.casefold() for p in self.source_prefix.strip("/").split("/")]
        inside_prefix = any(
            parts[i:i + len(prefix)] == prefix for i in range(len(parts) - len(prefix) + 1))
        if "landing_area" in parts or inside_prefix:
            raise ValueError("store_root must not be inside landing_area or the source prefix")
        return self

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> Self:
        """Crea la configurazione dalle variabili d'ambiente ricevute."""
        return cls.model_validate(
            {field: environ[var] for var, field in _ENV.items() if var in environ})
