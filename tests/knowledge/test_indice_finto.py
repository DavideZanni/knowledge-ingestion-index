"""Un indice finto, salvato in `tests/fixtures/indice/`: è il formato che legge cycle-validation-v2.

Se il test fallisce il formato è cambiato. Prima di accettarlo si controlla che la validazione apra
ancora l'indice nuovo; poi si riscrivono i file:  python tests/knowledge/test_indice_finto.py
"""

import json
from pathlib import Path

import pytest

from ingestion.knowledge.build import KnowledgeIndex, build_index
from ingestion.knowledge.ingestion import read_ingestion_records

FOLDER = Path(__file__).resolve().parents[1] / "fixtures" / "indice"
VERSION = "prova"


def record(kind: str, name: str, *, status: str = "ok", reasons: tuple[str, ...] = (),
           document: dict | None = None, lines: tuple[str, ...] = (), **extraction):
    fields = {"doc_type": kind, **extraction}
    if lines:
        fields["pages"] = [{"page_number": 1, "outcome": "native",
                            "text": {"lines": [{"text": line} for line in lines]}},
                           {"page_number": 2, "outcome": "failed", "text": None}]
    body = {"document": document or {}, "status": status, "reasons": list(reasons),
            "extraction": fields}
    return f"{kind.lower()}/{name}/{name}.json", json.dumps(body).encode()


def civil() -> KnowledgeIndex:
    manual = {"doc_code": "ABC-1", "version": {"label": "ch2"}}
    records = [
        record("RM", "MANUAL_ABC-1", document=manual, lines=(
            "TASK 72-00-01-100-801", "1. Clean the part, maximum depth 0.010 in",
            "TASK 72-00-01-300-802", "Refer to", "TASK 72-00-01-100-801 (CLEANING)",
            "72-00-01, REPAIR 001", "Polish to Ra 0.8")),
        record("SPM", "SPM_1", lines=("70-00-01 Pulizia", "TASK 70-00-01-100-001", "Testo")),
        record("DR_PROC", "DR_P1", sections=[{"title": "Procedura", "paragraphs": ["Passo uno"]}],
               tables=[{"section_index": 0, "rows": [["Quota", "Valore"], ["A", "1.5 mm"]]}]),
        record("TM", "TM_1", plates=[{"plate": "T 1", "functions": ["Tornio"]},
                                     {"plate": "T-2", "functions": ["Fresa", "Foro"]}]),
        record("SP", "SP_1", status="needs_review", reasons=("fidelity_check_failed",),
               table_id="fpi", edition="3", document={"version": {"label": "rev3"}},
               rows=[{"scheda": "AB-1", "trattamento": "FPI", "genx": "X", "leap": ""},
                     {"scheda": "AB/2", "trattamento": "FPI", "genx": "", "leap": "X"},
                     {"scheda": "AB2", "trattamento": "FPI", "genx": "", "leap": ""}]),
        record("DR", "DR_1", document={"doc_code": "DR-1"}, recommendations=[
            {"serial": "SN1", "decision": "Repair", "condition_no": 1,
             "task_refs": ["72-00-01-300-802"]}]),
    ]
    return index("civil", records)


def ej200() -> KnowledgeIndex:
    records = [
        record("RDR", "RDR_1", rdr_no="EJ90X1R-01", rdr_base="EJ90X1", issue_no="01",
               lines=("Decision of approval nominee", "Limit 0.5 mm")),
        record("RN", "RN_A", document_code="RN-1000-07", issue="07", title="Riparazione",
               page_markdown={"1": "# Titolo\n| A | B |\n|---|---|\n| 1 | 2 |",
                              "2": "> [FIGURE] Figure 2\n> Ø 12.5"}),
        record("RN", "RN_B", document_code="RN-1000-08", issue="8", status="blocked",
               reasons=("model_unavailable",), page_markdown={"1": "Testo letto a metà"},
               pages=[{"page_number": 1, "outcome": "native"},
                      {"page_number": 2, "outcome": "failed"}]),
        record("RI", "EF_1", document_code="EF 5", issue="A", page_markdown={"1": "Testo"}),
    ]
    return index("ej200", records)


def index(program: str, records) -> KnowledgeIndex:
    entries, skipped = read_ingestion_records(records, program)
    assert not skipped
    return build_index(program, entries, version=VERSION)


INDEXES = {"civil": civil, "ej200": ej200}


@pytest.mark.parametrize("program", INDEXES)
def test_the_index_is_the_one_the_validation_reads(program):
    folder = FOLDER / program
    saved = {path.relative_to(folder).as_posix(): path.read_text("utf-8")
             for path in folder.rglob("*") if path.is_file()}
    assert {name: data.decode() for name, data in INDEXES[program]().files.items()} == saved


if __name__ == "__main__":
    import shutil

    for name, build in INDEXES.items():
        shutil.rmtree(FOLDER / name, ignore_errors=True)
        for path, data in build().files.items():
            target = FOLDER / name / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
