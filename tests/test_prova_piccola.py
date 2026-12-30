"""Il comando `trial`: pochi documenti riletti in una cartella a parte."""

import io
import json
from dataclasses import replace

import pytest
from fakes import giro

from ingestion import batch, cli
from ingestion.trial_run import choose, try_documents

ENV = {"INGESTION_MODEL_ID": giro.MODEL, "INGESTION_CROSS_MODEL_ID": "eu.anthropic.altro",
       "INGESTION_MODEL_REGION": "eu-south-1",
       "INGESTION_SOURCE_PREFIXES": ",".join(batch.EJ200_FOLDERS)}


@pytest.fixture
def world():
    source, store, model = giro.Source(giro.repairs(4)), giro.Store(), giro.Model()
    seen: list[batch.RunConfig] = []

    def factory(_env):
        made = giro.factory(source, store, giro.model_backend(model))
        return lambda config, *rest: seen.append(config) or made(config, *rest)

    def command(name: str, *options: str, **env: str) -> tuple[int, dict]:
        out = io.StringIO()
        code = cli.main([name, "--program", "ej200", *options], environ={**ENV, **env},
                        stdout=out, run_factory=factory)
        return code, json.loads(out.getvalue())

    return store, model, seen, command


def test_a_trial_reads_again_and_touches_nothing(world):
    store, model, _seen, command = world
    command("run")
    before, calls = dict(store.objects), model.calls
    code, said = command("trial", "--limit", "2", "--yes")
    assert (code, said["found"], said["chosen"]) == (0, 4, {"RN": 2})
    assert sum(said["now"].values()) == sum(said["before"].values()) == 2
    assert model.calls == calls + 2  # riletti davvero, anche se erano già pronti
    assert {key: store.objects[key] for key in before} == before
    new = set(store.objects) - set(before)
    assert all(key.startswith(said["folder"]) for key in new)
    assert sum(key.endswith(".json") and "source" not in key and "/rn/" in key for key in new) == 2
    page = store.objects[said["folder"] + "report.md"].decode()
    assert "## Prima e adesso" in page and page.count("| RN | ") == 2
    assert "documenti.md" not in page and "## Da guardare (0)" in page


def test_the_numbers_of_before_are_looked_for_in_the_new_result(world):
    store, _model, _seen, command = world
    command("run")
    _code, same = command("trial", "--limit", "2", "--yes")
    rn = same["kinds"]["RN"]
    assert rn["documents"] == 2 and rn["pages"] >= 2
    assert rn["numbers"] == rn["kept"] > 0 and rn["added"] == 0
    for key in [k for k in store.objects if k.endswith(".md") and "/rn/" in k
                and not k.startswith("prove/")]:
        store.objects[key] += b"\nWear limit 77.123 mm\n"  # ora manca un numero di prima
    _code, less = command("trial", "--limit", "2", "--yes")
    assert less["kinds"]["RN"]["numbers"] - less["kinds"]["RN"]["kept"] == 2
    page = store.objects[less["folder"] + "report.md"].decode()
    assert f"{(rn['numbers'] // 2)} su {(rn['numbers'] // 2) + 1}" in page


def test_the_cost_is_told_for_every_kind_and_document(world, monkeypatch):
    store, _model, _seen, command = world
    real = batch.Run.execute

    def execute(job, plans):
        real(job, plans)
        job.outcomes = {key: replace(outcome, cost_usd=0.0125)
                        for key, outcome in job.outcomes.items()}

    monkeypatch.setattr(batch.Run, "execute", execute)
    _code, said = command("trial", "--limit", "2", "--yes")
    rn = said["kinds"]["RN"]
    assert (rn["found"], rn["documents"], rn["cost_usd"]) == (4, 2, 0.025)
    assert store.objects[said["folder"] + "report.md"].decode().count("| 0.0125 |") == 2


def test_the_refused_calls_are_counted_from_the_ledger():
    made = giro.factory(giro.Source(giro.repairs(1)), giro.Store(),
                        giro.model_backend(giro.Model()))

    def factory(config, run_id, ledger):
        with open(ledger, "w", encoding="utf-8") as file:  # come lo scrivono i processi
            for name, usd in (("a", 0.0), ("b", 0.01)):
                file.write(json.dumps({"type": "reserve", "id": name, "usd": 0.2}) + "\n")
                file.write(json.dumps({"type": "settle", "id": name, "usd": usd}) + "\n")
        return made(config, run_id, ledger)

    report = try_documents(giro.ej200_config(), factory, name=None, limit=1, confirmed=True)
    assert (report.calls, report.refused) == (2, 1)


def test_without_yes_nothing_is_read_or_written(world):
    store, model, _seen, command = world
    code, said = command("trial", "--limit", "3")
    assert (code, said["chosen"], said["folder"]) == (0, {"RN": 3}, None)
    assert model.calls == 0 and not store.objects


def test_the_name_and_the_type_choose_the_documents(world):
    _store, _model, _seen, command = world
    assert command("trial", "--name", "rn_002")[1]["chosen"] == {"RN": 1}
    assert command("trial", "--only", "RDR")[1]["found"] == 0


def test_the_cap_is_small_and_never_above_the_one_of_the_run(world):
    _store, _model, seen, command = world
    command("trial")
    command("trial", "--cap", "50", INGESTION_MODEL_SPEND_CAP_USD="20")
    assert [config.spend_cap_usd for config in seen] == [5.0, 20.0]


def test_a_reached_cap_stops_the_trial_and_says_so(world):
    store, model, _seen, command = world
    model.cap_after = 1
    code, said = command("trial", "--limit", "4", "--yes")
    assert code != 0 and said["stopped"] == batch.STOP_SPEND_CAP
    assert all(key.startswith("prove/") for key in store.objects)


def test_a_bad_result_in_use_does_not_stop_the_comparison(world):
    store, _model, _seen, command = world
    command("run")
    for key in [k for k in store.objects if k.endswith(".json") and "/rn/" in k]:
        store.objects[key] = b"rotto"
    code, said = command("trial", "--limit", "1", "--yes")
    assert (code, said["before"]) == (0, {"missing": 1})


def test_every_type_has_its_turn_and_the_choice_never_changes():
    rdr = next(folder for folder in batch.EJ200_FOLDERS if "RDR" in folder)
    source = giro.Source({**giro.repairs(5), **{f"{rdr}RDR {i}.pdf": b"x" for i in range(5)}})
    services = giro.factory(source, giro.Store())(giro.ej200_config(), "r", "")
    job = batch.Run(giro.ej200_config(), services, "r")
    plans = job.plan(job.list_sources()[0])
    kinds = [plan.document.doc_type.value for plan in choose(plans, 4)]
    assert sorted(kinds) == ["RDR", "RDR", "RN", "RN"]
    assert choose(plans, 4) == choose(list(reversed(plans)), 4)
