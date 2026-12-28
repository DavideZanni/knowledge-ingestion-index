"""Più documenti e più pagine insieme, senza cambiare il risultato."""

import threading
import time

import pytest
from fakes import giro
from fixtures.sintetici.pdf.builder import Page, Run, make_pdf

from ingestion import batch
from ingestion.documents import DocumentInput, ModelBackend, build_artifacts
from ingestion.llm import ModelSettings, call_context
from ingestion.models import DocType, Program
from ingestion.pages import map_pages, one_at_a_time
from ingestion.pool import WorkerPool

ENV = {"INGESTION_MODEL_ID": giro.MODEL, "INGESTION_CROSS_MODEL_ID": giro.MODEL,
       "INGESTION_MODEL_REGION": "eu-south-1",
       "INGESTION_SOURCE_PREFIXES": ",".join(batch.EJ200_FOLDERS)}


def test_pages_stay_in_order_and_an_error_stops_the_others():
    started: list[int] = []

    def slow(page: int) -> int:
        started.append(page)
        time.sleep(0.01 * (5 - page % 5))
        return page * 2

    assert map_pages(slow, range(20), 4) == [n * 2 for n in range(20)]
    started.clear()

    def broken(page: int) -> int:
        if page == 0:
            raise ValueError
        return slow(page)

    with pytest.raises(ValueError):
        map_pages(broken, range(200), 2)
    assert len(started) < 200


def test_the_pdf_is_used_by_one_page_at_a_time():
    inside, most = 0, 0

    def draw(page: int) -> int:
        nonlocal inside, most
        inside += 1
        most = max(most, inside)
        time.sleep(0.002)
        inside -= 1
        return page

    map_pages(one_at_a_time(draw), range(20), 8)
    assert most == 1


class SlowModel(giro.Model):
    """Ogni risposta arriva dopo un po'; conta quante chiamate sono aperte insieme."""

    def __init__(self) -> None:
        super().__init__()
        self.open = self.most = 0
        self.lock = threading.Lock()

    def call_json(self, request, schema):
        with self.lock:
            self.open += 1
            self.most = max(self.most, self.open)
        time.sleep(0.03)
        with self.lock:
            self.open -= 1
            return super().call_json(request, schema)


def _convert(at_once: int) -> tuple[SlowModel, object]:
    pages = [Page([Run(72, 700 - 20 * i, 10, f"RN-1000 page {n} line {i} depth 0.{n} mm")
                   for i in range(8)]) for n in range(1, 13)]
    model = SlowModel()
    backend = ModelBackend(model, ModelSettings(model_id=giro.MODEL), dpi=20,
                           pages_at_once=at_once)
    with call_context(run_id="r1"):
        made = build_artifacts(DocumentInput(key="x/RN_1.pdf", name="RN_1.pdf",
                                             doc_type=DocType.RN, program=Program.ej200,
                                             data=make_pdf(pages)), backend)
    return model, made


def test_a_long_document_gives_the_same_result():
    alone, first = _convert(1)
    together, second = _convert(4)
    assert (alone.most, together.most) == (1, 4)
    assert first.record.model_dump_json() == second.record.model_dump_json()
    assert first.markdown == second.markdown


def test_long_documents_start_first():
    files = giro.manuals(3)
    longest = sorted(files)[2]
    files[longest] = make_pdf([Page([Run(72, 700, 10, f"TASK 72-00-01-200-00{n}")])
                               for n in range(1, 9)])
    order: list[str] = []

    class Seen(giro.Source):
        def read(self, key, **options):
            order.append(key)
            return super().read(key, **options)

    batch.run(giro.config(), giro.factory(Seen(files), giro.Store()), run_id="r1")
    assert order[0] == longest


def test_four_documents_and_four_pages_when_nothing_is_set():
    config = batch.RunConfig.from_env(Program.ej200, ENV)
    assert (config.workers, config.pages_at_once) == (4, 4)
    config = batch.RunConfig.from_env(
        Program.ej200, {**ENV, "INGESTION_RUN_WORKERS": "2", "INGESTION_PAGE_WORKERS": "1"})
    assert (config.workers, config.pages_at_once) == (2, 1)
    with pytest.raises(batch.RunConfigError):
        batch.RunConfig.from_env(Program.ej200, {**ENV, "INGESTION_RUN_WORKERS": "100"})


def test_a_process_that_cannot_start_does_not_stop_the_run():
    pool = WorkerPool(print, (lambda: None,), 2)  # una funzione così non passa a un processo
    waiting = [pool.submit(len, "abc") for _ in range(6)]
    for future in waiting:
        with pytest.raises(Exception):  # noqa: B017 - il tipo cambia con Python
            future.result(timeout=20)
    pool.close()
