"""Il Markdown di un documento si capisce da solo: scheda in cima, avvisi in italiano, testo in
paragrafi. Documenti inventati."""

from fakes import giro
from fixtures.sintetici.pdf.builder import Page, Run, make_pdf

from ingestion import batch
from ingestion.document_card import card_of, page_ranges
from ingestion.document_markdown import (
    MarkdownBlock,
    MarkdownDocument,
    MarkdownSection,
    document_from_pages,
    render_document_markdown,
)
from ingestion.models import DocType


def _lines(*rows: tuple[str, float]) -> bytes:
    return make_pdf([Page(runs=[Run(50, y, 10, text) for text, y in rows])])


def _civil(data: bytes) -> str:
    result = batch.run_job(batch.Job("k", DocType.RM, "MANUAL_XYZ_ch72.pdf", data))
    assert result.markdown is not None
    return result.markdown.decode()


def test_a_manual_opens_with_its_card_and_keeps_paragraphs_together():
    page = _civil(_lines(
        ("ENGINE MANUAL", 740), ("TASK 72-00-01-300-802", 700), ("Clean the surface", 660),
        ("with a soft cloth.", 648), ("Then dry it.", 600),
        *((f"Ordinary text number {n}", 560 - 30 * n) for n in range(6))))
    assert page.startswith("# MANUAL_XYZ_ch72\n\n| | |\n|---|---|\n| **File di partenza** | ")
    assert "| **Codice** | XYZ |\n| **Capitolo** | ch72 |\n| **Pagine** | 1 |" in page
    assert "| **Stato** | ✅ letto |" in page and "Incompleto" not in page
    assert "\n### TASK 72-00-01-300-802\n" in page
    assert "Clean the surface  \nwith a soft cloth.\n\nThen dry it." in page


def test_a_task_cited_at_the_end_of_a_sentence_is_not_a_title():
    page = _civil(_lines(("Polish the area. Refer to", 700), ("TASK 70-00-01-100-001", 688),
                         *((f"Ordinary text number {n}", 560 - 30 * n) for n in range(6))))
    assert "### TASK" not in page and "Refer to  \nTASK 70-00-01-100-001" in page


def test_a_repair_shows_code_issue_and_keeps_the_lines_of_the_page():
    source, store = giro.Source(giro.repairs(1)), giro.Store()
    batch.run(giro.ej200_config(), giro.factory(source, store,
                                                giro.model_backend(giro.Model())), run_id="r1")
    page = store.objects["file_ingestion/ej200/rn/RN_000/RN_000.md"].decode()
    assert "| **Codice** | RN-1000 |\n| **Revisione** | 01 |" in page
    assert "line 0  \n" in page and "line 7  \n" not in page


def test_what_is_missing_is_said_at_the_top_in_plain_words():
    text = render_document_markdown(MarkdownDocument(
        "RN_1.pdf", (MarkdownSection("Pagina PDF 1", (MarkdownBlock("aside", "Testata: A"),)),),
        complete=False, limitations=("Pagine 3–5: non lette.",), notes=("Scansione.",)))
    assert "> ⚠️ **Incompleto" in text and "> - Pagine 3–5: non lette." in text
    assert "> Da sapere:\n>\n> - Scansione." in text and "\n*Testata: A*\n" in text
    empty = render_document_markdown(document_from_pages("a.pdf", []))
    assert "Mancano delle pagine" in empty


def test_the_card_never_invents_what_is_missing():
    card = card_of({"extraction": None, "document": {"doc_code": "sha256-abc", "doc_type": "RN"}})
    assert (card.kind, card.code, card.version, card.pages) == ("RN", None, None, None)
    card = card_of({"status": "blocked", "extraction": {"doc_type": "RN", "pages": [
        {"page_number": n, "outcome": o} for n, o in enumerate(
            ("native", "needs_review", "needs_review", "failed"), 1)]}})
    assert card.state == "⛔ incompleto"
    assert card.to_look_at == "non letto: pagina 4; da controllare: pagine 2–3"
    assert page_ranges([]) == "" and page_ranges([5, 1, 2]) == "1–2, 5"
