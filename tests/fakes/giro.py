"""S3 e documenti finti per provare un giro intero, in memoria. Nessun documento reale."""

import hashlib
import os
import re
import time
from collections.abc import Callable, Iterator

from fixtures.sintetici.pdf.builder import Page, Run, make_pdf

from ingestion import batch
from ingestion.documents import ModelBackend
from ingestion.llm import (
    ModelPermanentError,
    ModelResult,
    ModelSettings,
    ModelTemporaryError,
    ModelText,
    ModelUsage,
)
from ingestion.models import Program
from ingestion.publish.snapshot import Listing, SnapshotWriteError, StoredObject
from ingestion.source import ObjectInfo, ObjectRead, SourceTemporaryError


def _etag(data: bytes) -> str:
    return hashlib.md5(data, usedforsecurity=False).hexdigest()


class Store:
    """Archivio in memoria con le stesse scritture condizionate di S3."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.fail_get: set[str] = set()
        self.puts: list[str] = []

    def get(self, key: str) -> StoredObject | None:
        if key in self.fail_get:
            raise SnapshotWriteError(key)
        data = self.objects.get(key)
        return None if data is None else StoredObject(data=data, etag=_etag(data))

    def put(self, key: str, data: bytes) -> str:
        self.objects[key] = data
        self.puts.append(key)
        return _etag(data)

    def put_if_absent(self, key: str, data: bytes) -> str | None:
        return None if key in self.objects else self.put(key, data)

    def put_if_match(self, key: str, data: bytes, etag: str) -> str | None:
        found = self.objects.get(key)
        return self.put(key, data) if found is not None and _etag(found) == etag else None

    def list(self, prefix: str) -> Listing:
        return Listing(keys=[k for k in sorted(self.objects) if k.startswith(prefix)],
                       complete=True)


class Source:
    """Cartella d'arrivo in memoria."""

    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = dict(files)
        self.fail: set[str] = set()

    def list(self, prefix: str) -> Iterator[ObjectInfo]:
        for key, data in sorted(self.files.items()):
            if key.startswith(prefix):
                yield ObjectInfo(key=key, etag=_etag(data), size=len(data))

    def read(self, key: str, *, version_id: str | None = None) -> ObjectRead:
        if key in self.fail:
            raise SourceTemporaryError("ReadTimeoutError")
        data = self.files[key]
        return ObjectRead(data=data, etag=_etag(data))


def pdf(text: str, pages: int = 1) -> bytes:
    return make_pdf([Page(runs=[Run(50, 700 - 20 * i, 10, f"{text} page {p} line {i}")
                                for i in range(8)]) for p in range(1, pages + 1)])


def manuals(count: int) -> dict[str, bytes]:
    """`count` manuali civili di una pagina: si leggono senza modello."""
    return {f"{batch.CIVIL_PREFIX}SPM_DOC{i:03d}_ch1.pdf": pdf(f"Documento finto {i}")
            for i in range(count)}


def config(**changes) -> batch.RunConfig:
    fields = {"program": Program.civil, "source_prefixes": (batch.CIVIL_PREFIX,), **changes}
    return batch.RunConfig(**fields)


def no_backend() -> None:
    return None


def fragile_backend() -> None:
    """Da eseguire nel processo figlio: il documento 10 lo fa cadere, il 20 non finisce mai."""
    original = batch.run_job

    def run_job(job: batch.Job, backend=None) -> batch.JobResult:
        if "DOC010" in job.key:
            os._exit(137)
        if "DOC020" in job.key:
            time.sleep(60)
        return original(job, backend)

    batch.run_job = run_job


def factory(source: Source, store: Store, backend: Callable = no_backend,
            **services) -> batch.RunFactory:
    return lambda _config, _run_id, _ledger: batch.RunServices(
        source=source, store=store, backend_factory=backend, **services)


def by_name(report: batch.RunReport) -> dict[str, batch.DocumentOutcome]:
    return {o.source.rpartition("/")[2]: o for o in report.outcomes}


# --- RN con un modello finto ---

RN_FOLDER = "Manufacturing AI/raw/RN/"
MODEL = "eu.anthropic.claude-sonnet-5-5"


class Model:
    """Modello finto: trascrive la pagina, oppure non risponde (`down`), rifiuta (`refuse`) o ha
    finito i soldi (`cap_after` chiamate)."""

    def __init__(self) -> None:
        self.calls = 0
        self.down = self.refuse = self.cap_reached = False
        self.cap_after: int | None = None

    def call_json(self, request, schema) -> ModelResult:
        if self.cap_after is not None and self.calls >= self.cap_after:
            self.cap_reached = True
            raise ModelPermanentError("cost_cap", 0)
        self.calls += 1
        if self.down:
            raise ModelTemporaryError("server", 3)
        if self.refuse:
            raise ModelPermanentError("refusal", 1)
        text = next(b.text for b in request.messages[0].blocks if isinstance(b, ModelText))
        body = "\n".join(line for line in text.splitlines()[1:] if "page" in line)
        code = re.search(r"RN-\d+", body)
        value = schema(page_role="content", document_code=code and code.group(), issue="01",
                       document_type="RN", title=None, issuer=None, part_numbers=[],
                       handwriting_present=False, illegible_count=0, markdown=body)
        return ModelResult(value=value, usage=ModelUsage(input_tokens=1, output_tokens=1, calls=1))


def repairs(count: int, text: str = "prima stesura") -> dict[str, bytes]:
    return {f"{RN_FOLDER}RN_{i:03d}.pdf": pdf(f"RN-{1000 + i} {text}") for i in range(count)}


def ej200_config(**changes) -> batch.RunConfig:
    return config(**{"program": Program.ej200, "source_prefixes": tuple(batch.EJ200_FOLDERS),
                     "model_id": MODEL, **changes})


def model_backend(model: Model) -> Callable[[], ModelBackend]:
    return lambda: ModelBackend(model, ModelSettings(model_id=MODEL), dpi=20)
