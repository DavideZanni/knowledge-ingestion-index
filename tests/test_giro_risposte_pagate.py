"""Una pagina non riuscita non fa ripagare le altre. Bedrock, S3 e documenti finti."""

import json

import pytest
from fakes import giro

from ingestion import batch
from ingestion.answers import AnswerBook
from ingestion.documents import ModelBackend
from ingestion.llm import ModelClient, ModelSettings

PAGES = 6
KEY = giro.RN_FOLDER + "RN_000.pdf"


class Bedrock:
    """Trascrive la pagina; `broken` è la pagina a cui non risponde, `bad` quella con una risposta
    che il controllo boccia."""

    def __init__(self) -> None:
        self.calls: list[int] = []
        self.broken: int | None = None

    def converse(self, **kwargs):
        text = next(block["text"] for block in kwargs["messages"][0]["content"] if "text" in block)
        body = "\n".join(line for line in text.splitlines()[1:] if "page" in line)
        page = int(body.split("page ")[1].split()[0])
        self.calls.append(page)
        if page == self.broken:
            raise TimeoutError
        answer = {"page_role": "content", "document_code": "RN-1000", "issue": "01",
                  "document_type": "RN", "title": None, "issuer": None, "part_numbers": [],
                  "handwriting_present": False, "illegible_count": 0, "markdown": body}
        return {"output": {"message": {"content": [
                    {"toolUse": {"name": "emit_result", "input": answer}}]}},
                "stopReason": "tool_use", "usage": {"inputTokens": 100, "outputTokens": 10}}


@pytest.fixture
def world():
    store, bedrock = giro.Store(), Bedrock()
    source = giro.Source({KEY: giro.pdf("RN-1000 testo", PAGES)})

    def run(run_id: str, **changes) -> batch.RunReport:
        settings = ModelSettings(model_id=giro.MODEL, **changes)
        client = ModelClient(bedrock, settings, sleep=lambda _wait: None)
        return batch.run(giro.ej200_config(), giro.factory(
            source, store, lambda: ModelBackend(client, settings, dpi=20, pages_at_once=3)),
            run_id=run_id)
    return store, bedrock, run


def saved(store) -> dict:
    [key] = [k for k in store.objects if "/answers/" in k]
    return json.loads(store.objects[key])


def test_the_next_run_asks_only_the_page_that_failed(world):
    store, bedrock, run = world
    bedrock.broken = 4
    assert giro.by_name(run("1"))["RN_000.pdf"].status == "blocked"
    assert [entry["pages"] for entry in saved(store).values()].count([4]) == 0
    assert len(saved(store)) == PAGES - 1
    bedrock.broken, bedrock.calls = None, []
    outcome = giro.by_name(run("2"))["RN_000.pdf"]
    assert bedrock.calls == [4]
    assert outcome.status != "blocked" and outcome.json == "complete"
    assert saved(store) == {}  # riuscito: non resta niente


def test_the_result_is_the_same_as_a_run_without_failures(world):
    store, bedrock, run = world
    bedrock.broken = 2
    run("1")
    bedrock.broken = None
    run("2")
    clean = giro.Store()
    settings = ModelSettings(model_id=giro.MODEL)
    batch.run(giro.ej200_config(), giro.factory(
        giro.Source({KEY: giro.pdf("RN-1000 testo", PAGES)}), clean,
        lambda: ModelBackend(ModelClient(Bedrock(), settings), settings, dpi=20)), run_id="2")
    markdown = "file_ingestion/ej200/rn/RN_000/RN_000.md"
    assert store.objects[markdown] == clean.objects[markdown]


def test_a_document_that_works_leaves_no_answers(world):
    store, _bedrock, run = world
    run("1")
    assert not [key for key in store.objects if "/answers/" in key]


def test_another_question_does_not_use_the_old_answers(world):
    _store, bedrock, run = world
    bedrock.broken = 4
    run("1")
    bedrock.broken, bedrock.calls = None, []
    run("2", effort="high")
    assert sorted(bedrock.calls) == [1, 2, 3, 4, 5, 6]


def test_unreadable_answers_are_asked_again(world):
    store, bedrock, run = world
    bedrock.broken = 4
    run("1")
    [key] = [k for k in store.objects if "/answers/" in k]
    store.objects[key] = b"{rotto"
    bedrock.broken, bedrock.calls = None, []
    run("2")
    assert sorted(bedrock.calls) == [1, 2, 3, 4, 5, 6]


def test_answers_about_a_page_that_failed_are_not_kept():
    book = AnswerBook()
    for page in (1, 2):
        name, stored = book.ask(f"q{page}")
        assert stored is None
        book.keep(name, {"page": page}, [page])
    assert book.dump(()) is None  # nessuna chiamata fallita
    book.failed = True
    again = AnswerBook(book.dump({2}))
    assert again.ask("q1")[1] == {"page": 1} and again.ask("q2")[1] is None
    assert again.ask("q1")[1] is None  # la stessa domanda due volte: la seconda è vera
