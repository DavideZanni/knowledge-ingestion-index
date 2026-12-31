"""Si prenota la spesa giusta, e quello che non arriva a Bedrock non conta (MI-16)."""

from typing import Any

import pytest

from ingestion.llm import (
    SHORT_ANSWER,
    ModelClient,
    ModelMessage,
    ModelPermanentError,
    ModelRequest,
    ModelSettings,
    ModelTemporaryError,
    ModelText,
)
from ingestion.models import Contract

SONNET = "eu.anthropic.claude-sonnet-5-5"


class _Value(Contract):
    value: int


class _Runtime:
    """Il servizio finto: una risposta che ha bisogno di `needs` token, o un errore."""

    def __init__(self, needs: int = 10, error: type[Exception] | None = None) -> None:
        self.needs, self.error, self.asked = needs, error, list[int]()

    def converse(self, **kwargs: Any) -> dict[str, Any]:
        """La risposta, tagliata se lo spazio non basta."""
        self.asked.append(kwargs["inferenceConfig"]["maxTokens"])
        if self.error is not None:
            raise self.error
        cut = self.needs > self.asked[-1]
        return {"output": {"message": {"content": [] if cut else [
                    {"toolUse": {"name": "emit_result", "input": {"value": 7}}}]}},
                "stopReason": "max_tokens" if cut else "tool_use",
                "usage": {"inputTokens": 100, "outputTokens": min(self.needs, self.asked[-1])}}


def _client(runtime: _Runtime, **settings: Any) -> ModelClient:
    return ModelClient(runtime, ModelSettings(model_id=SONNET, **settings), sleep=lambda _s: None)


def _request(answer_tokens: int | None = SHORT_ANSWER) -> ModelRequest:
    return ModelRequest(system=None, purpose="figures", answer_tokens=answer_tokens, messages=[
        ModelMessage(role="user", blocks=[ModelText(text="leggi")])])


def test_una_risposta_corta_prenota_poco() -> None:
    runtime = _Runtime()
    assert _client(runtime, spend_cap_usd=0.05).call_json(_request(), _Value).value.value == 7
    assert runtime.asked == [SHORT_ANSWER]
    with pytest.raises(ModelPermanentError, match="cost_cap"):   # con 16.000 token non ci sta
        _client(_Runtime(), spend_cap_usd=0.05).call_json(_request(None), _Value)


def test_una_risposta_tagliata_si_richiede_intera_e_si_pagano_tutte_e_due() -> None:
    runtime = _Runtime(needs=9000)
    client = _client(runtime)
    result = client.call_json(_request(), _Value)
    assert result.value.value == 7
    assert runtime.asked == [SHORT_ANSWER, 16000]
    assert result.usage.output_tokens == SHORT_ANSWER + 9000
    assert result.usage.calls == 2
    assert client.cost_usd == pytest.approx((200 * 2.2 + (SHORT_ANSWER + 9000) * 11) / 1e6)


def test_se_non_basta_neanche_tutto_lo_spazio_ci_si_ferma() -> None:
    runtime = _Runtime(needs=20000)
    with pytest.raises(ModelPermanentError, match="truncated"):
        _client(runtime).call_json(_request(), _Value)
    assert runtime.asked == [SHORT_ANSWER, 16000]


def test_uno_spazio_gia_piccolo_non_si_allarga() -> None:
    runtime = _Runtime()
    _client(runtime, max_tokens=1000).call_json(_request(), _Value)
    assert runtime.asked == [1000]


@pytest.mark.parametrize(("name", "free"), [
    ("EndpointConnectionError", True), ("ConnectTimeoutError", True),
    ("ProxyConnectionError", True), ("ReadTimeoutError", False), ("ConnectionClosedError", False)])
def test_senza_rete_non_si_conta_nessuna_spesa(name: str, free: bool) -> None:
    client = _client(_Runtime(error=type(name, (Exception,), {})))
    with pytest.raises(ModelTemporaryError):
        client.call_json(_request(), _Value)
    assert (client.cost_usd == 0) is free
