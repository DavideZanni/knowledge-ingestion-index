"""Notifica del giro (spec I12 §2.5). Nessuna rete: `Notifier` è un'interfaccia, il finto registra;
l'invio vero su SNS sta in `notify_sns.py`.

Civile: intestazione, conteggi, file non `ok` con la frase del motivo, percorso del report.
EJ200: solo intestazione, conteggi e percorso (nessuna chiave di file, nessuna frase per file).
Il destinatario non sta mai nel codice: il riferimento al topic arriva da una variabile d'ambiente.
Nessun log: errori solo come nome del tipo (RQ-09).
"""

from collections.abc import Mapping
from typing import Protocol, Self

from ingestion.models import Contract, FileStatus, Program
from ingestion.report_page import PublicationReport, counts_line, report_title, row_reasons

MAX_ROWS = 20
TOPIC_ENV = "INGESTION_NOTIFY_TOPIC_REF"


class Notification(Contract):
    """Messaggio da inviare: oggetto, testo e chiave del report."""

    subject: str
    body: str
    report_key: str


class Notifier(Protocol):
    """Chi sa inviare una notifica."""

    def send(self, notification: Notification) -> None:
        """Invia la notifica ricevuta; non restituisce nulla."""
        ...


class FakeNotifier:
    """Registra le notifiche in memoria; `fail_with` simula un guasto dell'invio."""

    def __init__(self, fail_with: Exception | None = None):
        self.sent: list[Notification] = []
        self.fail_with = fail_with

    def send(self, notification: Notification) -> None:
        """Registra la notifica ricevuta, oppure solleva l'errore simulato."""
        if self.fail_with is not None:
            raise self.fail_with
        self.sent.append(notification)


class NotifySettings(Contract):
    """Impostazioni della notifica: riferimento al topic e se è attiva."""

    topic_ref: str | None = None
    enabled: bool = False

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> Self:
        """Legge le impostazioni dalle variabili d'ambiente ricevute e le restituisce."""
        ref = (environ.get(TOPIC_ENV) or "").strip()
        return cls(topic_ref=ref or None, enabled=bool(ref))


class NotifyOutcome(Contract):
    """Esito dell'invio: inviata, disattivata oppure tipo dell'errore."""

    sent: bool
    disabled: bool = False
    error_type: str | None = None


def photo_line(report: PublicationReport) -> str | None:
    """Solo numeri, quindi ammessa anche per EJ200: come cambia la fotografia pubblicata."""
    if report.delta is None:
        return None
    d = report.delta
    return (f"Fotografia: nuovi {len(d.added)} · cambiati {len(d.changed)} · "
            f"tolti {len(d.removed)} · trattenuti {len(report.withheld)}")


def build_notification(report: PublicationReport, report_key: str) -> Notification:
    """Costruisce la notifica dal report e dalla chiave del report; la restituisce."""
    title = report_title(report)
    subject = title.split(" · ")[0] + " · " + title.split(" · ")[-1]
    lines = [title, counts_line(report)]
    if (photo := photo_line(report)) is not None:
        lines.append(photo)
    if report.program is not Program.ej200:
        rows = [r for r in report.files if r.status is not FileStatus.ok]
        for r in rows[:MAX_ROWS]:
            reason = row_reasons(r) or (f"errore di tipo {r.error_type}" if r.error_type else "")
            lines.append(f"- {r.key}: {r.status}" + (f" · {reason}" if reason else ""))
        if len(rows) > MAX_ROWS:
            lines.append(f"e altri {len(rows) - MAX_ROWS}")
    lines.append(f"Report: {report_key}")
    return Notification(subject=subject, body="\n".join(lines), report_key=report_key)


def notify_run(notifier: Notifier | None, report: PublicationReport, report_key: str,
               settings: NotifySettings | None = None) -> NotifyOutcome:
    """Invia la notifica del giro se attiva; un errore non blocca. Restituisce l'esito."""
    if notifier is None or (settings is not None and not settings.enabled):
        return NotifyOutcome(sent=False, disabled=True)
    try:
        notifier.send(build_notification(report, report_key))
    except Exception as exc:  # noqa: BLE001 - una notifica fallita non blocca; solo il tipo
        return NotifyOutcome(sent=False, error_type=type(exc).__name__)
    return NotifyOutcome(sent=True)
