"""Adapters AWS del giro `run`: sorgente S3 e archivio S3. I client boto3 vengono iniettati."""

from collections.abc import Iterator
from typing import Any

from ingestion.publish.snapshot import Listing, SnapshotWriteError, StoredObject
from ingestion.source import (
    ListingInterrupted,
    ObjectInfo,
    ObjectRead,
    SourceBucket,
    SourceNotFound,
    SourceTemporaryError,
)


def _etag(value: object) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    return value.strip('"')


def _read_body(response: dict) -> bytes:
    body = response["Body"]
    try:
        return body.read()
    finally:
        body.close()


def _required_etag(value: object, key: str) -> str:
    etag = _etag(value)
    if etag is None:
        raise SnapshotWriteError(key)
    return etag


class S3SourceBucket(SourceBucket):
    """Sorgente dei documenti su un bucket S3."""

    def __init__(self, client: Any, bucket: str):
        self._client = client
        self._bucket = bucket

    def list(self, prefix: str) -> Iterator[ObjectInfo]:
        """Elenca gli oggetti del bucket sotto il prefisso dato."""
        try:
            pages = self._client.get_paginator("list_objects_v2").paginate(
                Bucket=self._bucket, Prefix=prefix)
            for page in pages:
                for item in page.get("Contents", []):
                    yield ObjectInfo(key=item["Key"], etag=_etag(item.get("ETag")),
                                     size=item["Size"])
        except Exception as exc:
            raise ListingInterrupted(type(exc).__name__) from None

    def read(self, key: str, *, version_id: str | None = None) -> ObjectRead:
        """Legge un oggetto (e la versione indicata, se data) e ne restituisce i dati."""
        kwargs: dict[str, str] = {"Bucket": self._bucket, "Key": key}
        if version_id is not None:
            kwargs["VersionId"] = version_id
        try:
            response = self._client.get_object(**kwargs)
            data = _read_body(response)
        except Exception as exc:
            code = _error_code(exc)
            if code in {"NoSuchKey", "NoSuchVersion", "404", "NotFound"}:
                raise SourceNotFound(type(exc).__name__) from None
            raise SourceTemporaryError(type(exc).__name__) from None
        return ObjectRead(data=data, version_id=response.get("VersionId"),
                          etag=_etag(response.get("ETag")))


class S3ObjectStore:
    """Archivio di uscita su S3, con un prefisso fisso davanti alle chiavi."""

    def __init__(self, client: Any, bucket: str, prefix: str = ""):
        self._client = client
        self._bucket = bucket
        self._prefix = prefix

    def get(self, key: str) -> StoredObject | None:
        """Legge l'oggetto con la chiave data; restituisce None se non esiste."""
        full_key = self._key(key)
        try:
            response = self._client.get_object(Bucket=self._bucket, Key=full_key)
            return StoredObject(data=_read_body(response),
                                etag=_required_etag(response.get("ETag"), full_key))
        except Exception as exc:
            code = _error_code(exc)
            if code in {"NoSuchKey", "404", "NotFound"}:
                return None
            # The task role has s3:ListBucket only under its prefixes (s3:prefix condition):
            # S3 may then answer 403 for a key that does not exist. A listing of the key itself
            # (allowed by the role) tells a missing object from a real denial.
            if code in {"AccessDenied", "403", "Forbidden"} and not self._exists(full_key):
                return None
            raise SnapshotWriteError(full_key) from None

    def _exists(self, full_key: str) -> bool:
        try:
            response = self._client.list_objects_v2(Bucket=self._bucket, Prefix=full_key,
                                                    MaxKeys=1)
        except Exception:
            return True  # cannot tell: the caller keeps the original error
        # The exact key sorts before every longer key with the same prefix.
        return any(item.get("Key") == full_key for item in response.get("Contents", []))

    def put_if_absent(self, key: str, data: bytes) -> str | None:
        """Scrive solo se la chiave non esiste; restituisce l'etag o None se esiste già."""
        return self._put(key, data, IfNoneMatch="*")

    def put_if_match(self, key: str, data: bytes, etag: str) -> str | None:
        """Scrive solo se l'etag corrente coincide; restituisce il nuovo etag o None."""
        return self._put(key, data, IfMatch=etag)

    def put(self, key: str, data: bytes) -> str:
        """Unconditional write: a new revision replaces the stored document (D-103)."""
        etag = self._put(key, data)
        if etag is None:
            raise SnapshotWriteError(self._key(key))
        return etag

    def _put(self, key: str, data: bytes, **conditions: str) -> str | None:
        full_key = self._key(key)
        try:
            response = self._client.put_object(Bucket=self._bucket, Key=full_key, Body=data,
                                               **conditions)
        except Exception as exc:
            if _error_code(exc) in {"PreconditionFailed", "ConditionalRequestConflict", "412"}:
                return None
            raise SnapshotWriteError(full_key) from None
        return _required_etag(response.get("ETag"), full_key)

    def list(self, prefix: str) -> Listing:
        """Elenca gli oggetti sotto il prefisso dato."""
        full_prefix = self._key(prefix)
        keys: list[str] = []
        try:
            pages = self._client.get_paginator("list_objects_v2").paginate(
                Bucket=self._bucket, Prefix=full_prefix)
            for page in pages:
                keys.extend(item["Key"][len(self._prefix):]
                            for item in page.get("Contents", [])
                            if item["Key"].startswith(self._prefix))
        except Exception:
            raise SnapshotWriteError(full_prefix) from None
        return Listing(keys=keys, complete=True)

    def delete(self, key: str) -> None:
        """Cancella l'oggetto con la chiave data."""
        full_key = self._key(key)
        try:
            self._client.delete_object(Bucket=self._bucket, Key=full_key)
        except Exception:
            raise SnapshotWriteError(full_key) from None

    def _key(self, key: str) -> str:
        return f"{self._prefix}{key}"


def _error_code(exc: Exception) -> str | None:
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return None
    error = response.get("Error")
    if not isinstance(error, dict):
        return None
    code = error.get("Code")
    return code if isinstance(code, str) else None
