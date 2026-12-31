"""Le istruzioni uguali a ogni domanda si pagano meno, e il conto della spesa lo sa (MI-22)."""

from typing import Any

import pytest

from ingestion.llm import (
    ModelClient,
    ModelMessage,
    ModelPermanentError,
    ModelRequest,
    ModelSettings,
    ModelText,
)
from ingestion.models import Contract

POINT = {"cachePoint": {"type": "default"}}


class _Value(Contract):
    value: int


class ValidationException(Exception):
    """La domanda non è scritta come vuole il servizio."""


class _Runtime:
    """Il servizio finto; `refuses`: non accetta il segno della memoria, o niente del tutto."""

    def __init__(self, refuses: str = "", **usage: int) -> None:
        self.refuses, self.systems = refuses, list[Any]()
        self.usage = {"inputTokens": 100, "outputTokens": 10, **usage}

    def converse(self, **kwargs: Any) -> dict[str, Any]:
        """La risposta, se la domanda va bene."""
        self.systems.append(kwargs["system"])
        if self.refuses == "tutto" or (self.refuses and POINT in kwargs["system"]):
            raise ValidationException
        return {"output": {"message": {"content": [
                    {"toolUse": {"name": "emit_result", "input": {"value": 7}}}]}},
                "stopReason": "tool_use", "usage": self.usage}


def _client(runtime: _Runtime, **options: Any) -> ModelClient:
    return ModelClient(runtime, ModelSettings(model_id="eu.anthropic.claude-sonnet-5-5"),
                       sleep=lambda _s: None, **options)


REQUEST = ModelRequest(system="Leggi la pagina.", purpose="prova", messages=[
    ModelMessage(role="user", blocks=[ModelText(text="pagina 1")])])


def test_il_segno_sta_dopo_le_istruzioni_e_solo_se_acceso() -> None:
    runtime = _Runtime()
    _client(runtime, remember=True).call_json(REQUEST, _Value)
    _client(runtime).call_json(REQUEST, _Value)
    assert runtime.systems[0] == [*runtime.systems[1], POINT]
    assert "Leggi la pagina." in runtime.systems[0][0]["text"]
    assert len(runtime.systems[1]) == 1


def test_la_spesa_conta_i_token_ricordati() -> None:
    client = _client(_Runtime(cacheReadInputTokens=1000, cacheWriteInputTokens=400),
                     remember=True)
    result = client.call_json(REQUEST, _Value)
    assert result.usage.input_tokens == 1500
    assert client.cost_usd == pytest.approx(
        ((100 + 1000 * 0.1 + 400 * 1.25) * 2.2 + 10 * 11) / 1e6)


def test_un_modello_che_non_ricorda_risponde_lo_stesso() -> None:
    runtime = _Runtime(refuses="memoria")
    client = _client(runtime, remember=True)
    assert client.call_json(REQUEST, _Value).value.value == 7
    assert client.call_json(REQUEST, _Value).value.value == 7
    assert [POINT in system for system in runtime.systems] == [True, False, False]


def test_una_domanda_sbagliata_resta_sbagliata() -> None:
    runtime = _Runtime(refuses="tutto")
    client = _client(runtime, remember=True)
    for _ in range(2):
        with pytest.raises(ModelPermanentError, match="invalid_request"):
            client.call_json(REQUEST, _Value)
    # Non è colpa della memoria: alla domanda dopo si prova ancora con lei.
    assert [POINT in system for system in runtime.systems] == [True, False, True, False]
    assert client.cost_usd == 0
