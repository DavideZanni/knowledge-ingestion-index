"""Lo stesso DR in PDF e in Word: si usa il PDF e il rapporto lo dice, senza dare un errore."""

import io

from docx import Document
from fakes import giro

from ingestion import batch, run_summary


def word(text: str) -> bytes:
    document, out = Document(), io.BytesIO()
    document.add_paragraph(text)
    document.save(out)
    return out.getvalue()


def run(names: dict[str, bytes]) -> tuple[batch.RunReport, str]:
    store = giro.Store()
    source = giro.Source({batch.CIVIL_PREFIX + name: data for name, data in names.items()})
    report = batch.run(giro.config(), giro.factory(source, store), run_id="r1")
    return report, store.objects["reports/civil/ultimo.md"].decode()


def test_the_word_with_the_name_of_a_pdf_is_not_a_failure():
    report, page = run({"DR_A1.pdf": giro.pdf("DR finto"), "DR_A1.docx": word("Procedura finta")})
    outcomes = giro.by_name(report)
    assert outcomes["DR_A1.docx"].skipped == "same_name_pdf"
    assert outcomes["DR_A1.pdf"].skipped is None and outcomes["DR_A1.pdf"].markdown == "complete"
    assert report.counts["failed"] == 0
    look = [o.source for o in run_summary.to_look_at(report)]
    assert look == [batch.CIVIL_PREFIX + "DR_A1.pdf"]  # senza modello il PDF resta a metà
    assert "Word non usati, perché c'è il PDF con lo stesso nome (1):" in page
    assert f"- {batch.CIVIL_PREFIX}DR_A1.docx" in page


def test_two_files_of_the_same_kind_are_still_a_conflict():
    report, _page = run({"DR_A1.pdf": giro.pdf("uno"), "dr_a1.PDF": giro.pdf("due")})
    assert sorted(o.reasons for o in report.outcomes if "name_conflict" in o.reasons) == [
        ("name_conflict",)]
    assert not report.complete


def test_a_newer_word_is_still_used():
    report, _page = run({"DR_A1_rev1.pdf": giro.pdf("uno"), "DR_A1_rev2.docx": word("due")})
    outcomes = giro.by_name(report)
    assert outcomes["DR_A1_rev1.pdf"].skipped == "older_revision"
    assert outcomes["DR_A1_rev2.docx"].skipped is None
