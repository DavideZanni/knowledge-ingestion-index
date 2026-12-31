"""Il comando `figures`: disegni e foto in un file accanto, mai nell'indice."""

import io
import json

import pytest
from fakes import giro
from fixtures.sintetici.pdf.builder import Img, Page, Run, make_pdf

from ingestion import batch, cli, figures
from ingestion.documents import ModelBackend
from ingestion.llm import ModelImage, ModelPermanentError, ModelResult, ModelSettings, ModelUsage

ENV = {"INGESTION_MODEL_ID": giro.MODEL, "INGESTION_CROSS_MODEL_ID": "eu.anthropic.altro",
       "INGESTION_MODEL_REGION": "eu-south-1",
       "INGESTION_SOURCE_PREFIXES": ",".join(batch.EJ200_FOLDERS)}
FOLDER = "file_ingestion/ej200/rn/RN_DISEGNO"


def dimension(quantity: str, value: str, **more) -> dict:
    return {"quantity": quantity, "value": value, **more}


class Eyes(giro.Model):
    """Risponde alle domande sui disegni con `seen`, alle altre come il modello di sempre."""

    def __init__(self, *seen: dict) -> None:
        super().__init__()
        self.seen, self.looks, self.images = list(seen), 0, 0

    def call_json(self, request, schema) -> ModelResult:
        if schema is not figures.FigurePage:
            return super().call_json(request, schema)
        if self.refuse:
            raise ModelPermanentError("refusal", 1)
        self.looks += 1
        self.images = sum(isinstance(b, ModelImage) for b in request.messages[0].blocks)
        return ModelResult(value=schema(figures=self.seen),
                           usage=ModelUsage(input_tokens=1, output_tokens=1, calls=1))


DRAWING = {"number": "2", "kind": "drawing", "dimensions": [
    dimension("raggio", "R 0,5 mm", label="A"), dimension("lunghezza", "12 mm"),
    dimension("diametro", "7.25 mm", tolerance="±0.1"), dimension("altro", "[?].5 mm")]}


@pytest.fixture
def world():
    def page(*lines: str) -> Page:
        text = [*lines, *(f"Ordinary text of this page, line {n}" for n in "abcdef")]
        return Page(runs=[Run(50, 600 - 20 * i, 10, line) for i, line in enumerate(text)])

    source = giro.Source({f"{giro.RN_FOLDER}RN_DISEGNO.pdf": make_pdf([
        page("RN-1500 page one", "Blend R0.5 on the edge page one", "> [FIGURE] Figure 2 page one"),
        page("Only text page two", "Other text page two")])})
    store = giro.Store()
    first = Eyes(DRAWING)
    second = Eyes({"kind": "drawing", "dimensions": [dimension("Lunghezza", "12mm"),
                                                     dimension("diametro", "7.35 mm")]})
    backend = ModelBackend(first, ModelSettings(model_id=giro.MODEL), dpi=20)

    def command(name: str, *options: str) -> tuple[int, dict]:
        made = backend if name == "run" else ModelBackend(
            first, backend.settings, cross_client=second,
            cross_settings=ModelSettings(model_id="eu.anthropic.altro"))
        out = io.StringIO()
        code = cli.main([name, "--program", "ej200", *options], environ=ENV, stdout=out,
                        run_factory=lambda _env: giro.factory(source, store, lambda: made))
        return code, json.loads(out.getvalue())

    return store, first, second, command


def test_the_dimensions_go_in_a_file_of_their_own(world):
    store, first, second, command = world
    command("run")
    before = dict(store.objects)
    assert command("figures") == (0, {
        "waiting": 1, "documents": 0, "pages": 0, "failed": 0, "confirmed": 0, "to_check": 0,
        "photos": 0, "cost_usd": 0.0, "stopped": None})  # senza --yes non legge niente
    assert store.objects == before and first.looks == 0
    code, shown = command("figures", "--yes")
    assert code == 0 and shown["pages"] == 1 and first.looks == 2 and second.looks == 1
    # La pagina intera e i due riquadri in alto: gli altri quattro sono bianchi. L'ultima volta il
    # primo li guarda ingranditi; non dice dove vede i dubbi, quindi l'altro non si richiama.
    assert second.images == 3 and first.images == 6
    assert (shown["confirmed"], shown["to_check"]) == (2, 3)
    text = store.objects[f"{FOLDER}/RN_DISEGNO.disegni.md"].decode()
    assert "> | A | raggio | R 0,5 mm |  | confermato |" in text  # è nel testo del PDF
    assert "> |  | lunghezza | 12 mm |  | confermato |" in text  # due letture uguali
    assert "> |  | diametro | 7.25 mm | ±0.1 | da verificare |" in text
    assert "> |  | altro | [?].5 mm |  | da verificare |" in text
    # Quello che ha visto solo il secondo modello non si perde: qui le due letture sono diverse.
    assert "> |  | diametro | 7.35 mm |  | da verificare |" in text
    # Tutto il resto è come prima: indice, Markdown e note.
    assert {k: v for k, v in store.objects.items() if k in before} == before
    assert len(store.objects) == len(before) + 1
    assert command("figures", "--yes")[1]["waiting"] == 0 and first.looks == 2


def test_a_normal_run_never_looks_at_the_drawings(world):
    store, first, _second, command = world
    command("run")
    assert first.looks == 0 and not any(".disegni" in key for key in store.objects)


def test_a_model_that_refuses_leaves_no_file_and_the_next_time_works(world):
    store, first, second, command = world
    command("run")
    first.refuse = second.refuse = True
    code, shown = command("figures", "--yes")
    assert code == 1 and shown["stopped"] == "refusal"
    assert f"{FOLDER}/RN_DISEGNO.disegni.md" not in store.objects
    first.refuse = second.refuse = False
    assert command("figures", "--yes")[0] == 0


def test_the_name_and_the_limit_choose_the_documents(world):
    _store, first, _second, command = world
    assert command("figures", "--name", "altro", "--yes")[1]["waiting"] == 0
    assert command("figures", "--only", "RDR", "--yes")[1]["waiting"] == 0
    assert command("figures", "--limit", "0", "--yes")[1]["documents"] == 0
    assert first.looks == 0


def test_an_rdr_is_looked_at_where_there_is_a_picture():
    data = make_pdf([Page(runs=[Run(50, 700, 10, "Solo testo")]),
                     Page(runs=[Run(50, 700, 10, "Foto")], images=[Img(50, 100, 400, 400)])])
    eyes = Eyes({"kind": "photo", "description": "Pala con una tacca | sul bordo"})
    backend = ModelBackend(eyes, ModelSettings(model_id=giro.MODEL))
    pages = figures.read_document(data, None, backend)
    assert [page.page for page in pages] == [2]
    assert "> [FOTO] Pala con una tacca / sul bordo" in figures.render("X", "<!-- -->", pages)


def test_the_same_model_twice_is_not_a_confirmation():
    eyes = Eyes({"kind": "drawing", "dimensions": [dimension("lunghezza", "12 mm")]})
    settings = ModelSettings(model_id=giro.MODEL)
    backend = ModelBackend(eyes, settings, cross_client=eyes, cross_settings=settings)
    assert figures.read_page(1, [], "", backend).states() == [figures.TO_CHECK]
    assert eyes.looks == 1


@pytest.mark.parametrize(("one", "other", "same"), [
    ("4x Ø5,5", "Ø5,5", True), ("2 HOLES Ø 5.5", "Ø5.5", True), ("4x Ø5,5", "Ø5,6", False),
    ("4 mm", "5 mm", False), ("12 x 45", "45", False)])
def test_how_many_times_a_dimension_stands_is_not_the_dimension(one, other, same):
    keys = [figures.Dimension(quantity="diametro", value=value).key() for value in (one, other)]
    assert (keys[0] == keys[1]) is same
