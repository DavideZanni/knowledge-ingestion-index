"""`numbers --check`: due modelli guardano sul foglio chi ha ragione nei numeri diversi (MI-15)."""

import io
import json
import re
from collections.abc import Sequence
from typing import Any

import pytest
from fakes import giro
from test_numeri_diversi import NEW, OLD, _record
from test_prova_piccola import ENV

from ingestion import cli
from ingestion.documents import ModelBackend
from ingestion.extractors.repair_doubts import CloserLook, GapAnswer, GapAnswers
from ingestion.extractors.repair_numbers import verdict
from ingestion.llm import (
    ModelImage,
    ModelPermanentError,
    ModelRequest,
    ModelResult,
    ModelText,
    ModelUsage,
)
from ingestion.trial_numbers import (
    CHECKED,
    REPORT,
    Difference,
    NumbersCount,
    compare,
    count_numbers,
)

VIEW = ModelImage(format="png", data=b"x")


class Eyes:
    """Un modello finto che guarda: per ogni riga sa che cosa c'è scritto sul foglio."""

    def __init__(self, sheet: dict[str, str | None], hand: bool = False) -> None:
        self.sheet, self.hand, self.asked = sheet, hand, list[str]()

    def call_json(self, request: ModelRequest, schema: Any) -> Any:
        text = "\n".join(b.text for m in request.messages for b in m.blocks
                         if isinstance(b, ModelText))
        self.asked.append(text)
        answers = [GapAnswer(gap=int(n), value=self.sheet.get(line.split(" [?")[0].strip("- ")),
                             handwritten=self.hand, image=1)
                   for line in text.splitlines() if line.startswith("- ")
                   for n in re.findall(r"\[\?(\d+)\]", line)]
        return ModelResult(value=GapAnswers(answers=answers),
                           usage=ModelUsage(calls=1, input_tokens=1, output_tokens=1))


def _look(first: Eyes, other: Eyes) -> CloserLook:
    return CloserLook(("haiku", first), ("sonnet", other), views=lambda _n: [VIEW])


def _answers(first: Eyes, other: Eyes, *asked: tuple[str, Sequence[str], bool]
             ) -> list[tuple[str | None, str | None]]:
    return [(a and a.value, b and b.value) for a, b in _look(first, other).read_hidden(1, asked)]


@pytest.fixture(autouse=True)
def _same_view(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("ingestion.extractors.repair_doubts.enlarged", lambda view: [view])


def test_i_valori_sono_nascosti_e_chi_guarda_non_li_sa() -> None:
    eyes = Eyes({"Wear limit": "0.85"})
    assert _answers(eyes, eyes, ("0.35", ["Wear limit 0,35 mm"], True)) == [("0.85", "0.85")]
    assert eyes.asked and all("0,35" not in text and "0.35" not in text for text in eyes.asked)
    # Le due letture della stessa riga: nessuna delle due domande dice la risposta dell'altra.
    eyes.asked.clear()
    _answers(eyes, eyes, ("0.35", ["Wear limit 0.35 mm"], True),
             ("0.85", ["Wear limit 0.85"], False))
    assert "0.35" not in eyes.asked[0] and "0.85" not in eyes.asked[0]


def test_due_valori_della_stessa_riga_stanno_nella_stessa_domanda() -> None:
    eyes = Eyes({})
    lines = [f"Row {chr(65 + n)} 1.{n:02} and 7.{n:02}" for n in range(15)]
    asked = [(value, lines, True) for n in range(15) for value in (f"1.{n:02}", f"7.{n:02}")]
    _answers(eyes, eyes, *asked)
    assert len(eyes.asked) == 4        # due domande, a due modelli
    for text in eyes.asked:            # nelle righe chieste non resta nessun valore
        rows = [line for line in text.splitlines() if line.startswith("- ")]
        assert rows and all(line.count("[?") == 2 for line in rows)
        assert not re.search(r"[17]\.\d\d", "\n".join(rows))


def test_un_valore_che_non_si_ritrova_nella_riga_non_si_decide() -> None:
    eyes = Eyes({"Limit": "5"})
    # Se nella riga c'è due volte, l'altra è coperta.
    _answers(eyes, eyes, ("0.35", ["Limit 0.35 or 0.35 mm"], True))
    assert "0.35" not in eyes.asked.pop() + eyes.asked.pop()
    assert _answers(eyes, eyes, ("9.9", ["Limit 5"], True)) == [(None, None)]
    assert eyes.asked == []


def _pair(one: str | None, two: str | None, hand: bool = False) -> tuple[GapAnswer, GapAnswer]:
    return (GapAnswer(gap=1, value=one, handwritten=hand),
            GapAnswer(gap=1, value=two, handwritten=hand))


@pytest.mark.parametrize(("before", "now", "answers", "expected"), [
    ("0.35", "0.85", {"now": _pair("0.85", "0,85"), "before": _pair("0.85", "0.85")}, "now"),
    ("0.35", "0.85", {"now": _pair("0.35", "0.35"), "before": _pair("0.35", "0.35")}, "before"),
    ("0.3", "4.1.3", {"now": _pair("4.1.3", "4.1.3"), "before": _pair("0.3", "0.3")}, "both"),
    ("0.35", "0.85", {"now": _pair("0.55", "0.55"), "before": _pair("0.55", "0.55")}, "neither"),
    ("0.35", "0.85", {"now": _pair("0.85", "0.35"), "before": _pair("0.35", "0.35")}, "unsure"),
    (None, "44", {"now": _pair("44", "44")}, "now"),
    (None, "0.44", {"now": _pair(None, None)}, "neither"),
    (None, "44", {"now": _pair(None, None)}, "unsure"),   # «non lo trovo» non è «è sbagliato»
    (None, "44", {"now": _pair("44", None)}, "unsure"),
    (None, "44", {"now": (None, None)}, "unsure"),
    ("12", None, {"before": _pair("12", "12")}, "before"),
    ("12", None, {"before": _pair(None, None)}, "now"),
    ("12", None, {"before": _pair("12", "12", hand=True)}, "now")])   # a mano: non si trascrive
def test_chi_ha_ragione(before: str | None, now: str | None, answers: Any, expected: str) -> None:
    assert verdict(Difference(1, before, now, "x"), answers) == expected


def test_i_numeri_della_testata_non_si_guardano() -> None:
    old = _record(OLD, "Limit 0.35", "Bolt 12")
    new = _record(NEW, "RN-1-77 SHEET/Foglio 2/11\nLimit 0.35",
                  "RN-1-77 SHEET/Foglio 3/11\nBolt 12")
    count = NumbersCount()
    assert compare(old, new, count) == []
    assert (count.heading, count.added, count.equal) == (8, 0, 2)
    # Una riga che c'è in una pagina sola si guarda, anche se è un numero in più.
    alone = _record(NEW, "RN-1-77\nLimit 0.35", "RN-1-79\nBolt 12")
    assert {d.now for d in compare(old, alone, NumbersCount())} >= {"77", "79"}
    # Un numero cambiato si guarda sempre.
    changed = _record(NEW, "Limit 0.85", "Limit 0.85")
    assert [d.now for d in compare(_record(OLD, "Limit 0.35", "Limit 0.35"), changed,
                                   NumbersCount())] == ["0.85", "0.85"]


def _command(store: giro.Store, source: Any, first: Any, other: Any, *options: str
             ) -> tuple[int, dict[str, Any]]:
    out = io.StringIO()
    settings = giro.model_backend(giro.Model())().settings
    backend = ModelBackend(client=first, settings=settings, third_client=other,
                           third_settings=settings.model_copy(update={"model_id": "eu.x.other"}))
    code = cli.main(["numbers", "--program", "ej200", "--check", *options], environ=ENV,
                    stdout=out, run_factory=lambda _env: giro.factory(source, store,
                                                                     lambda: backend))
    return code, json.loads(out.getvalue())


def _world() -> tuple[giro.Store, Any]:
    source, store = giro.Source(giro.repairs(1)), giro.Store()
    key = next(iter(source.files))
    old = _record(OLD, "Wear limit 0.35 mm\nBolt 12")
    new = {**_record(NEW, "Wear limit 0.85 mm\nTorque 44 Nm"),
           "document": {"source": {"key": key}}}
    store.put("prove/r1/report.md", b"x")
    name = "file_ingestion/ej200/rn/RN_1/RN_1.json"
    store.put(name, json.dumps(old).encode())
    store.put(f"prove/r1/{name}", json.dumps(new).encode())
    return store, source


def test_il_comando_decide_da_solo_e_lascia_solo_quelli_da_guardare() -> None:
    store, source = _world()
    before = dict(store.objects)
    sheet: dict[str, str | None] = {"Wear limit": "0.85", "Torque": "44", "Bolt": "12"}
    code, said = _command(store, source, Eyes(sheet), Eyes(sheet))
    assert (code, said["pages"], said["numbers"], said["kinds"]) == (0, 1, 3, {})   # senza --yes
    assert store.objects == before
    code, said = _command(store, source, Eyes(sheet), Eyes(sheet), "--yes")
    assert code == 0 and said["kinds"]["RN"] == {
        "now": 2, "before": 1, "both": 0, "neither": 0, "unsure": 0}
    assert set(store.objects) - set(before) == {f"prove/r1/{REPORT}", f"prove/r1/{CHECKED}"}
    left = store.objects[f"prove/r1/{REPORT}"].decode()
    assert "| 12 | - |" in left and "0.85" not in left and "| 44 |" not in left
    assert "| 0.35 | 0.85 |" in store.objects[f"prove/r1/{CHECKED}"].decode()
    count_numbers(store, "prove/r1/")      # rifare il conto non cancella il controllo
    assert store.objects[f"prove/r1/{REPORT}"].decode() == left
    assert not {"0.85", "44", "RN_1"} & set(re.findall(r"[\w.]+", json.dumps(said["kinds"])))


def test_se_un_modello_non_risponde_i_numeri_restano_da_guardare() -> None:
    class Broken:
        def call_json(self, request: Any, schema: Any) -> Any:
            raise ModelPermanentError("spend_cap", 1)

    store, source = _world()
    code, said = _command(store, source, Broken(), Broken(), "--yes")
    assert code != 0 and said["failed"] == 1 and said["kinds"]["RN"]["unsure"] == 3
    assert store.objects[f"prove/r1/{REPORT}"].decode().count("| RN_1 |") == 3
