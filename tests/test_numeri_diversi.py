"""I numeri delle pagine solo immagine, confrontati con la lettura di prima (MI-15): 0 $."""

import io
import json
from typing import Any

import pytest
from fakes import giro
from test_prova_piccola import ENV, world  # noqa: F401 - la fixture

from ingestion import cli
from ingestion.trial_numbers import REPORT, NumbersCount, compare, count_numbers, last_trial

OLD, NEW = "eu.anthropic.sonnet", "eu.anthropic.haiku"


def _record(model: str, *pages: str, outcome: str = "cross_checked", **more: Any) -> dict[str, Any]:
    return {"extraction": {
        "page_markdown": {str(n): text for n, text in enumerate(pages, 1)},
        "pages": [{"page_number": n, "outcome": outcome, **more, "text": {
            "model": model, "lines": [{"text": line} for line in text.splitlines()],
            "cells": [], "header_footer": ["Sheet 5"]}} for n, text in enumerate(pages, 1)]}}


def _found(old: str, new: str, **more: Any) -> list[tuple[str | None, str | None]]:
    return [(d.before, d.now) for d in compare(
        _record(OLD, old), _record(NEW, new, **more), NumbersCount())]


@pytest.mark.parametrize(("old", "new", "expected"), [
    ("Wear limit 0.35 mm", "Wear limit 0,35 mm", []),                     # stesso numero
    ("Wear limit 0.35 mm", "Wear limit 0.85 mm", [("0.35", "0.85")]),     # una cifra
    ("| A | 1.25 | 7.5 |", "| A | 1.25 | 17.5 |", [("7.5", "17.5")]),
    ("Wear limit 0.35 mm\nBolt 12", "Wear limit 0.35 mm", [("12", None)]),
    ("Wear limit 0.35 mm", "Wear limit 0.35 mm\nBolt torque 44 Nm", [(None, "44")]),
    ("Page text", "Page text 5", []),                                     # «Sheet 5» c'era già
    ("Text", "Text\n> R 9.75", [])])                                      # riga di un disegno
def test_i_numeri_diversi(old: str, new: str, expected: list[Any]) -> None:
    assert _found(old, new) == expected


def test_una_quota_letta_nel_disegno_non_e_un_numero_perso() -> None:
    figure = {"kind": "drawing", "dimensions": [{"value": "R 9.75", "tolerance": "0.05"}]}
    assert _found("Radius 9.75 0.05", "Radius", figures=[figure]) == []


def test_si_guardano_solo_le_pagine_buone_lette_da_modelli_diversi() -> None:
    count, page = NumbersCount(), "Limit 0.35"
    assert compare(_record(OLD, page), _record(NEW, "Limit 0.85", outcome="visual"), count) == []
    assert compare(_record(NEW, page), _record(NEW, "Limit 0.85"), count) == []
    assert (count.documents, count.pages, count.same_model) == (2, 0, 1)
    assert compare(_record(OLD, page, page), _record(NEW, page, "Limit 0.85"), count)[0].page == 2
    assert (count.pages, count.equal, count.numbers, count.one_digit) == (2, 1, 2, 1)


def _store(**documents: tuple[dict[str, Any], dict[str, Any]]) -> giro.Store:
    store = giro.Store()
    store.put("prove/r1/report.md", b"x")
    store.put("prove/r2/report.md", b"x")
    store.put("prove/r3/file_ingestion/ej200/rn/A/A.json", b"{}")   # rimasta a metà
    for name, (old, new) in documents.items():
        key = f"file_ingestion/ej200/{name[:2].lower()}/{name}/{name}.json"
        store.put(key, json.dumps(old).encode())
        store.put(f"prove/r2/{key}", json.dumps(new).encode())
        store.put(f"prove/r2/{key.replace('.json', '.source.json')}", b"{}")
    return store


def test_il_comando_guarda_l_ultima_prova_e_a_schermo_non_dice_i_numeri() -> None:
    store = _store(RN_1=(_record(OLD, "Limit 0.35 mm"), _record(NEW, "Limit 0.85 mm")),
                   RI_1=(_record(OLD, "Bolt 12 | x"), _record(NEW, "Other text")),
                   RI_2=({"extraction": None}, _record(NEW, "Text")))
    before, out = dict(store.objects), io.StringIO()
    code = cli.main(["numbers", "--program", "ej200"], environ=ENV, stdout=out,
                    run_factory=lambda _env: giro.factory(giro.Source({}), store, lambda: None))
    said = json.loads(out.getvalue())
    assert (code, said["folder"]) == (0, "prove/r2/")
    assert said["scans"]["RN"]["one_digit"] == said["scans"]["RI"]["lost"] == 1
    assert "0.35" not in out.getvalue() and "RN_1" not in out.getvalue()
    # Scrive solo il suo elenco, con le righe più sospette per prime.
    assert set(store.objects) - set(before) == {f"prove/r2/{REPORT}"}
    page = store.objects[f"prove/r2/{REPORT}"].decode()
    assert "| RN_1 | 1 | 0.35 | 0.85 | Limit 0.85 mm |" in page
    assert page.index("RN_1") < page.index("| RI_1 | 1 | 12 | - | Bolt 12 x |")


def test_senza_prove_non_c_e_niente_da_contare() -> None:
    assert last_trial(giro.Store()) is None
    out = io.StringIO()
    assert cli.main(["numbers", "--program", "ej200"], environ=ENV, stdout=out, run_factory=lambda
                    _env: giro.factory(giro.Source({}), giro.Store(), lambda: None)) != 0
    assert json.loads(out.getvalue()) == {"folder": None, "scans": {}}


def test_un_documento_nuovo_non_ha_niente_con_cui_confrontarsi() -> None:
    store = _store(RN_1=(_record(OLD, "Text"), _record(NEW, "Text")))
    del store.objects["file_ingestion/ej200/rn/RN_1/RN_1.json"]
    assert count_numbers(store, "prove/r2/") == {}


def test_ogni_prova_lo_fa_da_sola(world) -> None:  # noqa: F811
    store, _model, _seen, command = world
    command("run")
    _code, said = command("trial", "--limit", "2", "--yes")
    assert said["scans"]["RN"]["documents"] == 2
    assert json.loads(store.objects[said["folder"] + "numeri.json"])["scans"] == said["scans"]
    assert store.objects[said["folder"] + REPORT].decode().startswith("# Numeri diversi")
