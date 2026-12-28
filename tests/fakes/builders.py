"""Nomi, byte e oggetti sintetici per i test di I01. Nessun documento reale."""

import dataclasses
from datetime import UTC, datetime
from pathlib import Path

from fakes.fake_reader import FakeDocument, FakePage, FakeReader
from ingestion.config import Settings
from ingestion.identify import identify
from ingestion.models import (
    DocumentRef,
    ExtractionRecord,
    FileOutcome,
    FileStatus,
    GlyphHealth,
    ManualExtraction,
    PageOutcome,
    PageProfile,
    PageResult,
    PageSource,
    PageText,
    PipelineVersion,
    Program,
    RecordStatus,
    RunReport,
    SourceFile,
    StepVersion,
    TextLine,
)
from ingestion.pipeline import run_batch
from ingestion.store import LocalExtractionStore

FIXED_TIME = datetime(2026, 1, 1, tzinfo=UTC)


def fake_bytes(doc_id: str) -> bytes:
    return b"FAKE-PDF:" + doc_id.encode("utf-8")


def spm_key(code="ABC0000", scope="pb00-00-00-000", version="ch2", prefix="landing_area/") -> str:
    return f"{prefix}SPM_{code}_{scope}_{version}.pdf"


def rm_key(code="ABC000000", scope="pb00-00-00-00-000", version="ch1",
           prefix="landing_area/") -> str:
    return f"{prefix}MANUAL_{code}_{scope}_{version}.pdf"


def make_settings(tmp_path: Path, **overrides) -> Settings:
    return Settings(**{"store_root": tmp_path / "store", **overrides})



def healthy_page(n: int, lines: list[str] | None = None) -> FakePage:
    profile = PageProfile(page_number=n, has_text=True, glyph_health=GlyphHealth.ok,
                          image_cover=0.0, vector_text=False, ruled_tables=0, rotation=0)
    return FakePage(profile=profile, lines=lines or [f"SENTINEL-{n} task 00-00-00"])


def blank_page(n: int) -> FakePage:
    return replace_profile(healthy_page(n), has_text=False)


def replace_profile(page: FakePage, **changes) -> FakePage:
    return dataclasses.replace(page, profile=page.profile.model_copy(update=changes))


def source_file(key: str, doc_id: str) -> SourceFile:
    return SourceFile(key=key, data=fake_bytes(doc_id))


def default_reader(files: list[SourceFile], version: str = "1") -> FakeReader:
    one_page = FakeDocument(page_count=1, pages=[healthy_page(1)])
    return FakeReader({f.data: one_page for f in files}, version=version)


def snapshot_bytes(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def default_pipeline() -> PipelineVersion:
    return PipelineVersion(reader=StepVersion(name="fake", version="1"),
                           extractor=StepVersion(name="manual", version="0"),
                           checks=StepVersion(name="manual_checks", version="0"))


def make_document(key: str | None = None, data: bytes = b"FAKE-PDF:r") -> DocumentRef:
    return identify(key or spm_key(), data, Settings(store_root=Path("unused-store")))


def make_record(**overrides) -> ExtractionRecord:
    text = PageText(page_number=1, source=PageSource.native,
                    reader=StepVersion(name="fake", version="1"),
                    lines=[TextLine(text="SENTINEL-1", bbox=None)])
    extraction = ManualExtraction(
        doc_type=make_document().doc_type, task_codes={},
        pages=[PageResult(page_number=1, outcome=PageOutcome.native, text=text)],
        extractor=StepVersion(name="manual", version="0"))
    fields = dict(record_key="k.json", document=make_document(), pipeline=default_pipeline(),
                  extraction=extraction, evidence=[], checks=[], status=RecordStatus.ok,
                  complete=True, reasons=[])
    return ExtractionRecord(**{**fields, **overrides})


def make_outcome(**overrides) -> FileOutcome:
    return FileOutcome(**{"key": spm_key(), "status": FileStatus.ok, **overrides})


def base_report_args(**overrides) -> dict:
    args = dict(run_id="r1", program=Program.civil, started_at=FIXED_TIME,
                finished_at=FIXED_TIME, pipeline=default_pipeline(), inputs_total=1)
    return {**args, **overrides}


def run(tmp_path: Path, files: list[SourceFile], *, reader: FakeReader | None = None,
        store=None, extractors=None) -> RunReport:
    return run_batch(files, settings=make_settings(tmp_path),
                     reader=reader or default_reader(files),
                     store=store or LocalExtractionStore(tmp_path / "store"),
                     clock=lambda: FIXED_TIME, extractors=extractors)


def run_one(tmp_path: Path, doc: FakeDocument) -> tuple[FileOutcome, ExtractionRecord | None]:
    f = source_file(spm_key(), "one")
    store = LocalExtractionStore(tmp_path / "store")
    outcome = run(tmp_path, [f], reader=FakeReader({f.data: doc}), store=store).files[0]
    return outcome, store.get(outcome.record_key) if outcome.record_key else None
