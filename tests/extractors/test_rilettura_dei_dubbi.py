"""Un modello più bravo rilegge solo le pagine in dubbio, e vale solo quello che è confermato."""

import pytest
from fakes import giro
from fixtures.sintetici.pdf.builder import Img, Page, Run, make_pdf

from ingestion import batch, documents
from ingestion.llm import ModelPermanentError, ModelResult, ModelSettings, ModelUsage
from ingestion.models import DocType, PageOutcome, Program
from ingestion.verify.cross_read import CrossPageOutput

BODY = ["2.1 Inspect the bore of the housing", "Maximum wear 0,05 mm", "Reject if over 0,20 mm"]
BETTER = "eu.anthropic.altro"
RIGHT, WRONG = "\n\n".join(BODY), "\n\n".join([*BODY[:2], "Reject if over 0,90 mm"])


class Reads:
    """Modello finto: la trascrizione data, e per la seconda lettura le righe date."""

    def __init__(self, markdown="", lines="", error=None) -> None:
        self.markdown, self.lines, self.error, self.calls = markdown, lines, error, 0
        self.cap_reached, self.cost_usd = False, 0.0

    def call_json(self, _request, schema) -> ModelResult:
        self.calls += 1
        if self.error:
            raise self.error
        usage = ModelUsage(input_tokens=1, output_tokens=1, calls=1)
        if schema is CrossPageOutput:
            return ModelResult(value=schema(lines=self.lines.split("\n\n")), usage=usage)
        return ModelResult(usage=usage, value=schema(
            page_role="content", document_code="RN-1001", issue="01", document_type="RN",
            title=None, issuer=None, part_numbers=[], handwriting_present=False,
            illegible_count=0, markdown=self.markdown))


def read(first, better=None, second=None, scan=False):
    runs = [Run(40, 700 - 20 * i, 10, line) for i, line in enumerate(BODY)]
    page = Page(images=[Img(0, 0, 612, 792)]) if scan else Page(runs=runs)
    settings = ModelSettings(model_id=giro.MODEL)
    backend = documents.ModelBackend(
        first, settings, dpi=20, cross_client=second, cross_settings=second and settings,
        third_client=better, third_settings=better and ModelSettings(model_id=BETTER))
    record, _reasons = documents._repair_record(documents.DocumentInput(
        "x/RN_1.pdf", "RN_1.pdf", DocType.RN, Program.ej200, make_pdf([page])), backend)
    page = record.extraction.pages[0]
    return page, "\n".join(line.text for line in page.text.lines) if page.text else ""


def test_a_good_page_is_not_read_again():
    better = Reads(RIGHT)
    page, _ = read(Reads(RIGHT), better)
    assert page.outcome is PageOutcome.visual and better.calls == 0


def test_a_wrong_number_is_corrected_by_the_better_model():
    assert read(Reads(WRONG))[0].outcome is PageOutcome.needs_review
    page, text = read(Reads(WRONG), Reads(RIGHT))
    assert page.outcome is PageOutcome.visual and "0,20" in text and "0,90" not in text


def test_the_reading_with_fewer_errors_is_kept():
    worse = "\n\n".join(["Maximum wear 0,07 mm", "Reject if over 0,90 mm"])
    assert "0,05" in read(Reads(worse), Reads(WRONG))[1]
    assert "0,05" in read(Reads(WRONG), Reads(worse))[1]


@pytest.mark.parametrize("first,second,better,good", [
    (RIGHT, WRONG, RIGHT, True),    # il terzo dà ragione al primo
    (WRONG, RIGHT, RIGHT, True),    # il terzo dà ragione al secondo
    (WRONG, RIGHT, WRONG.replace("0,90", "0,70"), False),  # tre letture diverse
])
def test_on_a_scan_two_readings_out_of_three_must_agree(first, second, better, good):
    assert read(Reads(first), None, Reads(lines=second), scan=True
                )[0].outcome is PageOutcome.needs_review
    seconds = Reads(lines=second)
    page, text = read(Reads(first), Reads(better), seconds, scan=True)
    assert page.outcome is (PageOutcome.cross_checked if good else PageOutcome.needs_review)
    assert seconds.calls == 1 and (not good or "0,20" in text)


PAGE = "\n\n".join([*BODY, "Bore 12,5 mm", "Width 7,5 mm", "Code AB12345"])


def test_on_a_scan_every_value_needs_two_different_models():
    """Le prime due letture sbagliano in punti diversi: la terza è confermata un po' da una e un
    po' dall'altra. Se le prime due dicono lo stesso contro la terza, resta il dubbio."""
    first, second = PAGE.replace("12,5", "12,6"), PAGE.replace("7,5", "7,6")
    page, text = read(Reads(first), Reads(PAGE), Reads(lines=second), scan=True)
    assert page.outcome is PageOutcome.cross_checked and "12,5" in text and "7,5" in text
    both = [p.replace("AB12345", "AB12346") for p in (first, second)]
    page, _ = read(Reads(both[0]), Reads(PAGE), Reads(lines=both[1]), scan=True)
    assert page.outcome is PageOutcome.needs_review


def test_a_value_the_pdf_text_does_not_have_is_good_if_two_models_read_it():
    drawn = f"{RIGHT}\n\nBore 12,5 mm"   # una quota disegnata: il testo del PDF non la dice
    assert read(Reads(drawn))[0].outcome is PageOutcome.needs_review
    page, text = read(Reads(drawn), Reads(drawn))
    assert page.outcome is PageOutcome.cross_checked and "12,5" in text
    for other in ("Bore 12,6 mm", "Bore 112,5 mm", "Bore"):   # non è lo stesso dato
        page, _ = read(Reads(drawn), Reads(f"{RIGHT}\n\n{other} \n\nLength 3,5 mm"))
        assert page.outcome is PageOutcome.needs_review


def test_two_models_wrong_in_the_same_way_do_not_hide_the_missing_value():
    page, _ = read(Reads(WRONG), Reads(WRONG))
    assert page.outcome is PageOutcome.needs_review


def test_a_page_the_first_model_cannot_answer_is_read_by_the_other():
    broken = Reads(error=ModelPermanentError("max_tokens", 1))
    assert read(broken)[0].outcome is PageOutcome.failed
    assert read(broken, Reads(RIGHT))[0].outcome is PageOutcome.visual
    second = Reads(lines=RIGHT)   # scansione: la prova è la seconda lettura
    assert read(broken, Reads(RIGHT), second, scan=True)[0].outcome is PageOutcome.cross_checked
    assert second.calls == 1


def test_if_the_better_model_fails_the_first_reading_stays():
    page, text = read(Reads(WRONG), Reads(error=ModelPermanentError("cost_cap", 0)))
    assert page.outcome is PageOutcome.needs_review and "0,05" in text


ENV = {"INGESTION_MODEL_ID": giro.MODEL, "INGESTION_CROSS_MODEL_ID": giro.MODEL,
       "INGESTION_MODEL_REGION": "eu-south-1",
       "INGESTION_SOURCE_PREFIXES": ",".join(batch.EJ200_FOLDERS)}


def test_it_is_off_unless_asked_and_only_rn_ri_and_rdr_change():
    env = {**ENV, "INGESTION_PDF_FIRST": "0", "INGESTION_FIGURES": "0"}
    off = batch.RunConfig.from_env(Program.ej200, env)
    on = batch.RunConfig.from_env(Program.ej200, {**env, "INGESTION_THIRD_MODEL_ID": BETTER})
    assert off.third_model_id is None and on.third_model_id == BETTER
    before, after = batch.model_tags(off), batch.model_tags(on)
    assert {k for k in before if before[k] != after[k]} == {
        DocType.RN, DocType.RI, DocType.RDR}
    assert after[DocType.RN] == f"{before[DocType.RN]}+again.{BETTER}"


@pytest.mark.parametrize("wrong", [giro.MODEL, "us.anthropic.altro"])
def test_the_same_model_or_one_outside_europe_is_refused(wrong):
    with pytest.raises(batch.RunConfigError, match="INGESTION_THIRD_MODEL_ID"):
        batch.RunConfig.from_env(Program.ej200, {**ENV, "INGESTION_THIRD_MODEL_ID": wrong})


def test_the_real_backend_has_the_third_model(monkeypatch):
    monkeypatch.setattr("ingestion.llm.ModelClient.from_settings", lambda s: s.model_id)
    backend = documents.bedrock_backend(giro.MODEL, ledger_path=None, third_model_id=BETTER)
    assert backend.clients == (giro.MODEL, BETTER) and backend.third_settings.model_id == BETTER
