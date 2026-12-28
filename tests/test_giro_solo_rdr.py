"""`run --only RDR`: si lavorano solo le RDR, l'indice resta intero."""

import io
import json

import pytest
from fakes import giro

from ingestion import batch, cli
from ingestion.models import DocType, Program

RDR = "Manufacturing AI/raw/RDR - FONTE_1/RDR_900.pdf"
ENV = {"INGESTION_MODEL_ID": giro.MODEL, "INGESTION_CROSS_MODEL_ID": giro.MODEL,
       "INGESTION_MODEL_REGION": "eu-south-1",
       "INGESTION_SOURCE_PREFIXES": ",".join(batch.EJ200_FOLDERS)}


def run(source, store, model, *options: str) -> dict:
    out = io.StringIO()
    code = cli.main(["run", "--program", "ej200", *options], environ=ENV, stdout=out,
                    run_factory=lambda _env: giro.factory(source, store,
                                                          giro.model_backend(model)))
    assert code in {0, 1}
    return json.loads(out.getvalue())


def test_only_rdr_leaves_the_other_documents_in_the_index(monkeypatch):
    ids = iter(["r1", "r2", "r3"])
    monkeypatch.setattr(batch, "new_run_id", lambda _now: next(ids))
    source, store, model = giro.Source(giro.repairs(6)), giro.Store(), giro.Model()
    assert run(source, store, model)["knowledge"] == "published"
    source.files[RDR] = giro.pdf("RDR finta senza decisione")
    source.files[f"{giro.RN_FOLDER}RN_NUOVA.pdf"] = giro.pdf("RN-7777 nuova")
    calls = model.calls
    summary = run(source, store, model, "--only", "rdr")
    assert summary["counts"]["skipped"] == 7 and model.calls == calls
    report = json.loads(store.objects["reports/ej200/runs/r2/report.json"])
    assert report["knowledge"]["documents"] == 6
    assert "RDR_900" in "".join(store.objects)
    # Il giro completo dopo lavora la RN nuova.
    assert run(source, store, model)["counts"]["skipped"] == 7
    assert json.loads(store.objects["reports/ej200/runs/r3/report.json"])["knowledge"][
        "documents"] == 7


@pytest.mark.parametrize("names", ["", "XYZ", "TM"])
def test_a_wrong_type_does_not_start(names, capsys):
    assert cli.main(["run", "--program", "ej200", "--only", names], environ=ENV,
                    run_factory=lambda _env: None) == 2
    assert "invalid --only" in capsys.readouterr().err


def test_dr_means_pdf_and_word():
    assert batch.selected_types(Program.civil, "dr,sp") == {DocType.DR, DocType.DR_PROC,
                                                            DocType.SP}
