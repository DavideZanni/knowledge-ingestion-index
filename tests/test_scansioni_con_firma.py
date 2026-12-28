"""Scansione RN con sopra solo il testo di una firma digitale: si prova con la seconda lettura.

Prima quel testo valeva come prova, quindi ogni numero della pagina risultava inventato e la seconda
lettura non partiva mai. PDF, codici e modelli finti.
"""

import pytest
from fixtures.sintetici.pdf.builder import Img, Page, Run, make_pdf

from ingestion.documents import DocumentInput, ModelBackend, build_artifacts
from ingestion.llm import ModelResult, ModelSettings, ModelUsage
from ingestion.models import DocType, PageOutcome, Program
from ingestion.verify.cross_read import CrossPageOutput

PAGE = ("Visually inspect the actuator body. Crack length max 0.50 mm on part AB1234. "
        "Reject parts beyond limit 4.2 of the table.")
SIGNATURE = ["Digitally signed by Some Invented Person", "Date: 2024.01.02 10:11:12 +01'00'",
             "DN: CN=Some Invented Person, OU=Invented Department"]


class Model:
    """Primo modello (schema RN) o secondo modello (CrossPageOutput), con un testo preparato."""

    def __init__(self, text: str) -> None:
        self.text, self.calls = text, 0

    def call_json(self, request, schema):
        self.calls += 1
        if schema is CrossPageOutput:
            value = schema(lines=[self.text], header_footer=[])
        else:
            value = schema(page_role="content", document_code="RN-EJ-000-0001-01",
                           document_type="RN", issue="01", title=None, issuer=None,
                           part_numbers=[], handwriting_present=False, illegible_count=0,
                           markdown=self.text)
        return ModelResult(value=value, usage=ModelUsage(input_tokens=1, output_tokens=1, calls=1))


def outcome(rows: list[str], second_text: str = PAGE, image: bool = True):
    images = [Img(0, 0, 612, 792)] if image else []
    data = make_pdf([Page(runs=[Run(72, 700 - 12 * i, 8, row) for i, row in enumerate(rows)],
                          images=images)])
    second = Model(second_text)
    settings = ModelSettings(model_id="eu.anthropic.claude-sonnet-5-5")
    backend = ModelBackend(Model(PAGE), settings, cross_client=second, cross_settings=settings)
    document = DocumentInput(key="Manufacturing AI/raw/RN/item.pdf", name="item.pdf",
                             doc_type=DocType.RN, program=Program.ej200, data=data)
    return build_artifacts(document, backend).record.extraction.pages[0].outcome, second.calls


def test_a_signature_over_a_scan_is_not_a_proof():
    assert outcome(SIGNATURE) == (PageOutcome.cross_checked, 1)


def test_the_second_reading_still_finds_a_different_number():
    assert outcome(SIGNATURE, PAGE.replace("0.50", "0.80")) == (PageOutcome.needs_review, 1)


@pytest.mark.parametrize("image", [True, False])
def test_a_page_with_its_own_text_keeps_the_native_proof(image):
    words = PAGE.split()
    rows = [" ".join(words[i:i + 8]) for i in range(0, len(words), 8)]
    assert outcome(rows, image=image) == (PageOutcome.visual, 0)


def test_a_signature_on_a_page_without_image_is_judged_as_before():
    assert outcome(SIGNATURE, image=False) == (PageOutcome.needs_review, 0)
