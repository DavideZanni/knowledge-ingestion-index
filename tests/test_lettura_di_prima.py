"""Una scansione data per buona si confronta con la lettura vecchia: un numero perso si ritrova."""

import json
from typing import Any

import pytest
from extractors.test_rilettura_dei_dubbi import BETTER, Reads
from extractors.test_secondo_sguardo import SHEET, TRUE, Looks
from fakes import giro
from fixtures.sintetici.pdf.builder import Img, Page, Run, make_pdf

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


def _backend(first: Any, better: Any, lines: str) -> documents.ModelBackend:
    settings = ModelSettings(model_id=giro.MODEL)
    return documents.ModelBackend(
        first, settings, dpi=20, cross_client=Reads(lines=lines), cross_settings=settings,
        third_client=better, third_settings=ModelSettings(model_id=BETTER))


def _read(previous: bytes | None, first: Looks, better: Looks,
          lines: str = SHORT) -> tuple[Any, str]:
    record, _reasons = documents._repair_record(documents.DocumentInput(
        "x/RN_1.pdf", "RN_1.pdf", DocType.RN, Program.ej200, SCAN, previous),
        _backend(first, better, lines))
    assert isinstance(record, documents.RepairRecord)
    return record.extraction.pages[0], record.extraction.page_markdown[1]


@pytest.mark.parametrize("lost", [
    SHEET[2], "Install 12 bolts on the flange", "Torque in 3 steps", "Repeat 5 times",
    "| 4 | 25 | 31 |"])     # anche un numero intero, che da solo non è un dato da provare
def test_la_riga_persa_da_tutte_e_due_le_letture_torna_al_suo_posto(lost: str) -> None:
    sheet = [*SHEET[:2], lost, SHEET[3]]
    page, text = _read(None, Looks(SHORT), Looks(SHORT))
    assert page.outcome is PageOutcome.cross_checked and lost not in text   # il difetto di prima
    first, better = Looks(SHORT, sheet=sheet), Looks(SHORT, sheet=sheet)
    page, text = _read(_old("\n\n".join(sheet)), first, better)
    assert page.outcome is PageOutcome.cross_checked and not page.in_doubt
    assert text.split("\n\n") == sheet
    assert len(first.questions) == len(better.questions) == 1   # rimetterla non costa niente


def test_se_le_righe_vicine_sono_diverse_la_rimette_il_modello_o_la_pagina_e_da_guardare() -> None:
    old = _old("\n\n".join([SHEET[0], "Maximum wear at the flange 0,05 mm", *SHEET[2:]]))
    page, text = _read(old, Looks(SHORT, edits=[PUT]), Looks(SHORT))
    assert page.outcome is PageOutcome.cross_checked
    assert text.index("0,05") < text.index("0,20") < text.index("AB12345")
    page, text = _read(old, Looks(SHORT), Looks(SHORT))
    assert page.outcome is PageOutcome.needs_review and "0,20" not in text
    assert page.in_doubt == ["manca: 0.20"]


def test_una_riga_che_c_e_gia_senza_il_suo_numero_non_si_scrive_due_volte() -> None:
    sheet = [*SHEET[:2], "Install 12 bolts on the flange of the housing", SHEET[3]]
    now = "\n\n".join([*SHEET[:2], "Install bolts on the flange of the housing", SHEET[3]])
    again = {"line": 5, "action": "insert_after", "text": sheet[2]}
    right = {"line": 5, "action": "replace", "text": sheet[2]}
    for edit, good in ((again, False), (right, True)):
        looks = [Looks(now, sheet=sheet, edits=[edit]) for _ in range(2)]
        page, text = _read(_old("\n\n".join(sheet)), *looks, lines=now)
        assert (page.outcome is PageOutcome.cross_checked) is good and text.count("Install") == 1


def test_un_numero_letto_male_da_tutte_e_due_si_corregge() -> None:
    wrong = TRUE.replace("0,20", "0,90")
    for old in (TRUE, "\n\n".join(SHEET[:2]), TRUE.replace("0,20", "0,70")):
        page, text = _read(_old(old), Looks(wrong), Looks(wrong), lines=wrong)
        assert page.outcome is PageOutcome.cross_checked and text == TRUE
    # Sul foglio quella riga non c'è: il numero di adesso non è confermato da nessuno.
    looks = [Looks(TRUE, sheet=[*SHEET[:2], SHEET[3]]) for _ in range(2)]
    page, _text = _read(_old(SHORT), *looks, lines=TRUE)
    assert page.outcome is PageOutcome.needs_review and page.in_doubt == ["non confermato: 0.20"]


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


def test_con_un_altro_numero_di_pagine_il_confronto_non_si_fa() -> None:
    old = json.loads(_old(TRUE))
    old["extraction"]["pages"].append({"page_number": 2, "outcome": "failed", "text": None})
    first = Looks(SHORT)
    page, _text = _read(json.dumps(old).encode(), first, Looks(SHORT))
    assert page.outcome is PageOutcome.cross_checked and not first.questions


def test_il_giro_passa_la_lettura_in_uso(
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
    assert seen == [None, written]


def test_vale_anche_per_una_pagina_con_il_testo_del_pdf_e_un_disegno() -> None:
    """Una quota disegnata non è nel testo del PDF: la pagina è buona, ma un'altra può mancare."""
    drawn, lost = "Drawn bore 12,5 mm by the arrow", "Drawn pin 7 mm by the arrow"
    pdf = make_pdf([Page(runs=[Run(40, 700 - 20 * i, 10, line) for i, line in enumerate(SHEET)])])
    now, sheet = f"{TRUE}\n\n{drawn}", [*SHEET, drawn, lost]

    def read(old: str) -> tuple[Any, str]:
        record, _reasons = documents._repair_record(documents.DocumentInput(
            "x/RN_1.pdf", "RN_1.pdf", DocType.RN, Program.ej200, pdf, _old(old)),
            _backend(Looks(now, sheet=sheet), Looks(now, sheet=sheet), now))
        assert isinstance(record, documents.RepairRecord)
        return record.extraction.pages[0], record.extraction.page_markdown[1]

    page, text = read(f"{now}\n\n{lost}")
    assert page.outcome is PageOutcome.cross_checked and text == f"{now}\n\n{lost}"
    # Quello che dice il testo del PDF non si cambia, qualunque cosa vedano i due modelli.
    sheet[2] = SHEET[2].replace("0,20", "0,90")
    page, text = read(now.replace("0,20", "0,90"))
    assert text == now


class Unseen(Looks):
    """Non trova nessuna delle righe: risponde che il valore non c'è o non si legge."""

    def answers(self, question: str) -> Any:
        return ({**answer, "value": None, "image": None} for answer in super().answers(question))


@pytest.mark.parametrize(("row", "good"), [
    ("4.1.3", True), ("4.1.3 Clean the bore of the flange", True), ("| 12 | 345 | 6789 |", True),
    ("Reject if over 0,20 mm at the edge", False), ("Turn by 45° at the edge", False)])
def test_un_numero_che_non_si_trova_e_in_dubbio_solo_se_e_una_misura(row: str, good: bool) -> None:
    now = "\n\n".join([*SHEET[:2], row, SHEET[3]])
    page, text = _read(_old(SHORT), Unseen(now), Unseen(now), lines=now)
    assert (page.outcome is PageOutcome.cross_checked) is good and text == now
    assert bool(page.in_doubt) is not good


def test_due_numeri_letti_male_nella_stessa_riga_si_correggono_tutti_e_due() -> None:
    sheet = [*SHEET[:2], "Wear 0,11 mm and 0,125 mm at the rim", SHEET[3]]
    true = "\n\n".join(sheet)
    wrong = true.replace("0,11", "0,9").replace("0,125", "0,92")
    page, text = _read(_old(true), *(Looks(wrong, sheet=sheet) for _ in range(2)), lines=wrong)
    assert page.outcome is PageOutcome.cross_checked and text == true
