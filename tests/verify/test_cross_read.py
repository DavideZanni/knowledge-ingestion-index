"""Seconda lettura delle pagine senza prova nativa (D-115). Client finti, nessuna rete."""

import pytest

from ingestion.extractors.repair_reader import RepairPageInput, RepairReader, RepairReadSettings
from ingestion.extractors.repair_verify import judge_page
from ingestion.extractors.sp import visual_pages
from ingestion.llm import ModelPermanentError, ModelResult, ModelSettings, ModelUsage
from ingestion.models import (
    GlyphHealth,
    PageOutcome,
    PageProfile,
    PageResult,
    PageSource,
    PageText,
    ReasonCode,
    StepVersion,
    TextLine,
)
from ingestion.readers.visual import VisualPageInput, VisualReader, VisualReadSettings
from ingestion.verify.cross_read import (
    CrossPageOutput,
    CrossReader,
    CrossReadSettings,
    CrossVerdict,
    Reading,
    compare,
    frame_line,
    reading_of_output,
)

SONNET = "eu.anthropic.claude-sonnet-5-5"
HAIKU = "eu.anthropic.claude-haiku-5-5"
PAGE = ("Visually inspect the actuator body. Crack length max 0.50 mm on P/N CE123456-0005. "
        "Reject parts beyond limit 4.2 of table 3.")
STEP = StepVersion(name="test", version="0")


def usage():
    return ModelUsage(input_tokens=1, output_tokens=1, calls=1)


class SecondModel:
    """The cheaper model: one scripted transcription, or an error."""

    def __init__(self, lines=None, error=None, headers=()):
        self.lines, self.error, self.requests = lines, error, []
        self.headers = list(headers)

    def call_json(self, request, schema):
        self.requests.append(request)
        assert schema is CrossPageOutput
        if self.error is not None:
            raise self.error
        return ModelResult(value=CrossPageOutput(lines=self.lines, header_footer=self.headers),
                           usage=usage())


def cross_reader(client):
    return CrossReader(client, CrossReadSettings(model=ModelSettings(model_id=HAIKU), dpi=200),
                       render=lambda n: b"png")


def scan_profile(n=1):
    return PageProfile(page_number=n, has_text=False, glyph_health=GlyphHealth.ok,
                       image_cover=1.0, vector_text=False, ruled_tables=0, rotation=0)


# --- Confronto -----------------------------------------------------------------------------------


def test_same_reading_agrees_even_with_the_other_decimal_separator():
    verdict = compare(PAGE, PAGE.replace("0.50", "0,50"))
    assert verdict.agree and verdict.coverage == (1.0, 1.0)


@pytest.mark.parametrize("second", [
    PAGE.replace("0.50", "0.30"),               # a value read differently
    PAGE.replace("CE123456-0005", "CE123456-0006"),
    PAGE + " Torque 12 Nm on bolt B-17.",       # the first reading omitted data
])
def test_a_critical_value_read_differently_disagrees(second):
    verdict = compare(PAGE, second)
    assert not verdict.agree
    assert verdict.missing_in_second or verdict.missing_in_first


def test_too_few_common_words_disagree():
    assert not compare(PAGE, "Crack 0.50 mm CE123456-0005 4.2 3").agree


def test_an_empty_reading_never_agrees():
    assert not compare(PAGE, "").agree and not compare("", "").agree


def test_detail_has_counts_and_never_the_values():
    detail = compare(PAGE, PAGE.replace("0.50", "0.30")).detail()
    assert detail["cross_read"] == "disagree"
    assert "0.30" not in str(detail) and "0.50" not in str(detail)


def test_the_second_model_sees_only_the_image():
    client = SecondModel(lines=[PAGE])
    assert cross_reader(client).check(1, PAGE).agree
    blocks = client.requests[0].messages[0].blocks
    assert len(blocks) == 1 and not hasattr(blocks[0], "text")


def test_a_failed_second_reading_does_not_prove_the_page():
    verdict = cross_reader(SecondModel(error=ModelPermanentError("refusal", 1))).check(1, PAGE)
    assert not verdict.agree and verdict.detail() == {"cross_read": "failed:refusal"}


# --- RN/RI: judge_page e RepairReader ------------------------------------------------------------


def judge(cross):
    return judge_page(1, scan_profile(), None, None, PAGE, step=STEP, model=SONNET,
                      prompt_version="p", cross=cross).result


def test_scan_page_confirmed_by_the_second_reading_is_cross_checked():
    result = judge(compare(PAGE, PAGE))
    assert result.outcome is PageOutcome.cross_checked and result.reasons == []


@pytest.mark.parametrize("cross", [None, CrossVerdict(agree=False),
                                   CrossVerdict(agree=False, failure="timeout")])
def test_scan_page_without_agreement_stays_to_review(cross):
    result = judge(cross)
    assert result.outcome is PageOutcome.needs_review
    assert result.reasons == [ReasonCode.fidelity_check_failed]


class FirstModel:
    def call_json(self, request, schema):
        value = schema(page_role="content", document_code=None, document_type=None, issue=None,
                       title=None, issuer=None, part_numbers=[], handwriting_present=False,
                       illegible_count=0, markdown=PAGE)
        return ModelResult(value=value, usage=usage())


def repair_reader(second):
    settings = RepairReadSettings(model=ModelSettings(model_id=SONNET), dpi=200)
    return RepairReader(FirstModel(), settings, render=lambda n: b"png",
                        cross=cross_reader(second))


def test_repair_reader_asks_the_second_model_only_without_a_native_proof():
    second = SecondModel(lines=[PAGE])
    scan = repair_reader(second).read_page_report(
        RepairPageInput(page_number=1, profile=scan_profile()))
    assert scan.result.outcome is PageOutcome.cross_checked
    assert scan.detail["proof"] == "cross_read" and len(second.requests) == 1

    layer = PageText(page_number=1, source=PageSource.native, reader=STEP,
                     lines=[TextLine(text=PAGE, bbox=None)])
    profile = scan_profile().model_copy(update={"has_text": True, "image_cover": 0.0})
    repair_reader(second).read_page_report(
        RepairPageInput(page_number=1, profile=profile, proof=layer, native_text=layer))
    assert len(second.requests) == 1  # native proof: no second reading


def test_repair_reader_keeps_the_page_to_review_when_readings_differ():
    report = repair_reader(SecondModel(lines=[PAGE.replace("0.50", "0.80")])).read_page_report(
        RepairPageInput(page_number=1, profile=scan_profile()))
    assert report.result.outcome is PageOutcome.needs_review
    assert report.detail["cross_read"] == "disagree"


# --- Lettura visiva (RDR scansionati, SP, DR) ----------------------------------------------------


class VisualModel:
    def call_json(self, request, schema):
        return ModelResult(value=schema(lines=[PAGE], tables=[], header_footer=[],
                                        deleted_text=[]), usage=usage())


@pytest.mark.parametrize(("second", "expected"), [
    (SecondModel(lines=[PAGE]), PageOutcome.cross_checked),
    (SecondModel(lines=["Something else 99-X"]), PageOutcome.needs_review),
])
def test_visual_reader_uses_the_second_reading_without_a_proof(second, expected):
    reader = VisualReader(VisualModel(), VisualReadSettings(model=ModelSettings(model_id=SONNET),
                                                            dpi=200),
                          render=lambda n: b"png", cross=cross_reader(second))
    result = reader.read_page(VisualPageInput(page_number=1, profile=scan_profile(),
                                              reason=None, native_text=None, proof=None))
    assert result.outcome is expected


def test_sp_independent_proof_ignores_cross_checked_pages():
    text = PageText(page_number=1, source=PageSource.visual, reader=STEP,
                    lines=[TextLine(text=PAGE, bbox=None)])
    pages = [PageResult(page_number=1, outcome=PageOutcome.cross_checked, text=text),
             PageResult(page_number=2, outcome=PageOutcome.visual,
                        text=text.model_copy(update={"page_number": 2}))]
    assert visual_pages(pages) == [2]


# --- Run 05 (16/11/2026): le regole diverse delle due letture non sono disaccordi -----------------


def test_headers_read_only_by_the_second_model_do_not_disagree():
    """La prima lettura RN/RI omette per regola intestazioni ripetute («SHEET 2/11», codice)."""
    second = Reading(body=PAGE, full=PAGE + "\nRN-EJ-000-0002-01 SHEET 2/11")
    assert compare(Reading(PAGE, PAGE), second).agree


def test_figure_labels_of_the_first_reading_are_not_required_in_the_second():
    first = Reading(body=PAGE, full=PAGE + "\n> Labels: A1, B2, 7004")
    assert compare(first, Reading(PAGE, PAGE)).agree
    # ma un dato del corpo della seconda lettura assente dalla prima resta un disaccordo
    extra = PAGE + " Torque 12.5 Nm"
    assert not compare(first, Reading(extra, extra)).agree


def test_repair_reader_ignores_headers_seen_only_by_the_second_model():
    second = SecondModel(lines=[PAGE], headers=["RN-EJ-000-0002-01", "SHEET 2/11"])
    report = repair_reader(second).read_page_report(
        RepairPageInput(page_number=1, profile=scan_profile()))
    assert report.result.outcome is PageOutcome.cross_checked


def test_the_diagnostic_carries_samples_but_detail_does_not():
    verdict = compare(PAGE, PAGE.replace("0.50", "0.30"))
    assert "0.50" in verdict.diagnostic()["sample_missing_in_second"]
    assert "sample_missing_in_second" not in verdict.detail()


# --- Prova RN/RI (run 2026-11-16_14-21-22) ------------------------------------------------------


def test_a_drawing_only_page_is_compared_on_its_labels():
    labels = "> [FIGURE] FIG. 2 ACTUATOR ASSEMBLY\n> Labels: A1, A2, B-12, 0.25 MAX"
    first = Reading(body="", full=labels)
    assert compare(first, Reading("FIG. 2 ACTUATOR ASSEMBLY A1 A2 B-12 0.25 MAX",
                                  "FIG. 2 ACTUATOR ASSEMBLY A1 A2 B-12 0.25 MAX")).agree
    assert not compare(first, Reading("FIG. 2 ACTUATOR ASSEMBLY A1 A2 B-13 0.25 MAX",
                                      "FIG. 2 ACTUATOR ASSEMBLY A1 A2 B-13 0.25 MAX")).agree


def test_lowercase_l_and_capital_i_are_the_same_shape_but_other_letters_are_not():
    alloy = PAGE + " Material Ti-6Al-4V."
    assert compare(alloy, alloy.replace("Ti-6Al-4V", "Ti-6AI-4V")).agree
    assert not compare(PAGE + " Zone M15.", PAGE + " Zone N15.").agree


# --- Run finale (2026-11-16_14-36-49) ------------------------------------------------------------


@pytest.mark.parametrize("frame", ["5/22", "SHEET 5/22", "RN-EJ-000-0003-02",
                                   "EF000G0002-07", "EJ200", "Foglio 5 di 22"])
def test_page_frame_read_as_body_by_the_second_model_does_not_disagree(frame):
    second = reading_of_output(CrossPageOutput(lines=[frame, PAGE], header_footer=[]), 5)
    assert second.body == PAGE
    assert compare(Reading(PAGE, PAGE), second).agree


def test_a_counter_of_another_page_or_a_ratio_stays_in_the_body():
    assert not frame_line("Mix 1/4 of the solution", 5)
    assert frame_line("4/22", 4) and not frame_line("4/22", 5)


def test_the_diameter_symbol_has_one_shape():
    first = PAGE + " Bore Φ426,375 max."
    assert compare(first, first.replace("Φ", "Ø")).agree
    assert compare(first, first.replace("Φ", "⌀")).agree
    assert compare(PAGE + " Nº2 seal", PAGE + " N°2 seal").agree
    assert not compare(PAGE + " Lot 95639", PAGE + " Lot 955639").agree


def test_a_second_reading_with_only_headers_is_compared_on_them():
    second = reading_of_output(CrossPageOutput(lines=[], header_footer=[PAGE]), 3)
    assert compare(Reading(PAGE, PAGE), second).agree


def test_the_second_model_output_is_parsed_leniently():
    out = CrossPageOutput.model_validate({"lines": ["a", None, "b"], "page_number": 2})
    assert out.lines == ["a", "b"] and out.header_footer == []
    assert CrossPageOutput.model_validate({"lines": "a\nb"}).lines == ["a", "b"]
