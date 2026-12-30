"""Il diario: che cosa sta facendo l'ingestion, documento per documento."""

import io
import json
import re

import pytest
from fakes import giro

from ingestion import batch, cli
from ingestion import live_log as live_log_mod
from ingestion.live_log import LiveLog, where_it_broke
from ingestion.trial_run import try_documents

ENV = {"INGESTION_MODEL_ID": giro.MODEL, "INGESTION_CROSS_MODEL_ID": "eu.anthropic.altro",
       "INGESTION_MODEL_REGION": "eu-south-1",
       "INGESTION_SOURCE_PREFIXES": ",".join(batch.EJ200_FOLDERS)}


def trial(files, model=None, limit=9):
    lines: list[str] = []
    store = giro.Store()
    live = LiveLog(lines.append)
    report = try_documents(giro.ej200_config(), giro.factory(
        giro.Source(files), store, giro.model_backend(model or giro.Model())),
        name=None, limit=limit, confirmed=True, live=live)
    return report, lines, store


def test_every_document_has_its_line_and_no_name():
    report, lines, _store = trial(giro.repairs(3))
    assert "inizio | 3 documenti, 1 insieme" in lines[0]
    done = [line for line in lines if re.search(r"\| \d/3 \| (OK|AVVISO) \| RN n\. \d \| ", line)]
    assert len(done) == 3 and all("pagin" in line and "$" in line for line in done)
    assert "3/3" in "".join(line for line in lines if "| fine |" in line)
    assert not re.search(r"RN_00|\.pdf|raw/", "\n".join(lines))
    assert report.now.total() == 3


def test_an_error_says_its_type_and_the_line_of_our_code(monkeypatch):
    def broken(*_args, **_kwargs):
        raise KeyError("testo del documento")

    monkeypatch.setattr("ingestion.documents.extract_repair", broken)
    report, lines, store = trial(giro.repairs(2))
    errors = [line for line in lines if "/2 | ERRORE | " in line]
    assert len(errors) == 2 and all(re.search(r"KeyError in documents\.py:\d+", e) for e in errors)
    assert any(re.search(r"fine \| ERRORE \| 2 volte: KeyError in documents\.py:\d+", line)
               for line in lines)
    assert "testo del documento" not in "\n".join(lines)
    saved = json.loads(store.objects[report.folder + "numeri.json"])
    assert [d["error_type"] for d in saved["documents"]] == ["KeyError", "KeyError"]
    assert all(d["error_at"].startswith("documents.py:") for d in saved["documents"])


def test_the_numbers_for_the_charts_have_no_names():
    report, _lines, store = trial(giro.repairs(2))
    text = store.objects[report.folder + "numeri.json"].decode()
    saved = json.loads(text)
    assert [d["number"] for d in saved["documents"]] == [1, 2]
    assert saved["now"] == dict(report.now) and saved["model"] == giro.MODEL
    assert not re.search(r"RN_00|\.pdf|raw/", text)


def test_the_same_file_twice_is_not_a_missing_result():
    name, data = next(iter(giro.repairs(1).items()))
    report, lines, _store = trial({name: data, name.replace(".pdf", "_bis.pdf"): data})
    assert report.now["duplicate"] == 1 and report.now["missing"] == 0
    assert "già pronti 1" in lines[-2] + lines[-1]


def test_when_nothing_finishes_it_says_where_it_is(tmp_path):
    lines: list[str] = []
    ledger = tmp_path / "spesa.jsonl"
    rows = [{"type": "reserve", "id": "a", "usd": 0.2}, {"type": "settle", "id": "a", "usd": 0.0},
            {"type": "reserve", "id": "b", "usd": 0.2}, {"type": "settle", "id": "b", "usd": 0.5}]
    ledger.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    live = LiveLog(lines.append, ledger=str(ledger))
    live.start(60, 8)
    live.pulse(8)
    assert "finiti 0/60, 8 in lavorazione | 2 chiamate, 1 rifiutate e ripetute, 0.50 $" in lines[1]


def test_a_slow_document_makes_the_diary_speak(monkeypatch):
    lines: list[str] = []
    monkeypatch.setattr(live_log_mod, "PULSE_S", 0.01)
    job = batch.Run(giro.ej200_config(), giro.factory(giro.Source({}), giro.Store())(
        giro.ej200_config(), "r", ""), "r", LiveLog(lines.append))
    job._collect({batch.Future(): None})
    assert "in corso" in lines[0] and "1 in lavorazione" in lines[0]


def test_without_a_reader_the_diary_is_silent_and_waits_as_before():
    live = LiveLog()
    live.start(1, 1)
    assert live.pulse_s is None and live.total == 1


def test_only_the_lines_of_our_code_are_told():
    with pytest.raises(ValueError) as caught:
        json.loads("{")
    assert where_it_broke(caught.value) is None


@pytest.mark.parametrize(("error", "code"), [
    (PermissionError(13, "C:/cartella/nome"), " (13)"), (KeyError("nome"), "")])
def test_the_code_of_the_system_is_told_and_never_the_message(error, code, monkeypatch):
    def broken(*_args, **_kwargs):
        raise error

    monkeypatch.setattr("ingestion.documents.extract_repair", broken)
    report, lines, _store = trial(giro.repairs(1))
    assert report.documents[0]["error_at"].endswith(code) and "nome" not in "\n".join(lines)


@pytest.mark.parametrize("command", [("run",), ("trial", "--yes")])
def test_the_option_writes_the_diary_apart_from_the_summary(command, capsys):
    out = io.StringIO()
    made = giro.factory(giro.Source(giro.repairs(2)), giro.Store(),
                        giro.model_backend(giro.Model()))
    name, *options = command
    assert cli.main([name, "--program", "ej200", "--log", *options], environ=ENV, stdout=out,
                    run_factory=lambda _env: made) == 0
    json.loads(out.getvalue())
    said = capsys.readouterr().err
    assert "| inizio | 2 documenti" in said and "| fine | 2/2 in" in said
