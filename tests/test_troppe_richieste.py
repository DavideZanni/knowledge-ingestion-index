"""Quando il servizio dice «troppe richieste» si aspetta di più, senza pagare (MI-14)."""

from typing import Any

import pytest

from ingestion.llm import (
    BUSY_ATTEMPTS,
    ModelClient,
    ModelMessage,
    ModelRequest,
    ModelSettings,
    ModelTemporaryError,
    ModelText,
)


class ThrottlingException(Exception):
    """Troppe richieste."""


class InternalServerException(Exception):
    """Il servizio ha un guasto."""


class _Runtime:
    """Il servizio finto: gli errori dati, poi una risposta."""

    def __init__(self, *errors: type[Exception]) -> None:
        self.errors, self.calls = list(errors), 0

    def converse(self, **_kwargs: Any) -> dict[str, Any]:
        """Una risposta, o il prossimo errore."""
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        return {"output": {"message": {"content": [{"text": "ecco"}]}}, "stopReason": "end_turn",
                "usage": {"inputTokens": 10, "outputTokens": 5}}


def _ask(runtime: _Runtime, **options: Any) -> tuple[ModelClient, Any]:
    client = ModelClient(runtime, ModelSettings(model_id="eu.anthropic.claude-haiku-5-5"),
                         sleep=lambda _s: None, **options)
    request = ModelRequest(system=None, purpose="prova", messages=[
        ModelMessage(role="user", blocks=[ModelText(text="leggi")])])
    try:
        return client, client.call_text(request).value
    except ModelTemporaryError as error:
        return client, (error.kind, error.calls)


def test_dopo_cinque_rifiuti_la_risposta_arriva() -> None:
    client, answer = _ask(_Runtime(*[ThrottlingException] * 5), busy_attempts=BUSY_ATTEMPTS)
    assert answer == "ecco"
    assert client.cost_usd < 0.00001   # i rifiuti non si pagano


def test_se_rifiuta_sempre_ci_si_arrende() -> None:
    runtime = _Runtime(*[ThrottlingException] * 20)
    assert _ask(runtime, busy_attempts=BUSY_ATTEMPTS)[1] == ("rate_limit", BUSY_ATTEMPTS)
    assert runtime.calls == BUSY_ATTEMPTS


@pytest.mark.parametrize(("errors", "calls"), [
    ([InternalServerException] * 20, 3),
    ([ThrottlingException, InternalServerException, InternalServerException,
      InternalServerException, ThrottlingException], 4)])
def test_gli_altri_guasti_si_provano_tre_volte(errors: list[type[Exception]], calls: int) -> None:
    assert _ask(_Runtime(*errors), busy_attempts=BUSY_ATTEMPTS)[1] == ("server", calls)


def test_senza_chiederlo_i_tentativi_restano_tre() -> None:
    assert _ask(_Runtime(*[ThrottlingException] * 20))[1] == ("rate_limit", 3)
