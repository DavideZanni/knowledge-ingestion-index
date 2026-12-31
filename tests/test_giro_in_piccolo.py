"""`run --limit N`: si leggono al massimo N documenti, e il giro dopo va avanti da lì (MI-02)."""

import json

import pytest
from fakes import giro
from test_giro_solo_rdr import ENV, RDR, run

from ingestion import batch, cli


@pytest.fixture
def world(monkeypatch):
    ids = iter(f"r{n}" for n in range(1, 9))
    monkeypatch.setattr(batch, "new_run_id", lambda _now: next(ids))
    return giro.Source(giro.repairs(5)), giro.Store(), giro.Model()


def _in_index(store, run_id: str) -> int:
    report = json.loads(store.objects[f"reports/ej200/runs/{run_id}/report.json"])
    return report["knowledge"]["documents"]


def test_ogni_giro_ne_legge_pochi_e_va_avanti(world):
    source, store, model = world
    done = [run(source, store, model, "--limit", "2")["counts"].get("skipped", 0)
            for _ in range(4)]
    assert done == [3, 3, 4, 5]
    assert [_in_index(store, f"r{n}") for n in (1, 2, 3)] == [2, 4, 5]
    calls = model.calls
    run(source, store, model)   # il giro intero non ha più niente da leggere
    assert model.calls == calls


def test_quelli_gia_letti_non_contano_e_il_tipo_si_sceglie_ancora(world):
    source, store, model = world
    run(source, store, model)
    source.files[RDR] = giro.pdf("RDR finta senza decisione")
    source.files[f"{giro.RN_FOLDER}RN_NUOVA.pdf"] = giro.pdf("RN-7777 nuova")
    assert run(source, store, model, "--limit", "1", "--only", "RDR")["counts"]["skipped"] == 6
    assert "RDR_900" in "".join(store.objects) and "RN_NUOVA" not in "".join(store.objects)


@pytest.mark.parametrize("limit", ["0", "-3"])
def test_un_numero_sbagliato_non_fa_partire_niente(limit, capsys):
    assert cli.main(["run", "--program", "ej200", "--limit", limit], environ=ENV,
                    run_factory=lambda _env: None) == 2
    assert "invalid --limit" in capsys.readouterr().err
