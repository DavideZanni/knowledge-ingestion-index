"""Una scansione data per buona si confronta con la lettura vecchia: un numero perso si ritrova."""

import json
from typing import Any

import pytest
from extractors.test_rilettura_dei_dubbi import BETTER, Reads
from extractors.test_secondo_sguardo import SHEET, TRUE, Looks
from fakes import giro
from fixtures.sintetici.pdf.builder import Img, Page, make_pdf

from ingestion import batch, documents
from ingestion.llm import ModelSettings
from ingestion.models import DocType, PageOutcome, Program

SHORT = "\n\n".join([SHEET[0], SHEET[1], SHEET[3]])   # manca «Reject if over 0,20 mm»
PUT = {"line": 3, "action": "insert_after", "text": f"\n{SHEET[2]}"}
SCAN = make_pdf([Page(images=[Img(0, 0, 612, 792)])])


def _old(text: str, model: str = "modello.di.prima") -> bytes:
    return json.dumps({"extraction": {"page_markdown": {"1": text}, "pages": [{
        "page_number": 1, "outcome": "visual", "text": {
            "model": model, "lines": [], "cells": [], "header_footer": []}}]}}).encode()


def _backend(first: Any, better: Any) -> documents.ModelBackend:
    settings = ModelSettings(model_id=giro.MODEL)
    return documents.ModelBackend(
        first, settings, dpi=20, cross_client=Reads(lines=SHORT), cross_settings=settings,
        third_client=better, third_settings=ModelSettings(model_id=BETTER))


def _read(previous: bytes | None, first: Looks, better: Looks) -> tuple[Any, str]:
    record, _reasons = documents._repair_record(documents.DocumentInput(
        "x/RN_1.pdf", "RN_1.pdf", DocType.RN, Program.ej200, SCAN, previous),
        _backend(first, better))
    assert isinstance(record, documents.RepairRecord)
    return record.extraction.pages[0], record.extraction.page_markdown[1]


def test_il_numero_perso_da_tutte_e_due_le_letture_torna_al_suo_posto() -> None:
    page, text = _read(None, Looks(SHORT), Looks(SHORT))
    assert page.outcome is PageOutcome.cross_checked and "0,20" not in text   # il difetto di prima
    page, text = _read(_old(TRUE), Looks(SHORT, edits=[PUT]), Looks(SHORT))
    assert page.outcome is PageOutcome.cross_checked
    assert text.index("0,05") < text.index("0,20") < text.index("AB12345")


def test_se_il_numero_c_e_ma_non_si_riesce_a_rimettere_la_pagina_e_da_guardare() -> None:
    page, text = _read(_old(TRUE), Looks(SHORT), Looks(SHORT))
    assert page.outcome is PageOutcome.needs_review and "0,20" not in text
    assert any("0,20" in doubt for doubt in page.in_doubt)


def test_un_numero_sbagliato_della_lettura_vecchia_non_cambia_niente() -> None:
    before, text = _read(None, Looks(SHORT), Looks(SHORT))
    old = _old(SHORT.replace("0,05", "0,95"))
    after, same = _read(old, first := Looks(SHORT), better := Looks(SHORT))
    assert (after, same) == (before, text)
    assert first.questions and better.questions and "0,95" not in "".join(first.questions)


@pytest.mark.parametrize("previous", [
    _old(SHORT), _old(TRUE, giro.MODEL), b"{", b"[]", b'{"extraction": {"pages": [{}]}}'])
def test_senza_un_numero_in_piu_di_un_altro_modello_non_si_chiede_niente(previous: bytes) -> None:
    first, better = Looks(SHORT), Looks(SHORT)
    page, _text = _read(previous, first, better)
    assert page.outcome is PageOutcome.cross_checked and not first.questions + better.questions


def test_il_giro_passa_la_lettura_in_uso_solo_se_il_file_e_lo_stesso(
        monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[bytes | None] = []
    original = batch.run_job

    def spy(job: batch.Job, backend: Any = None) -> batch.JobResult:
        seen.append(job.previous)
        return original(job, backend)

    monkeypatch.setattr(batch, "run_job", spy)
    store, source = giro.Store(), giro.Source(giro.repairs(1))
    factory = giro.factory(source, store, giro.model_backend(giro.Model()))
    config = giro.ej200_config(workers=1)
    batch.run(config, factory)
    written = next(d for k, d in store.objects.items() if k.endswith("RN_000.json"))
    monkeypatch.setattr(batch, "CONVERTER_VERSION", "un'altra")
    batch.run(config, factory)
    source.files = giro.repairs(1, "seconda stesura")
    batch.run(config, factory)
    assert seen == [None, written, None]
