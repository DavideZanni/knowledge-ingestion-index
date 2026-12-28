"""Report del giro (spec I01 §2.7): una riga per ogni file, mai testo dei documenti (DI01-10)."""

from datetime import datetime
from pathlib import Path

from ingestion.models import (
    FileOutcome,
    FileStatus,
    PipelineVersion,
    Program,
    ReportInvariantError,
    RunReport,
    RunStatus,
)


def build_run_report(*, run_id: str, program: Program, started_at: datetime,
                     finished_at: datetime, pipeline: PipelineVersion | None, inputs_total: int,
                     files: list[FileOutcome]) -> RunReport:
    """Costruisce il report del giro dai dati e dagli esiti dei file."""
    if len(files) != inputs_total:
        raise ReportInvariantError(f"{len(files)} outcomes for {inputs_total} inputs")
    counts = {status: 0 for status in FileStatus}
    for f in files:
        counts[f.status] += 1
    all_ok = all(f.status is FileStatus.ok for f in files)
    return RunReport(run_id=run_id, program=program, started_at=started_at,
                     finished_at=finished_at, pipeline=pipeline, inputs_total=inputs_total,
                     counts=counts, files=files,
                     run_status=RunStatus.completed if all_ok else RunStatus.completed_with_issues)


def render_markdown(report: RunReport) -> str:
    """Scrive il report ricevuto come testo Markdown e lo restituisce."""
    counts = " · ".join(f"{status} {n}" for status, n in report.counts.items())
    out = [f"# Report del giro {report.run_id}", "",
           f"Programma: {report.program} · inizio {report.started_at.isoformat()} · "
           f"esito: {report.run_status}", "", f"File: {report.inputs_total} · {counts}", ""]
    for f in report.files:  # una riga per file, con tutti i suoi motivi
        row = f"- {f.status} · {f.key}"
        if f.reasons:
            messages = " ".join(r.message for r in f.reasons)
            actions = " ".join(dict.fromkeys(r.action for r in f.reasons if r.action)) or "—"
            row += f" · {messages} · {actions}"
        out.append(row)
    return "\n".join(out) + "\n"


def write_report(report: RunReport, out_dir: Path) -> tuple[Path, Path]:
    """Salva il report in JSON e Markdown nella cartella ricevuta; restituisce i due percorsi."""
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path, md_path = out_dir / "report.json", out_dir / "report.md"
    json_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    md_path.write_text(render_markdown(report), encoding="utf-8")
    return json_path, md_path
