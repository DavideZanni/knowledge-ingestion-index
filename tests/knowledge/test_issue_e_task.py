"""La revisione giusta, la copia più completa e i titoli di task dopo «0.010 in»."""

import json

import pytest

from ingestion.knowledge.build import build_index
from ingestion.knowledge.codes import catalog_code, catalog_key, code_without_issue
from ingestion.knowledge.entries import CatalogDoc, Entries
from ingestion.knowledge.text import scan_tasks


def catalog(*docs: CatalogDoc) -> tuple[list[dict], dict]:
    index = build_index("ej200", Entries(catalog=list(docs)), version="p")
    return json.loads(index.files["catalog.json"]), json.loads(index.files["uncertainty.json"])


def doc(code: str, issue: str | None, name: str = "a", **fields) -> CatalogDoc:
    return CatalogDoc(**{"code": code, "kind": "RN", "document_id": name, "lines": ("testo",),
                         "issue": issue, **fields})


@pytest.mark.parametrize(("code", "issue", "base"), [
    ("X-1000-09", "9", "X-1000"), ("X-1000-09", "09", "X-1000"), ("X-1000", "09", "X-1000"),
    ("X-1000-ISSUE 02", "02", "X-1000"), ("X 1000 - 3", "03", "X 1000"),
    ("X-1000-A", "a", "X-1000"), ("X-1000-07", "08", "X-1000-07"), ("X-1000-07", None, "X-1000-07"),
    ("EF-5", "5", "EF-5")])  # «EF» da solo non è un codice
def test_the_issue_is_taken_off_only_when_it_is_the_issue(code, issue, base):
    assert code_without_issue(code, issue) == base


def test_the_catalog_has_one_publication_for_every_way_of_writing_the_issue():
    rows, _ = catalog(doc("X-1000-08", "08", "a"), doc("X-1000-09", "9", "b"))
    assert [(r["code"], r["issue"], r["references"]) for r in rows] == [
        ("X-1000", "9", ["X-1000-09"]), ("X-1000-08", "08", [])]
    assert catalog_code("X-1000-08", "08") == ("X-1000-08", ())
    assert catalog_key("RN", "X-1000-09", "9") == catalog_key("RN", "X-1000", "09")


def test_of_two_copies_the_complete_one_stays():
    rows, doubts = catalog(
        doc("X-1", "01", "a", lines=(), published=False),
        doc("X-1", "01", "b", lines=("[pagina 2 non letta]",), partial=True, reasons=("r",)),
        doc("X-1", "01", "c"))
    assert [(r["document_id"], r["published"]) for r in rows] == [("c", True)]
    assert "catalog_duplicate_differs" in doubts["catalog"][0]["reasons"]
    rows, _ = catalog(doc("X-1", "01", "b"), doc("X-1", "01", "a"))
    assert rows[0]["document_id"] == "a"


TASK_1, TASK_2 = "72-00-01-200-001", "72-00-01-200-002"


@pytest.mark.parametrize(("before", "opens"), [
    ("Maximum depth 0.010 in", True), ("Drill 1/2 in", True), ("Remove 1 1/2 in**", True),
    ("Limit .020 in", True), ("Radius 3 in", True),
    ("Do the check described in", False), ("Refer to", False), ("Limit is 0.5 (", False),
    ("Do TASK 72-00-01-200-001 in", False), ("See step 72-00-01 in", False)])
def test_inches_do_not_leave_the_sentence_open(before, opens):
    lines = [f"TASK {TASK_1}", "testo", before, f"TASK {TASK_2}", "altro"]
    assert (TASK_2 in scan_tasks(lines).ranges) is opens
