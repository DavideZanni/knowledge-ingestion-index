"""Porta della sorgente (bucket di arrivo) usata dal giro `run`: elenco e lettura degli oggetti.

Nessun `boto3`: l'adattatore reale è in `aws_adapters.py`. Nelle eccezioni e nel `repr` non
entrano mai byte o testo dei documenti (D-10, D-18).
"""

from collections.abc import Iterator
from typing import Protocol

from pydantic import Field

from ingestion.models import Contract


class SourceNotFound(Exception):
    """L'oggetto non c'è (più) alla sorgente: trattato come temporaneo (DI13-3)."""


class SourceTemporaryError(Exception):
    """Sorgente non raggiungibile per ora: si ritenta."""


class ListingInterrupted(Exception):
    """L'elenco della sorgente si è interrotto: l'inventario è incompleto (RK-04)."""


class ObjectInfo(Contract):
    """Dati di un oggetto in elenco: chiave, versione, etag e dimensione."""

    key: str
    version_id: str | None = None
    etag: str | None = None
    size: int = Field(ge=0)


class ObjectRead(Contract):
    """Oggetto letto: contenuto in byte, versione ed etag."""

    data: bytes = Field(repr=False)
    version_id: str | None = None
    etag: str | None = None


class SourceBucket(Protocol):
    """Bucket di arrivo da cui si elencano e si leggono gli oggetti."""

    def list(self, prefix: str) -> Iterator[ObjectInfo]:
        """Elenca gli oggetti con il prefisso ricevuto."""
        ...

    def read(self, key: str, *, version_id: str | None = None) -> ObjectRead:
        """Legge l'oggetto con la chiave (e versione) ricevute e lo restituisce."""
        ...
