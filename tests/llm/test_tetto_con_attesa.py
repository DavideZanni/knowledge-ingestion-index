"""Un tetto basso non si ferma per colpa delle chiamate in corso, che prenotano la spesa massima."""

import pytest

from ingestion.llm import (
    ModelClient,
    ModelMessage,
    ModelPermanentError,
    ModelRequest,
    ModelSettings,
    ModelText,
    _estimate_usd,
)

MODEL = "eu.anthropic.claude-sonnet-5-5"
ASK = ModelRequest(system=None, purpose="prova", messages=[
    ModelMessage(role="user", blocks=[ModelText(text="ciao")])])


class Runtime:
    def converse(self, **_kwargs):
        return {"output": {"message": {"content": [{"text": "ok"}]}}, "stopReason": "end_turn",
                "usage": {"inputTokens": 10, "outputTokens": 10}}


def client(cap: float, sleep) -> ModelClient:
    return ModelClient(Runtime(), ModelSettings(model_id=MODEL, spend_cap_usd=cap), sleep=sleep)


def one_call() -> float:
    asking = client(1.0, lambda _s: None)
    return _estimate_usd(asking._build(ASK, None, None))


def test_it_waits_for_the_calls_that_are_running():
    waits: list[float] = []

    def sleep(seconds: float) -> None:
        waits.append(seconds)
        if len(waits) == 3:
            asking._ledger.settle(running, 0.001)   # l'altra chiamata è finita e costa poco

    asking = client(one_call() * 1.5, sleep)
    running = asking._ledger.reserve(one_call(), 10.0)
    assert asking.call_text(ASK).value == "ok" and len(waits) == 3 and not asking.cap_reached


@pytest.mark.parametrize("settled", [True, False])
def test_a_full_cap_still_stops(settled):
    """Spesa vera già al tetto: subito. Una prenotazione mai chiusa: dopo un'attesa finita."""
    waits: list[float] = []
    asking = client(one_call() * 1.5, waits.append)
    other = asking._ledger.reserve(one_call(), 10.0)
    if settled:
        asking._ledger.settle(other, one_call())
    with pytest.raises(ModelPermanentError):
        asking.call_text(ASK)
    assert asking.cap_reached and (not waits if settled else 0 < sum(waits) <= 60)
