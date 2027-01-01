"""Un data module LEAP è tutto un solo task, con il codice del documento. Codici inventati."""

import json

from ingestion.knowledge.build import build_index
from ingestion.knowledge.ingestion import read_ingestion_records
from ingestion.knowledge.text import document_task

CODE = "LEAP-00-99-88-77-01A-123A-D"
OTHER = "LEAP-00-99-00-00-00A-018A-D"
BODY = ("<!-- page 1 -->", "PROCEDURA", f"Vedi {CODE} per i dettagli", "Passo 1",
        "<!-- page 2 -->", "Passo 2", "")


def test_the_code_alone_on_a_line_or_in_a_header_confirms_the_name():
    lines = ("<!-- page 1 -->", CODE, "Passo 1", f"{OTHER} Riferimento", "")
    assert document_task(lines, (None, f"SPM_{CODE}_ch1")) == {CODE: (2, 4)}
    spaced = ("<!-- page 1 -->", f"**{CODE.replace('-', ' – ')}**", "Passo 1")
    assert document_task(spaced, (CODE,)) == {CODE: (2, 3)}
    assert document_task(BODY, (CODE,), (f"Motore   {CODE}   Pagina 1",)) == {CODE: (2, 6)}


def test_the_name_alone_or_a_citation_is_not_enough():
    assert document_task(BODY, (CODE,)) == {}
    assert document_task(BODY, (CODE,), (f"Pagina 1  {OTHER}", f"X{CODE}Y")) == {}
    assert document_task(BODY, ("SPM_PROVA",), (CODE,)) == {}
    assert document_task(("<!-- page 1 -->", ""), (CODE,), (CODE,)) == {}


def test_the_task_is_in_the_index():
    text = {"lines": [{"text": "Passo 1"}, {"text": "Passo 2"}], "header_footer": [CODE]}
    record = {"document": {"doc_code": CODE}, "status": "ok", "extraction": {
        "doc_type": "RM", "pages": [{"page_number": 1, "outcome": "native", "text": text}]}}
    name = f"MANUAL_{CODE}_ch1"
    entries, skipped = read_ingestion_records(
        [(f"rm/{name}/{name}.json", json.dumps(record).encode())], "civil")
    index = build_index("civil", entries, version="prova")
    assert not skipped and index.tasks == 1 and not index.report.without_tasks
    assert json.loads(index.files["tasks.json"]) == [
        {"manual": name, "task": CODE, "line_start": 2, "line_end": 3}]
