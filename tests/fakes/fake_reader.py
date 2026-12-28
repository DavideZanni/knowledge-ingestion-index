"""Lettore finto che implementa DocumentReader (spec I01 §4). Nessun PDF e nessuna libreria PDF."""

from dataclasses import dataclass, field

from ingestion.models import (
    BBox,
    PageProfile,
    PageSource,
    PageText,
    StepVersion,
    TextLine,
    TextSpan,
    UnreadableDocument,
)


@dataclass(frozen=True)
class FakePage:
    profile: PageProfile
    lines: list[str] = field(default_factory=list)
    deleted: list[TextSpan] = field(default_factory=list)
    changed: list[TextSpan] = field(default_factory=list)
    error: type[Exception] | None = None


@dataclass(frozen=True)
class FakeDocument:
    page_count: int
    pages: list[FakePage]
    open_error: type[Exception] | None = None
    omit_profiles: frozenset[int] = frozenset()


class FakeSession:
    def __init__(self, document: FakeDocument, reader: StepVersion):
        self._document = document
        self._reader = reader
        self.page_count = document.page_count

    def __enter__(self):
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def analyze_pages(self) -> list[PageProfile]:
        return [p.profile for p in self._document.pages
                if p.profile.page_number not in self._document.omit_profiles]

    def read_native(self, page_number: int) -> PageText:
        page = next(p for p in self._document.pages if p.profile.page_number == page_number)
        if page.error is not None:
            raise page.error("fake page error SENTINEL-error")
        lines = [TextLine(text=t, bbox=BBox(x0=0, top=10 * i, x1=100, bottom=10 * i + 8))
                 for i, t in enumerate(page.lines)]
        return PageText(page_number=page_number, source=PageSource.native, reader=self._reader,
                        lines=lines, deleted_text=page.deleted, changed_in_issue=page.changed)


class FakeReader:
    def __init__(self, documents: dict[bytes, FakeDocument], name: str = "fake",
                 version: str = "1"):
        self.documents = documents
        self.name = name
        self.version = version

    def open(self, data: bytes) -> FakeSession:
        document = self.documents.get(data)
        if document is None:
            raise UnreadableDocument("unknown fake bytes")
        if document.open_error is not None:
            raise document.open_error("fake open error SENTINEL-error")
        return FakeSession(document, StepVersion(name=self.name, version=self.version))
