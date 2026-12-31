"""CLI sottile (spec I13 §2.5): legge la configurazione dall'ambiente, la valida e compone le
porte con una fabbrica iniettabile. Nessuna logica propria: il giro settimanale `run` del
container (D-119) sta in `batch.py`; `review`, `rollback` e `publish` in `publish/`."""

import argparse
import csv
import json
import os
import sys
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import TextIO

from pydantic import ValidationError

from ingestion import batch
from ingestion.config import Settings
from ingestion.figures_run import read_figures
from ingestion.knowledge.restore import IndexCare
from ingestion.live_log import LiveLog
from ingestion.markdown_run import rewrite_markdown
from ingestion.models import DocType, FileOutcome, PipelineVersion, Program
from ingestion.notify import Notifier, notify_run
from ingestion.publish import corrections
from ingestion.publish import rollback as rollback_ops
from ingestion.publish.sheet import SheetDocument, sheet_to_corrections
from ingestion.publish.snapshot import ObjectStore, PublishRequest
from ingestion.report import build_run_report
from ingestion.report_page import (
    ReportWriteError,
    build_publication_report,
    write_publication_report,
)
from ingestion.trial_check import DEFAULT_CAP_USD as CHECK_CAP_USD
from ingestion.trial_check import check_numbers
from ingestion.trial_numbers import count_numbers, last_trial
from ingestion.trial_run import DEFAULT_CAP_USD, try_documents

EXIT_OK, EXIT_INCOMPLETE, EXIT_CONFIG, EXIT_INTERNAL = 0, 1, 2, 3


@dataclass(frozen=True)
class Services:
    """Servizi usati dalla riga di comando: versione pipeline, orologio e simili."""

    pipeline: PipelineVersion
    clock: Callable[[], datetime]
    publication_store: ObjectStore | None = None
    publication_prefix: str | None = None
    review_resolver: Callable[[Program, DocType, str], SheetDocument | None] | None = None
    publish_request: Callable[[Program], PublishRequest] | None = None
    # Dopo `publish`: report su S3 (reports/<programma>/) e notifica del giro. `run_outcomes` dà
    # gli esiti per file del giro (fabbrica reale di I17); senza, il report ha solo la
    # pubblicazione. Senza `notifier` la notifica è spenta.
    notifier: Notifier | None = None
    run_outcomes: Callable[[Program], list[FileOutcome]] | None = None


Factory = Callable[[Settings], Services]


class _ConfigError(Exception):
    """Configurazione non valida; il messaggio non riporta mai i valori."""


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ingestion.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    run.add_argument("--program", required=True, choices=[p.value for p in Program])
    run.add_argument("--only", help="tipi da lavorare, per esempio RDR; l'indice resta intero")
    run.add_argument("--limit", type=int,
                     help="quanti documenti leggere al massimo; il giro dopo va avanti da lì")
    run.add_argument("--log", action="store_true", help="dice che cosa sta facendo, riga per riga")
    index = sub.add_parser("index", help="mostra l'indice in uso o torna a una versione di prima")
    index.add_argument("--program", required=True, choices=[p.value for p in Program])
    action = index.add_mutually_exclusive_group()
    action.add_argument("--to", help="versione da rimettere in uso; poi i giri non la cambiano")
    action.add_argument("--release", action="store_true", help="i giri tornano ad aggiornarlo")
    action.add_argument("--accept-drop", action="store_true",
                        help="il prossimo giro può pubblicare un indice più piccolo, una volta")
    index.add_argument("--yes", action="store_true", help="senza, si vede solo che cosa farebbe")
    pages = sub.add_parser("markdown", help="riscrive i Markdown già fatti nella forma di oggi, "
                           "dal PDF e dal JSON: non usa il modello")
    pages.add_argument("--program", required=True, choices=[p.value for p in Program])
    pages.add_argument("--yes", action="store_true", help="scrive; senza, conta e basta")
    figures = sub.add_parser("figures", help="legge disegni e foto di pochi documenti, a parte")
    figures.add_argument("--program", required=True, choices=[p.value for p in Program])
    figures.add_argument("--only", help="tipi, per esempio RN")
    figures.add_argument("--name", help="solo i documenti con questo testo nel nome")
    figures.add_argument("--limit", type=int, default=10, help="quanti documenti al massimo")
    figures.add_argument("--yes", action="store_true", help="senza, dice solo quanti sarebbero")
    trial = sub.add_parser("trial", help="rilegge pochi documenti in una cartella a parte")
    trial.add_argument("--program", required=True, choices=[p.value for p in Program])
    trial.add_argument("--only", help="tipi, per esempio RN,RDR")
    trial.add_argument("--name", help="solo i documenti con questo testo nel nome")
    trial.add_argument("--limit", type=int, default=6, help="quanti documenti al massimo")
    trial.add_argument("--cap", type=float, default=DEFAULT_CAP_USD, help="tetto di spesa in $")
    trial.add_argument("--yes", action="store_true", help="senza, dice solo quanti sarebbero")
    trial.add_argument("--log", action="store_true",
                       help="dice che cosa sta facendo, riga per riga")
    numbers = sub.add_parser("numbers", help="nell'ultima prova, i numeri diversi da prima nelle "
                             "pagine solo immagine: non usa il modello")
    numbers.add_argument("--program", required=True, choices=[p.value for p in Program])
    numbers.add_argument("--check", action="store_true",
                         help="due modelli guardano sul foglio chi ha ragione (costa)")
    numbers.add_argument("--cap", type=float, default=CHECK_CAP_USD, help="tetto di spesa in $")
    numbers.add_argument("--yes", action="store_true",
                         help="con --check: senza, dice solo quanti sarebbero")
    review = sub.add_parser("review")
    review.add_argument("--program", required=True, choices=[p.value for p in Program])
    review.add_argument("--sheet", required=True, type=Path)
    review.add_argument("--reviewer", required=True)
    review.add_argument("--yes", action="store_true")

    rollback = sub.add_parser("rollback")
    rollback.add_argument("--program", required=True, choices=[p.value for p in Program])
    target = rollback.add_mutually_exclusive_group()
    target.add_argument("--to")
    target.add_argument("--release-hold", action="store_true")
    rollback.add_argument("--allow-unmarked", action="store_true")
    rollback.add_argument("--requested-by")
    rollback.add_argument("--released-by")
    rollback.add_argument("--reason-code", choices=rollback_ops.REASON_CODES)
    rollback.add_argument("--yes", action="store_true")

    publish = sub.add_parser("publish")
    publish.add_argument("--program", required=True, choices=[p.value for p in Program])
    return parser


def _publication_services(svc: Services, *, review: bool = False,
                          publish: bool = False) -> tuple[ObjectStore, str] | None:
    if svc.publication_store is None or svc.publication_prefix is None:
        return None
    if review and svc.review_resolver is None:
        return None
    if publish and svc.publish_request is None:
        return None
    return svc.publication_store, svc.publication_prefix


def _review_summary(result) -> dict[str, object]:
    grouped: dict[tuple[str, str, str], dict[str, int]] = {}
    for item in result.corrections:
        key = (item.program.value, item.doc_type.value, item.sha256)
        grouped[key] = {"corrections": 1, "pages": len(item.correction.pages),
                        "fields": len(item.correction.fields)}
    documents = [
        {"program": key[0], "doc_type": key[1], "sha256": key[2], **counts}
        for key, counts in sorted(grouped.items())
    ]
    return {
        "documents": documents,
        "discarded": [row.model_dump(mode="json") for row in result.discarded],
        "held_back": [key.model_dump(mode="json") for key in result.held_back],
    }


def _review(args, svc: Services, out: TextIO) -> int:
    services = _publication_services(svc, review=True)
    if services is None:
        print("configuration error: publication services unavailable", file=sys.stderr)
        return EXIT_CONFIG
    store, prefix = services
    resolver = svc.review_resolver
    assert resolver is not None
    try:
        with args.sheet.open("r", encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            required = {"program", "doc_type", "sha256", "page", "field_path", "field_value",
                        "corrected_text", "reviewer_ok", "release", "notes"}
            if reader.fieldnames is None or not required.issubset(reader.fieldnames):
                raise ValueError("invalid review sheet")

            def resolve(program: Program, doc_type: DocType, sha256: str):
                if program != Program(args.program):
                    return None
                return resolver(program, doc_type, sha256)

            result = sheet_to_corrections(reader, resolver=resolve, reviewed_by=args.reviewer,
                                          clock=svc.clock)
    except Exception:
        print("review failed: invalid sheet or unavailable review data", file=sys.stderr)
        return EXIT_INCOMPLETE

    summary = _review_summary(result)
    summary["confirmed"] = bool(args.yes)
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True), file=out, flush=True)
    if not args.yes:
        return EXIT_INCOMPLETE
    try:
        for item in result.corrections:
            corrections.write_correction(store, prefix, item.program, item.doc_type, item.sha256,
                                         item.correction, clock=svc.clock)
    except Exception as exc:
        print(f"review failed: {type(exc).__name__}", file=sys.stderr)
        return EXIT_INCOMPLETE
    return EXIT_INCOMPLETE if result.discarded or result.held_back else EXIT_OK


def _rollback(args, svc: Services, out: TextIO) -> int:
    services = _publication_services(svc)
    if services is None:
        print("configuration error: publication services unavailable", file=sys.stderr)
        return EXIT_CONFIG
    store, prefix = services
    program = Program(args.program)
    if args.release_hold:
        if args.allow_unmarked or not args.released_by:
            return EXIT_CONFIG
        if not args.yes:
            print(json.dumps({"action": "release_hold", "confirmed": False,
                              "program": program.value}), file=out)
            return EXIT_INCOMPLETE
        try:
            released = rollback_ops.release_hold(store, prefix=prefix, program=program,
                                                  clock=svc.clock,
                                                  released_by=args.released_by)
        except Exception as exc:
            print(f"rollback failed: {type(exc).__name__}", file=sys.stderr)
            return EXIT_INCOMPLETE
        print(json.dumps({"action": "release_hold", "released": released,
                          "program": program.value}), file=out)
        return EXIT_OK
    if args.allow_unmarked and args.to is None:
        return EXIT_CONFIG
    if not args.requested_by or not args.reason_code:
        return EXIT_CONFIG
    try:
        result = rollback_ops.rollback(
            store, prefix=prefix, program=program, to=args.to, clock=svc.clock,
            requested_by=args.requested_by, reason_code=args.reason_code,
            allow_unmarked=args.allow_unmarked)
    except Exception as exc:
        print(f"rollback failed: {type(exc).__name__}", file=sys.stderr)
        return EXIT_INCOMPLETE
    print(json.dumps({"status": result.status, "from_snapshot": result.from_snapshot,
                      "to_snapshot": result.to_snapshot, "verified": result.verified},
                     sort_keys=True), file=out)
    return EXIT_OK if result.verified else EXIT_INCOMPLETE


def _publish(args, svc: Services, out: TextIO) -> int:
    services = _publication_services(svc, publish=True)
    if services is None:
        print("configuration error: publication services unavailable", file=sys.stderr)
        return EXIT_CONFIG
    store, prefix = services
    program = Program(args.program)
    started_at = svc.clock()
    assert svc.publish_request is not None  # checked by _publication_services
    try:
        request = svc.publish_request(program)
        if request.program != program:
            raise ValueError("publication program mismatch")
        result = corrections.publish_with_corrections(
            store, request, prefix=prefix, clock=svc.clock,
            load=corrections.store_loader(store, prefix, program))
    except Exception as exc:
        print(f"publish failed: {type(exc).__name__}", file=sys.stderr)
        return EXIT_INCOMPLETE
    counts = Counter(notice.kind for notice in result.corrections)
    summary = {
        "status": result.status,
        "snapshot_id": result.snapshot_id,
        "previous_snapshot_id": result.previous_snapshot_id,
        "entries": result.entries,
        "checks": [{"name": check.name, "level": check.level, "reason": check.reason}
                   for check in result.checks],
        "corrections": dict(sorted(counts.items())),
        **_report_and_notify(svc, program, result, store, prefix, started_at),
    }
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True), file=out)
    return EXIT_INCOMPLETE if result.status == "blocked" else EXIT_OK


def _report_and_notify(svc: Services, program: Program, result, store: ObjectStore,
                       prefix: str, started_at: datetime) -> dict[str, object]:
    """Report del giro su S3 e notifica: un guasto qui non cambia l'esito della pubblicazione."""
    try:
        files = svc.run_outcomes(program) if svc.run_outcomes is not None else []
        run = build_run_report(run_id=result.run_id, program=program, started_at=started_at,
                               finished_at=svc.clock(), pipeline=svc.pipeline,
                               inputs_total=len(files), files=files)
        report = build_publication_report(run, result)
    except Exception as exc:  # noqa: BLE001 - solo il tipo, mai i dati
        print(f"report failed: {type(exc).__name__}", file=sys.stderr)
        return {"report_key": None, "notified": False}
    try:
        _, report_key = write_publication_report(store, prefix, report)
    except ReportWriteError as exc:
        print(f"report failed: {exc.error_type}", file=sys.stderr)
        report_key = None
    sent = notify_run(svc.notifier, report, report_key or "report non scritto")
    if sent.error_type is not None:
        print(f"notify failed: {sent.error_type}", file=sys.stderr)
    return {"report_key": report_key, "notified": sent.sent}


def _settings(program: Program, environ: Mapping[str, str]) -> Settings:
    try:
        return Settings.from_env({**environ, "INGESTION_PROGRAM": program.value})
    except (ValidationError, KeyError):
        # Solo i nomi dei campi: i valori possono essere percorsi o dati sensibili.
        raise _ConfigError("invalid configuration") from None


def _run(program: Program, env: Mapping[str, str], out: TextIO,
         run_factory: "Callable[[Mapping[str, str]], batch.RunFactory] | None",
         only: str | None = None, live: LiveLog | None = None,
         limit: int | None = None) -> int:
    """Giro settimanale (D-119): non usa la fabbrica né `Settings` degli altri comandi."""
    try:
        config = replace(batch.RunConfig.from_env(program, env), limit=limit)
        if only is not None:
            config = replace(config, only=batch.selected_types(program, only))
        factory = _factory_of(run_factory)(env)
    except batch.RunConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    try:
        report = batch.run(config, factory, live=live)
    except batch.RunLocked:
        print("run skipped: another run of this program is in progress", file=sys.stderr)
        return EXIT_INCOMPLETE
    print(batch.headline(report), file=sys.stderr)
    print(json.dumps(batch.summary(report), ensure_ascii=False, sort_keys=True), file=out)
    return EXIT_OK if report.complete else EXIT_INCOMPLETE


def _index(args, env: Mapping[str, str], out: TextIO,
           run_factory: "Callable[[Mapping[str, str]], batch.RunFactory] | None") -> int:
    """L'indice in uso: si guarda, si torna indietro, si toglie il fermo, si accetta un calo."""
    program = Program(args.program)
    try:
        factory = _factory_of(run_factory)(env)
        services = factory(batch.RunConfig.from_env(program, env), "index", "")
    except batch.RunConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    care = IndexCare(services.store, program.value, services.clock)
    try:
        if args.to is not None:
            done = care.restore(args.to, confirmed=args.yes)
        elif args.release:
            done = care.release(confirmed=args.yes)
        elif args.accept_drop:
            done = care.accept_drop(confirmed=args.yes)
        else:
            done = True
        state = care.state()
    except ValueError as exc:  # a code, never document text
        print(f"index not changed: {exc}", file=sys.stderr)
        return EXIT_INCOMPLETE
    print(json.dumps({**state, "changed": done and args.yes}, ensure_ascii=False, sort_keys=True),
          file=out)
    return EXIT_OK if done else EXIT_INCOMPLETE


def _markdown(args, env: Mapping[str, str], out: TextIO,
              run_factory: "Callable[[Mapping[str, str]], batch.RunFactory] | None") -> int:
    """I Markdown già fatti nella forma di oggi, senza modello."""
    program = Program(args.program)
    try:
        report = rewrite_markdown(batch.RunConfig.from_env(program, env),
                                  _factory_of(run_factory)(env), confirmed=args.yes)
    except batch.RunConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    except batch.RunLocked:
        print("not started: a run of this program is in progress", file=sys.stderr)
        return EXIT_INCOMPLETE
    print(json.dumps(report.summary(), ensure_ascii=False, sort_keys=True), file=out)
    return EXIT_OK if not (report.failed or report.stopped) else EXIT_INCOMPLETE


def _figures(args, env: Mapping[str, str], out: TextIO,
             run_factory: "Callable[[Mapping[str, str]], batch.RunFactory] | None") -> int:
    """Disegni e foto: solo quando lo chiede una persona, in un file accanto al Markdown."""
    program = Program(args.program)
    try:
        config = batch.RunConfig.from_env(program, env)
        if args.only is not None:
            config = replace(config, only=batch.selected_types(program, args.only))
        report = read_figures(config, _factory_of(run_factory)(env), name=args.name,
                              limit=max(0, args.limit), confirmed=args.yes)
    except batch.RunConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    print(json.dumps(report.summary(), ensure_ascii=False, sort_keys=True), file=out)
    return EXIT_OK if not (report.stopped or report.failed) else EXIT_INCOMPLETE


def _trial(args, env: Mapping[str, str], out: TextIO,
           run_factory: "Callable[[Mapping[str, str]], batch.RunFactory] | None") -> int:
    """Pochi documenti riletti in una cartella a parte: indice e risultati non cambiano."""
    program = Program(args.program)
    try:
        config = batch.RunConfig.from_env(program, env)
        config = replace(config, spend_cap_usd=min(args.cap, config.spend_cap_usd))
        if args.only is not None:
            config = replace(config, only=batch.selected_types(program, args.only))
        report = try_documents(config, _factory_of(run_factory)(env), name=args.name,
                               limit=max(0, args.limit), confirmed=args.yes,
                               live=_live(args.log))
    except batch.RunConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    print(json.dumps(report.summary(), ensure_ascii=False, sort_keys=True), file=out)
    return EXIT_OK if report.stopped is None else EXIT_INCOMPLETE


def _numbers(args, env: Mapping[str, str], out: TextIO,
             run_factory: "Callable[[Mapping[str, str]], batch.RunFactory] | None") -> int:
    """I numeri delle pagine solo immagine dell'ultima prova, confrontati con quelli in uso."""
    program = Program(args.program)
    try:
        config = batch.RunConfig.from_env(program, env)
        if args.check:
            config = replace(config, spend_cap_usd=min(args.cap, config.spend_cap_usd))
            checked = check_numbers(config, _factory_of(run_factory)(env), confirmed=args.yes)
            print(json.dumps(asdict(checked), ensure_ascii=False, sort_keys=True), file=out)
            return EXIT_OK if checked.folder and not checked.failed else EXIT_INCOMPLETE
        store = _factory_of(run_factory)(env)(config, "numbers", "").store
    except batch.RunConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    folder = last_trial(store)
    said = {"folder": folder, "scans": count_numbers(store, folder) if folder else {}}
    print(json.dumps(said, ensure_ascii=False, sort_keys=True), file=out)
    return EXIT_OK if folder else EXIT_INCOMPLETE


def _live(wanted: bool) -> LiveLog | None:
    """Il diario a schermo, sul canale dei messaggi: il riepilogo in JSON resta pulito."""
    return LiveLog(lambda line: print(line, file=sys.stderr, flush=True)) if wanted else None


def _factory_of(run_factory: "Callable[[Mapping[str, str]], batch.RunFactory] | None"
                ) -> "Callable[[Mapping[str, str]], batch.RunFactory]":
    if run_factory is not None:
        return run_factory
    from ingestion.runtime import aws_run_factory

    return aws_run_factory


def main(argv: Sequence[str], factory: Factory | None = None, *,
         environ: Mapping[str, str] | None = None, stdout=None,
         run_factory: "Callable[[Mapping[str, str]], batch.RunFactory] | None" = None) -> int:
    """Esegue la riga di comando con gli argomenti dati e restituisce il codice di uscita."""
    out = stdout or sys.stdout
    try:
        args = _parser().parse_args(list(argv))
    except SystemExit as exc:
        return EXIT_CONFIG if exc.code else EXIT_OK
    program = Program(args.program)
    env = os.environ if environ is None else environ
    if args.command in {"run", "index", "figures", "markdown", "trial", "numbers"}:
        try:
            if args.command == "run":
                return _run(program, env, out, run_factory, args.only, _live(args.log),
                            args.limit)
            chosen = {"index": _index, "figures": _figures, "markdown": _markdown,
                      "trial": _trial, "numbers": _numbers}[args.command]
            return chosen(args, env, out, run_factory)
        except Exception as exc:  # noqa: BLE001 - D-99: errore interno, solo il tipo
            print(f"internal error: {type(exc).__name__}", file=sys.stderr)
            return EXIT_INTERNAL
    if factory is None:
        print("configuration error: no service factory for this command", file=sys.stderr)
        return EXIT_CONFIG
    try:
        settings = _settings(program, env)
    except _ConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    try:
        svc = factory(settings)
    except Exception:
        print("configuration error: service factory failed", file=sys.stderr)
        return EXIT_CONFIG
    try:
        return _dispatch(args, svc, out)
    except Exception as exc:  # noqa: BLE001 - D-99: errore interno, solo il tipo
        print(f"internal error: {type(exc).__name__}", file=sys.stderr)
        return EXIT_INTERNAL


def _dispatch(args, svc: Services, out: TextIO) -> int:
    if args.command == "review":
        return _review(args, svc, out)
    if args.command == "rollback":
        return _rollback(args, svc, out)
    return _publish(args, svc, out)


if __name__ == "__main__":  # pragma: no cover - entrypoint del container
    import logging

    # Log del container su stderr (CloudWatch): nomi, codici e conteggi, mai testo dei documenti.
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s %(message)s")
    raise SystemExit(main(sys.argv[1:]))
