"""Un giro legge da solo anche disegni, foto e tabelle incollate come immagine."""

import json

import pytest
from fakes import giro
from fixtures.sintetici.pdf.builder import Img, Page, Run, Seg, make_pdf

from ingestion import batch, documents, figures
from ingestion.document_markdown import render_document_markdown
from ingestion.figure_text import figure_lines
from ingestion.knowledge.ingestion import _figure_lines
from ingestion.llm import ModelImage, ModelPermanentError, ModelResult, ModelSettings, ModelUsage
from ingestion.models import DocType, PageFigure, Program
from ingestion.readers.page_views import page_views

NAME = f"{giro.RN_FOLDER}RN_DISEGNO.pdf"
FOLDER = "file_ingestion/ej200/rn/RN_DISEGNO/RN_DISEGNO"
OTHER = "eu.anthropic.altro"


def dimension(quantity: str, value: str, **more) -> dict:
    return {"quantity": quantity, "value": value, **more}


DRAWING = {"number": "2", "kind": "drawing", "dimensions": [
    dimension("raggio", "R 3,2 mm", label="A", image=1),  # le cifre sono scritte nel disegno
    dimension("lunghezza", "12 mm", image=1),  # la legge anche l'altro modello
    dimension("diametro", "7.25 mm", tolerance="±0.1", image=1)]}  # l'altro legge un numero diverso


class Eyes(giro.Model):
    """Risponde alle domande sui disegni con `seen`, alle altre come il modello di sempre."""

    def __init__(self, *seen: dict) -> None:
        super().__init__()
        self.seen, self.views, self.blind = list(seen), [], False

    def call_json(self, request, schema) -> ModelResult:
        if schema is not figures.FigurePage:
            return super().call_json(request, schema)
        if self.blind:
            raise ModelPermanentError("refusal", 1)
        self.views.append(sum(isinstance(b, ModelImage) for b in request.messages[0].blocks))
        return ModelResult(value=schema(figures=self.seen),
                           usage=ModelUsage(input_tokens=1, output_tokens=1, calls=1))


def text(number: int) -> list[Run]:
    return [Run(50, 640 - 14 * i, 10, line) for i, line in enumerate(
        [f"RN-1500 text of page {number}"] * (number == 1)
        + [f"Blend the edge as in the figure, page {number}",
           "and check that the surface is free from any mark" + " again" * number])]


def drawn(number: int) -> Page:
    return Page(runs=[*text(number), Run(200, 350, 8, "R 3.2"),
                      Run(170, 280, 10, "Figure 2 - Zone A")],
                segs=[Seg(150 + 15 * i, 300, 170 + 15 * i, 400) for i in range(10)])


def backend(first: Eyes, second: Eyes | None = None, **changes) -> documents.ModelBackend:
    options = {"pdf_first": True, "figures": True, "dpi": 20, **changes}
    if second is not None:
        options |= {"cross_client": second, "cross_settings": ModelSettings(model_id=OTHER)}
    return documents.ModelBackend(first, ModelSettings(model_id=giro.MODEL), **options)


def artifacts(kind: DocType, pages: list[Page], made: documents.ModelBackend):
    return documents.build_artifacts(documents.DocumentInput(
        key="x/A.pdf", name="A.pdf", doc_type=kind, program=Program.ej200, data=make_pdf(pages)),
        made)


@pytest.fixture
def world():
    source = giro.Source({NAME: make_pdf([Page(runs=text(1)), drawn(2), Page(runs=text(3))])})
    store = giro.Store()
    first = Eyes(DRAWING)
    second = Eyes({"kind": "drawing", "dimensions": [
        dimension("Distanza", "12mm"), dimension("diametro", "7.35 mm")]})

    def run(**changes) -> batch.DocumentOutcome:
        config = giro.ej200_config(pdf_first=True, figures=True, cross_model_id=OTHER)
        services = giro.factory(source, store, lambda: backend(first, second, **changes))
        run_id = f"r{len(store.puts)}"
        return giro.by_name(batch.run(config, services, run_id=run_id))["RN_DISEGNO.pdf"]

    return store, first, second, run


def test_the_drawing_ends_up_in_the_json_and_in_the_markdown(world):
    store, first, second, run = world
    assert run().status == "ok"
    assert first.calls == 1  # solo la copertina: il resto del testo viene dal PDF
    # Un ritaglio, non la pagina intera; resta un dubbio: il primo guarda i quattro pezzi
    # ingranditi, l'altro solo quello con il dubbio.
    assert first.views == [1, 4] and second.views == [1, 1]
    pages = json.loads(store.objects[f"{FOLDER}.json"])["extraction"]["pages"]
    assert [d["confirmed"] for d in pages[1]["figures"][0]["dimensions"]] == [
        True, True, False, False]
    assert "figures" not in pages[0] and "figures_unread" not in pages[1]
    shown = store.objects[f"{FOLDER}.md"].decode()
    assert "> Labels: R 3.2\n\n> [DISEGNO] 2\n> - raggio: R 3,2 mm (sigla A)\n" in shown
    assert "> - diametro: 7.25 mm ±0.1, da verificare sul PDF" in shown
    assert "> - diametro: 7.35 mm, da verificare sul PDF" in shown
    assert "Incompleto" not in shown and "da verificare sul PDF" in shown.split("## ")[0]


def test_the_index_holds_only_the_confirmed_numbers(world):
    store, _first, _second, run = world
    run()
    written = b"\n".join(data for key, data in store.objects.items()
                         if key.startswith("knowledge/")).decode()
    assert "> - lunghezza: 12 mm" in written and "> - raggio: R 3,2 mm (sigla A)" in written
    assert "> - diametro, da verificare sul PDF" in written
    assert "7.25" not in written and "7.35" not in written


def test_unread_drawings_are_said_and_only_they_are_asked_again(world):
    store, first, second, run = world
    first.blind = second.blind = True
    run()
    shown = store.objects[f"{FOLDER}.md"].decode()
    assert "Pagina 2: disegni e foto non letti" in shown and "Blend the edge" in shown
    first.blind = second.blind = False
    assert run().skipped is None
    assert "Incompleto" not in store.objects[f"{FOLDER}.md"].decode()
    assert run().skipped == "unchanged" and len(first.views) == 2


def test_drawings_that_never_come_are_not_asked_for_ever(world):
    _store, first, second, run = world
    first.blind = second.blind = True
    assert [run().skipped for _ in range(4)] == [None, None, None, "failed_before"]


class Changing(Eyes):
    """La seconda volta che guarda legge un'altra cosa."""

    def __init__(self, first: dict, then: dict) -> None:
        super().__init__(first)
        self.then = then

    def call_json(self, request, schema) -> ModelResult:
        answer = super().call_json(request, schema)
        if schema is figures.FigurePage:
            self.seen = [self.then]
        return answer


def drawing(*dimensions: dict) -> dict:
    return {"kind": "drawing", "dimensions": list(dimensions)}


def shown_on_the_page(first: Eyes, second: Eyes) -> list[tuple[str, bool]]:
    pages = artifacts(DocType.RN, [Page(runs=text(1)), drawn(2)],
                      backend(first, second)).record.extraction.pages
    return [(d.value, d.confirmed) for f in pages[1].figures for d in f.dimensions]


def test_a_second_look_that_agrees_with_the_other_model_settles_the_doubt():
    wrong, right = drawing(dimension("raggio", "7.25")), drawing(dimension("raggio", "7.35"))
    assert shown_on_the_page(Changing(wrong, right), Eyes(right)) == [("7.35", True)]


def test_the_same_model_twice_settles_nothing():
    wrong, right = drawing(dimension("raggio", "7.25")), drawing(dimension("raggio", "7.35"))
    assert shown_on_the_page(Eyes(wrong), Eyes(right)) == [("7.25", False), ("7.35", False)]


def test_between_two_doubts_none_is_thrown_away():
    wrong = drawing(dimension("raggio", "7.25"), dimension("raggio", "8.25"))
    right = drawing(dimension("raggio", "7.35"))
    assert shown_on_the_page(Changing(wrong, right), Eyes(right)) == [
        ("7.25", False), ("8.25", False), ("7.35", True)]


def test_when_the_first_model_cannot_read_the_drawing_the_other_does():
    first = Eyes()
    first.blind = True
    seen = shown_on_the_page(first, Eyes(drawing(dimension("raggio", "R 3.2"),
                                                 dimension("angolo", "7.35"))))
    assert seen == [("R 3.2", True), ("7.35", False)]


def test_an_rdr_photo_and_a_pasted_table():
    table = {"kind": "text", "text": "| Zone | Limit |\n|---|---|\n| A | 12.500 |"}
    photo = {"kind": "photo", "description": "Pala con una tacca"}
    eyes = Eyes(photo, table)
    made = documents.ModelBackend(eyes, ModelSettings(model_id=giro.MODEL), figures=True,
                                  cross_client=Eyes(table), rdr_text_only=True,
                                  cross_settings=ModelSettings(model_id=OTHER))
    with documents.PdfReader().open(make_pdf([Page(
            runs=text(2), images=[Img(50, 100, 400, 200)]), Page(runs=text(3))])) as session:
        native = [documents.PageResult(page_number=n, outcome="native",
                                       text=session.read_native(n)) for n in (1, 2)]
        pages = figures.add_figures(
            native, None, lambda what, *args: getattr(session, what)(*args), made)
    assert [len(page.figures) for page in pages] == [2, 0] and len(eyes.views) == 1
    lines = figure_lines(pages[0].figures)
    assert lines[0] == "> [FOTO] Pala con una tacca"
    assert lines[2:] == ["> [TESTO IN UN'IMMAGINE]", ">", "> | Zone | Limit |", "> |---|---|",
                         "> | A | 12.500 |"]


def test_a_pasted_table_already_transcribed_is_not_written_twice():
    table = {"kind": "text", "text": "Blend the edge as in the figure, page 1"}
    pages = [Page(runs=text(1), images=[Img(50, 100, 400, 200)])]
    record = artifacts(DocType.RN, pages, backend(Eyes(table))).record
    assert record.extraction.pages[0].figures == []


def test_a_text_read_once_is_shown_to_people_but_not_to_the_validation():
    figure = PageFigure(kind="text", text="Torque 12.5 Nm")
    assert figure_lines([figure]) == [
        "> [TESTO IN UN'IMMAGINE], da verificare sul PDF", ">", "> Torque 12.5 Nm"]
    assert _figure_lines({"figures": [figure.model_dump()]}) == [
        "> [TESTO IN UN'IMMAGINE], da verificare sul PDF"]


def test_a_figure_never_opens_a_task():
    figure = PageFigure(kind="text", text="TASK 72-00-01-200-801\n72-00-01", text_confirmed=True)
    assert all(line.startswith(">") for line in figure_lines([figure]))


def test_the_enlarged_views_are_only_those_with_something_on():
    from PIL import Image

    from ingestion.models import BBox

    def render(scale: float):
        sheet = Image.new("RGB", (round(600 * scale), round(800 * scale)), "white")
        sheet.paste((0, 0, 0), (round(100 * scale), round(100 * scale), round(150 * scale),
                                round(150 * scale)))
        return sheet

    assert len(page_views((600, 800), render)) == 2  # la pagina e il riquadro in alto a sinistra
    zone = BBox(x0=90, top=90, x1=160, bottom=160)
    assert len(page_views((600, 800), render, zone)) == 1
    big = BBox(x0=0, top=0, x1=600, bottom=300)
    assert len(page_views((600, 800), render, big)) == 2


@pytest.mark.parametrize(("size", "views"), [
    ((595, 842), 7), ((1191, 842), 7), ((1684, 1191), 13), ((3370, 2384), 16)])
def test_a_big_sheet_has_more_views_and_never_too_many(size, views):
    from PIL import Image

    def render(scale: float):
        return Image.new("RGB", (round(size[0] * scale), round(size[1] * scale)), "black")

    assert len(page_views(size, render)) == views <= 20


def test_every_run_reads_the_drawings_unless_told_not_to():
    env = {"INGESTION_SOURCE_PREFIXES": ",".join(batch.EJ200_FOLDERS),
           "INGESTION_MODEL_ID": giro.MODEL, "INGESTION_CROSS_MODEL_ID": giro.MODEL,
           "INGESTION_MODEL_REGION": "eu-south-1"}
    off = batch.RunConfig.from_env(Program.ej200, {**env, "INGESTION_FIGURES": "0"})
    on = batch.RunConfig.from_env(Program.ej200, env)
    assert not off.figures and on.figures
    before, after = batch.model_tags(off), batch.model_tags(on)
    assert {kind for kind in before if before[kind] != after[kind]} == figures.FIGURE_KINDS


def test_a_page_without_figures_is_written_as_always():
    made = artifacts(DocType.RN, [Page(runs=text(1))], backend(Eyes()))
    assert "figures" not in made.record.extraction.pages[0].model_dump()
    assert "[DISEGNO]" not in render_document_markdown(made.markdown)


def test_the_same_numbers_with_another_name_are_one_dimension():
    """I due modelli leggono le stesse cifre: è una quota sola, con il nome dell'altro modello."""
    first, second = drawing(dimension("altro", "7.25")), drawing(dimension("diametro", "7.25"))
    assert shown_on_the_page(Eyes(first), Eyes(second)) == [("7.25", True)]
    twice = drawing(dimension("diametro", "7.25"), dimension("raggio", "7.25"))
    assert ("7.25", False) in shown_on_the_page(Eyes(first), Eyes(twice))   # quale delle due?


@pytest.mark.parametrize(("image", "sent"), [(3, 1), (1, 7), (None, 7)])
def test_a_pasted_text_in_doubt_is_read_again_only_where_it_stands(image, sent):
    table = {"kind": "text", "text": "| X | 7.25 |", "image": image}
    second = Eyes(table)
    views = [figures.ModelImage(format="png", data=b"x")] * 7
    figures.read_page(1, views, "", backend(Eyes(table), second))
    assert second.views == [sent]
