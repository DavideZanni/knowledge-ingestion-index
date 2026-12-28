"""Fabbrica reale del comando `run` (D-119): client boto3 per S3, Bedrock e SNS (notifica del
report, D-120). Nessuna chiamata
all'importazione; i client si creano solo quando il giro parte, nel container."""

from collections.abc import Mapping
from dataclasses import dataclass
from functools import partial

from ingestion.aws_adapters import S3ObjectStore, S3SourceBucket
from ingestion.batch import (
    SAMPLE_OUTPUT_PREFIX,
    SAMPLE_ROOT,
    RunConfig,
    RunConfigError,
    RunServices,
)
from ingestion.documents import ModelBackend, bedrock_backend
from ingestion.night import MODEL_OVERRIDES, boto_config
from ingestion.notify import NotifySettings
from ingestion.notify_sns import SnsNotifier, is_topic_arn


@dataclass(frozen=True)
class Buckets:
    """Nomi dei bucket del giro: sorgente, archivio e prefisso dell'archivio."""

    source_bucket: str
    store_bucket: str
    store_prefix: str

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> "Buckets":
        """Legge i bucket dalle variabili d'ambiente ricevute; errore se mancano o non validi."""
        try:
            buckets = cls(environ["INGESTION_SOURCE_BUCKET"], environ["INGESTION_STORE_BUCKET"],
                          environ["INGESTION_STORE_PREFIX"])
        except KeyError as exc:
            raise RunConfigError(f"missing {exc.args[0]}") from None
        if not buckets.store_prefix.endswith("/") or "landing_area" in buckets.store_prefix:
            raise RunConfigError("invalid INGESTION_STORE_PREFIX")
        # D-132: the QA sample is never written; its runs write only to the agreed prefix.
        sources = [p for p in environ.get("INGESTION_SOURCE_PREFIXES", "").split(",") if p]
        sample = any(p.startswith(SAMPLE_ROOT) for p in sources)
        if buckets.store_prefix.startswith(SAMPLE_ROOT) or (
                sample and buckets.store_prefix != SAMPLE_OUTPUT_PREFIX):
            raise RunConfigError("invalid INGESTION_STORE_PREFIX")
        return buckets


def _backend(config: RunConfig, run_id: str, ledger: str) -> ModelBackend | None:
    """Per worker process (top level: picklable through functools.partial)."""
    if config.model_id is None:
        return None
    return bedrock_backend(config.model_id, ledger_path=ledger, run_id=run_id,
                           spend_cap_usd=config.spend_cap_usd,
                           rdr_text_only=config.rdr_text_only,
                           repair_text_only=config.repair_text_only,
                           cross_model_id=config.cross_model_id, region=config.region,
                           overrides=MODEL_OVERRIDES if config.night is not None else None,
                           pages_at_once=config.pages_at_once)


def notify_topic(environ: Mapping[str, str]) -> str | None:
    """INGESTION_NOTIFY_TOPIC_REF (D-120): ARN of the SNS topic of the run report; empty = off."""
    topic = NotifySettings.from_env(environ).topic_ref
    if topic is not None and not is_topic_arn(topic):
        raise RunConfigError("invalid INGESTION_NOTIFY_TOPIC_REF")
    return topic


def aws_run_factory(environ: Mapping[str, str]):
    """Restituisce la funzione che crea i servizi AWS del giro dalle variabili d'ambiente."""
    buckets = Buckets.from_env(environ)
    topic = notify_topic(environ)

    def factory(config: RunConfig, run_id: str, ledger: str) -> RunServices:
        import boto3  # lazy: tests and local tools import this module without AWS

        # Night run (D-146): time limits and adaptive retries; the day client is unchanged.
        s3 = (boto3.client("s3", config=boto_config()) if config.night is not None
              else boto3.client("s3"))
        return RunServices(
            source=S3SourceBucket(s3, buckets.source_bucket),
            store=S3ObjectStore(s3, buckets.store_bucket, buckets.store_prefix),
            backend_factory=partial(_backend, config, run_id, ledger),
            notifier=SnsNotifier(topic) if topic is not None else None,
            report_location=f"s3://{buckets.store_bucket}/{buckets.store_prefix}")

    return factory
