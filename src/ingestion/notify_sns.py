"""Invio della notifica del giro su un topic SNS: gli iscritti (per esempio un'email) la ricevono.

Separato da `notify.py`, che resta senza rete (spec I12). Il topic arriva dall'ambiente
(`INGESTION_NOTIFY_TOPIC_REF`), mai dal codice; solo regioni UE.
Nessun log: un errore d'invio risale come eccezione e `notify_run` ne tiene solo il tipo.
"""

import re
import unicodedata
from collections.abc import Mapping
from typing import Any

from ingestion.notify import Notification, NotifySettings

_TOPIC_ARN = re.compile(
    r"^arn:aws:sns:(?P<region>eu-(?:south-1|west-[1-3]|central-1)):[0-9]{12}:[A-Za-z0-9_-]{1,256}$")
_SUBJECT_MAX = 100  # limite di SNS per l'oggetto dell'email


class SnsNotifier:
    """`client`: il client boto3 `sns`, iniettabile nei test; la regione viene dall'ARN."""

    def __init__(self, topic_arn: str, client: Any | None = None) -> None:
        match = _TOPIC_ARN.fullmatch(topic_arn)
        if match is None:
            raise ValueError("notify topic must be an SNS topic ARN in an allowed EU region")
        if client is None:
            import boto3  # lazy: il modulo si importa senza boto3 e senza rete

            client = boto3.client("sns", region_name=match["region"])
        self._client = client
        self._topic_arn = topic_arn

    def send(self, notification: Notification) -> None:
        """Pubblica la notifica ricevuta sul topic SNS."""
        self._client.publish(TopicArn=self._topic_arn, Subject=sns_subject(notification.subject),
                             Message=notification.body)


def is_topic_arn(value: str) -> bool:
    """Riferimento al topic accettato da `SnsNotifier` (controllo della configurazione, senza
    client)."""
    return _TOPIC_ARN.fullmatch(value) is not None


def sns_subject(subject: str) -> str:
    """Oggetto ammesso da SNS: ASCII stampabile, una riga, al massimo 100 caratteri."""
    text = unicodedata.normalize("NFKD", subject.replace("·", "-"))
    text = "".join(ch for ch in text if 32 <= ord(ch) < 127)
    return " ".join(text.split())[:_SUBJECT_MAX] or "Ingestion"


def notifier_from_env(environ: Mapping[str, str], client: Any | None = None) -> SnsNotifier | None:
    """Il postino del giro dalla configurazione: None se il topic non è impostato."""
    settings = NotifySettings.from_env(environ)
    if not settings.enabled or settings.topic_ref is None:
        return None
    return SnsNotifier(settings.topic_ref, client)
