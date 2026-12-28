"""Lettura visiva collegata alla pipeline: PDF sintetico a sola immagine e client finto."""

import io

import pytest
from PIL import Image

from ingestion.llm import ModelResult, ModelSettings, ModelUsage
from ingestion.models import (
    GlyphHealth,
    PageOutcome,
    PageProfile,
    PageReadError,
    PageResult,
    PageSource,
    PageText,
    ReasonCode,
    StepVersion,
    TextLine,
)
from ingestion.pipeline import read_pages
from ingestion.readers.pdf import PdfReader
from ingestion.readers.visual import VisualPageOutput, VisualReadSettings
from ingestion.readers.visual_pdf import VisualPdfReader, VisualPdfSession

MODEL = "eu.anthropic.claude-sonnet-5-5"


def scan_pdf(pages: int = 2) -> bytes:
    images = [Image.new("RGB", (600, 800), "white") for _ in range(pages)]
    buffer = io.BytesIO()
    images[0].save(buffer, format="PDF", save_all=True, append_images=images[1:])
    return buffer.getvalue()


class FakeClient:
    def __init__(self) -> None:
        self.requests = []

    def call_json(self, request, schema):
        self.requests.append(request)
        out = VisualPageOutput(lines=["Synthetic line"], tables=[], header_footer=[],
                               deleted_text=[])
        return ModelResult(value=out, usage=ModelUsage(input_tokens=10, output_tokens=5, calls=1))


def test_pagine_a_sola_immagine_senza_lettore_visivo_restano_bloccate():
    pages = read_pages(PdfReader(), scan_pdf())

    assert [p.outcome for p in pages] == [PageOutcome.failed] * 2
    assert pages[0].reasons == [ReasonCode.visual_reading_unavailable]


def test_pagine_a_sola_immagine_vengono_lette_dal_modello_e_vanno_in_revisione():
    client = FakeClient()
    reader = VisualPdfReader(client, VisualReadSettings(model=ModelSettings(model_id=MODEL),
                                                        dpi=100))

    pages = read_pages(reader, scan_pdf())

    assert len(client.requests) == 2
    # Senza livello testo non c'è prova indipendente: mai «visual» pulita (RK-07).
    assert [p.outcome for p in pages] == [PageOutcome.needs_review] * 2
    assert all(p.text is not None and p.text.source is PageSource.visual for p in pages)
    png = client.requests[0].messages[0].blocks[0].data
    assert png.startswith(b"\x89PNG")


def test_la_versione_del_lettore_cambia_con_la_lettura_visiva():
    reader = VisualPdfReader(FakeClient(), VisualReadSettings(
        model=ModelSettings(model_id=MODEL), dpi=100))

    assert reader.version != PdfReader.version


def test_dpi_modello_e_prompt_entrano_nella_versione():
    """Revisione I01-I20, A8: cambiando le scelte provvisorie (DI05-3) non si riusa il record."""
    def version(**kw):
        settings = {"model": ModelSettings(model_id=MODEL), "dpi": 200, **kw}
        return VisualPdfReader(FakeClient(), VisualReadSettings(**settings)).version

    base = version()
    assert version(dpi=300) != base
    assert version(model=ModelSettings(model_id="eu.anthropic.claude-haiku-5-5")) != base
    assert version(prompt_version="visual_page.v2") != base
    assert version() == base


class _Inner:
    """Sessione PDF finta: livello testo fisso, render sintetico."""

    page_count = 1

    def __init__(self, text: PageText | None) -> None:
        self.text = text

    def read_native(self, page_number: int) -> PageText:
        if self.text is None:
            raise PageReadError("synthetic")
        return self.text

    def render_png(self, page_number: int, dpi: int) -> bytes:
        return b"\x89PNG synthetic"

    def close(self) -> None:
        pass


class _Answer:
    def __init__(self, lines: list[str]) -> None:
        self.lines = lines

    def call_json(self, request, schema):
        out = VisualPageOutput(lines=self.lines, tables=[], header_footer=[], deleted_text=[])
        return ModelResult(value=out, usage=ModelUsage(input_tokens=1, output_tokens=1, calls=1))


def _profile(**kw) -> PageProfile:
    base = dict(page_number=1, has_text=True, glyph_health=GlyphHealth.ok, image_cover=0.0,
                vector_text=False, ruled_tables=0, rotation=0)
    return PageProfile(**{**base, **kw})


def _layer(*lines: str) -> PageText:
    return PageText(page_number=1, source=PageSource.native,
                    reader=StepVersion(name="fake", version="1"),
                    lines=[TextLine(text=t, bbox=None) for t in lines])


@pytest.mark.parametrize("profile", [_profile(glyph_health=GlyphHealth.broken),
                                     _profile(glyph_health=GlyphHealth.degraded),
                                     _profile(vector_text=True)],
                         ids=["glifi-rotti", "glifi-degradati", "testo-vettoriale"])
def test_livello_testo_non_sano_non_vale_come_prova(profile):
    """Revisione I01-I20, A7: spec I05 §2, per testo rotto o vettoriale la prova non c'è."""
    session = VisualPdfSession(_Inner(_layer("�� 12")),
                               _Answer(["Torque 45 Nm", "Do not exceed 300 C"]),
                               VisualReadSettings(model=ModelSettings(model_id=MODEL), dpi=100))

    result = session.read_visual(1, profile)

    assert result.outcome is PageOutcome.needs_review


def test_livello_testo_sano_resta_la_prova():
    """Controllo del test precedente: con glifi sani e senza testo vettoriale la prova c'è."""
    session = VisualPdfSession(_Inner(_layer("Torque 45 Nm", "Do not exceed 300 C")),
                               _Answer(["Torque 45 Nm", "Do not exceed 300 C"]),
                               VisualReadSettings(model=ModelSettings(model_id=MODEL), dpi=100))

    assert session.read_visual(1, _profile()).outcome is PageOutcome.visual


def test_fallback_visivo_conserva_la_causa_della_lettura_nativa_fallita():
    """Revisione I01-I20, A11: spec I05 §2, riga «native_failed»."""
    calls = []

    class Session:
        page_count = 1

        def analyze_pages(self):
            return [_profile()]

        def read_native(self, n):
            raise PageReadError("synthetic")

        def read_visual(self, n, profile):
            calls.append(n)
            text = PageText(page_number=n, source=PageSource.visual,
                            reader=StepVersion(name="fake", version="1"),
                            lines=[TextLine(text="fallback text", bbox=None)])
            return PageResult(page_number=n, outcome=PageOutcome.visual, reasons=[], text=text)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return None

    class Reader:
        name, version = "fake", "1"

        def open(self, data):
            return Session()

    pages = read_pages(Reader(), b"synthetic")

    assert calls == [1]
    assert pages[0].outcome is PageOutcome.visual
    assert pages[0].reasons == [ReasonCode.native_failed]
