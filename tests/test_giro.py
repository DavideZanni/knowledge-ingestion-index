"""Il giro intero (`batch.run`) con S3 e modello finti."""

from datetime import timedelta

from fakes import giro

from ingestion import batch


def failed(report: batch.RunReport) -> dict[str, str | None]:
    return {name: o.error_type for name, o in giro.by_name(report).items()
            if "failed" in (o.json, o.markdown)}


def test_a_second_run_skips_what_did_not_change():
    source, store = giro.Source(giro.manuals(3)), giro.Store()
    first = batch.run(giro.config(), giro.factory(source, store), run_id="r1")
    second = batch.run(giro.config(), giro.factory(source, store), run_id="r2")
    assert first.complete and first.knowledge["documents"] == 3
    assert {o.skipped for o in second.outcomes} == {"unchanged"}
    assert second.knowledge["status"] == "unchanged"


def test_a_crashed_or_stuck_document_does_not_stop_the_others():
    source, store = giro.Source(giro.manuals(24)), giro.Store()
    config = giro.config(workers=2, document_timeout=timedelta(seconds=8))
    report = batch.run(config, giro.factory(source, store, giro.fragile_backend), run_id="r1")
    assert failed(report) == {"SPM_DOC010_ch1.pdf": "WorkerCrashed",
                              "SPM_DOC020_ch1.pdf": "DocumentTimeout"}
    assert report.knowledge["documents"] == 22


def test_one_worker_survives_a_crash_too():
    source, store = giro.Source(giro.manuals(12)), giro.Store()
    config = giro.config(separate_process=True)
    report = batch.run(config, giro.factory(source, store, giro.fragile_backend), run_id="r1")
    assert failed(report) == {"SPM_DOC010_ch1.pdf": "WorkerCrashed"}


def test_too_many_broken_documents_do_not_reach_the_index():
    source, store = giro.Source(giro.manuals(5)), giro.Store()
    source.fail = {key for key in source.files if "DOC003" in key}
    report = batch.run(giro.config(), giro.factory(source, store), run_id="r1")
    assert report.knowledge == {"status": "skipped_too_many_failures",
                                "code": "failed_percent:20.0"}
    assert "knowledge/civil/current.json" not in store.objects
