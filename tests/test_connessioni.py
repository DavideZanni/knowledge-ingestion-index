"""Le chiamate insieme al modello riusano le connessioni aperte."""

import boto3

from ingestion.llm import CONNECTIONS, ModelClient, ModelSettings


def test_the_connections_are_enough_for_the_calls_made_together(monkeypatch):
    asked = {}
    monkeypatch.setattr(boto3, "client", lambda *_a, **options: asked.update(options))
    ModelClient.from_settings(ModelSettings(model_id="eu.anthropic.prova", region="eu-south-1"))
    assert asked["config"].max_pool_connections == CONNECTIONS >= 48   # 12 documenti, 4 pagine
