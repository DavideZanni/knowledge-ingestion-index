"""Il testo del documento aiuta a descrivere le figure, ma i suoi numeri non diventano quote."""

import pytest
from fixtures.sintetici.pdf.builder import Page
from test_disegni_nel_giro import Eyes, artifacts, backend, dimension, drawing, drawn, text

from ingestion import figures
from ingestion.llm import ModelText
from ingestion.models import DocType


class Reads(Eyes):
    """Come `Eyes`, e tiene il testo che accompagna le immagini."""

    def __init__(self, *seen: dict) -> None:
        super().__init__(*seen)
        self.texts: list[str] = []

    def call_json(self, request, schema):
        if schema is figures.FigurePage:
            self.texts += ["".join(b.text for b in request.messages[0].blocks
                                   if isinstance(b, ModelText))]
        return super().call_json(request, schema)


def test_only_who_describes_gets_the_text_and_without_its_numbers():
    first = Reads(drawing(dimension("raggio", "7.25")))
    second = Reads(drawing(dimension("raggio", "7.35")))
    artifacts(DocType.RN, [Page(runs=text(1)), drawn(2)], backend(first, second))
    assert "Blend the edge as in the figure" in first.texts[0] and "3.2" not in first.texts[0]
    assert "Figure 2 - Zone A" in first.texts[0]
    # Chi controlla vede solo il disegno, e non lo descrive di nuovo; l'altro anche da vicino.
    assert first.texts[1:] == [figures.CHECK] and second.texts == [figures.CHECK] * 2


def test_the_lines_of_other_pages_that_name_the_figure_go_with_it():
    said = figures.about_figures(2, {
        1: "Blend zone A as in Fig. 2 to 0,25 mm\nSee Figure 3 for the flange",
        2: "Figure 2 - Blend of the edge"})
    assert "Blend zone A as in Fig. 2 to [n] mm" in said and "flange" not in said
    assert figures.about_figures(5, {1: "Figure 2"}) == ""


@pytest.mark.parametrize("written,hidden", [
    ("wear 0,05 mm max", "wear [n] mm max"), ("Ø 12.5 and R3", "Ø [n] and R3"),
    ("Step 4 of Figure 12, zone 3", "Step 4 of Figure 12, zone 3"),
    ("hole 5.5 of A12", "hole [n] of A12")])
def test_the_numbers_are_hidden_and_the_names_stay(written, hidden):
    assert figures.hidden_numbers(written) == hidden


@pytest.mark.parametrize("description,kept", [
    ("Vista della flangia con la zona A.", "Vista della flangia con la zona A."),
    ("Bordo da raccordare. Il raggio è 0,5 mm.", "Bordo da raccordare."),
    ("Foro di diametro [n] mm.", None), (None, None)])
def test_a_size_never_stays_in_the_description(description, kept):
    first = Reads({"kind": "drawing", "description": description, "dimensions": []})
    pages = artifacts(DocType.RN, [Page(runs=text(1)), drawn(2)],
                      backend(first)).record.extraction.pages
    assert pages[1].figures[0].description == kept


def outcome(mine: dict, theirs: dict) -> list[tuple[str, bool]]:
    pages = artifacts(DocType.RN, [Page(runs=text(1)), drawn(2)], backend(
        Reads(drawing(mine)), Reads(drawing(theirs)))).record.extraction.pages
    return [(d.quantity, d.confirmed) for f in pages[1].figures for d in f.dimensions]


def test_a_whole_number_with_the_same_unit_or_letter_is_one_dimension():
    assert outcome(dimension("lunghezza", "14 mm"), dimension("diametro", "14mm")) == [
        ("diametro", True)]
    assert outcome(dimension("altro", "14", label="B"), dimension("diametro", "14", label="B")
                   ) == [("diametro", True)]
    # Senza unità né sigla può essere un'altra cosa (un numero di vista, una nota): resta in dubbio.
    assert [ok for _name, ok in outcome(dimension("altro", "14"), dimension("diametro", "14"))
            ] == [False, False]


def test_a_note_without_numbers_is_confirmed_by_its_words():
    assert outcome(dimension("nota", "TYP"), dimension("altro", "typ."))[0] == ("nota", True)
    assert outcome(dimension("nota", "TYP"), dimension("altro", "MAX"))[0] == ("nota", False)
