"""Un modello non può confermare sé stesso (MI-15): la terza lettura vale solo se le dà ragione un
modello diverso, anche quando la seconda l'ha fatta il modello più bravo."""

import pytest
from extractors.test_rdr_con_foto import CAPTION, text_page
from extractors.test_rilettura_dei_dubbi import BETTER, RIGHT, WRONG, Reads
from fakes import giro
from fixtures.sintetici.pdf.builder import Img, Page, make_pdf
from test_rdr_in_dubbio import Answers

from ingestion import documents
from ingestion.llm import ModelPermanentError, ModelSettings
from ingestion.models import DocType, PageOutcome, Program

HAIKU, SONNET = (ModelSettings(model_id=name) for name in (giro.MODEL, BETTER))


def _repair(first: Reads, second: Reads, better: Reads, second_model: ModelSettings) -> PageOutcome:
    backend = documents.ModelBackend(first, HAIKU, dpi=20, cross_client=second,
                                     cross_settings=second_model, third_client=better,
                                     third_settings=SONNET)
    data = make_pdf([Page(images=[Img(0, 0, 612, 792)])])
    record, _reasons = documents._repair_record(documents.DocumentInput(
        "x/RN_1.pdf", "RN_1.pdf", DocType.RN, Program.ej200, data), backend)
    return record.extraction.pages[0].outcome


@pytest.mark.parametrize(("first", "second_model", "outcome"), [
    (WRONG, HAIKU, PageOutcome.cross_checked),    # due modelli diversi dicono lo stesso
    (WRONG, SONNET, PageOutcome.needs_review),    # lo stesso modello due volte
    (RIGHT, SONNET, PageOutcome.cross_checked)])  # prima e seconda, di modelli diversi
def test_nelle_rn_conferma_solo_un_modello_diverso(
        first: str, second_model: ModelSettings, outcome: PageOutcome) -> None:
    assert _repair(Reads(first), Reads(lines=RIGHT), Reads(RIGHT), second_model) is outcome


def test_se_il_primo_non_risponde_non_basta_un_modello_due_volte() -> None:
    broken = Reads(error=ModelPermanentError("server", 1))
    assert _repair(broken, Reads(lines=RIGHT), Reads(RIGHT), HAIKU) is PageOutcome.cross_checked
    assert _repair(broken, Reads(lines=RIGHT), Reads(RIGHT), SONNET) is PageOutcome.needs_review


@pytest.mark.parametrize(("second_model", "outcome"), [
    (HAIKU, PageOutcome.cross_checked), (SONNET, PageOutcome.needs_review)])
def test_nelle_rdr_conferma_solo_un_modello_diverso(
        second_model: ModelSettings, outcome: PageOutcome) -> None:
    pages = [text_page(*(f"The damage on the part is on row {i} of the sheet" for i in range(6))),
             Page(images=[Img(40, 100, 520, 600)])]
    first, better = Answers(photo=CAPTION.replace("0.35", "0.55")), Answers()
    second = Answers()
    record = documents.build_artifacts(documents.DocumentInput(
        "x/RDR.pdf", "RDR.pdf", DocType.RDR, Program.ej200, make_pdf(pages)),
        documents.ModelBackend(first, HAIKU, dpi=20, rdr_text_only=True, cross_client=second,
                               cross_settings=second_model, third_client=better,
                               third_settings=SONNET)).record
    assert record.extraction.pages[1].outcome is outcome
    assert second_model is HAIKU or len(second.asked) == 1   # non la si paga due volte per niente
