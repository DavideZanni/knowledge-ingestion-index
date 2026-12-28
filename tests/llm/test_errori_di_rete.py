"""Un errore di rete passeggero si riprova; un errore del programma no."""

import pytest
from botocore import exceptions as aws
from botocore.exceptions import ClientError

from ingestion.llm import (
    ModelClient,
    ModelMessage,
    ModelRequest,
    ModelSettings,
    ModelTemporaryError,
    ModelText,
    _spread_wait,
)

REQUEST = ModelRequest(system=None, purpose="prova", messages=[
    ModelMessage(role="user", blocks=[ModelText(text="ciao")])])
ANSWER = {"output": {"message": {"content": [{"text": "bene"}]}}, "stopReason": "end_turn",
          "usage": {"inputTokens": 1, "outputTokens": 1}}
URL = {"endpoint_url": "https://esempio"}


class Runtime:
    def __init__(self, *failures: Exception) -> None:
        self.failures = list(failures)
        self.calls = 0

    def converse(self, **_kwargs):
        self.calls += 1
        if self.failures:
            raise self.failures.pop(0)
        return ANSWER


def client(runtime: Runtime, **options) -> ModelClient:
    options.setdefault("sleep", lambda _wait: None)
    return ModelClient(runtime, ModelSettings(model_id="eu.anthropic.claude-haiku-5-5"), **options)


@pytest.mark.parametrize("failure", [
    aws.ConnectionClosedError(**URL), aws.SSLError(error="x", **URL),
    aws.ProxyConnectionError(proxy_url="p"), aws.HTTPClientError(error="x"),
    aws.ResponseStreamingError(error="x"), aws.EndpointConnectionError(**URL),
    aws.IncompleteReadError(actual_bytes=1, expected_bytes=2),
    ClientError({"Error": {"Code": "ModelErrorException"}}, "Converse")],
    ids=lambda e: type(e).__name__)
def test_a_network_failure_is_tried_again(failure):
    runtime = Runtime(failure)
    assert client(runtime).call_text(REQUEST).value == "bene"
    assert runtime.calls == 2


def test_after_three_attempts_it_is_temporary():
    runtime = Runtime(*[aws.ConnectionClosedError(**URL)] * 5)
    with pytest.raises(ModelTemporaryError):
        client(runtime).call_text(REQUEST)
    assert runtime.calls == 3


def test_a_program_error_is_not_hidden():
    with pytest.raises(KeyError):
        client(Runtime(KeyError("x"))).call_text(REQUEST)


def test_waits_are_spread_and_longer_when_asked_to_slow_down():
    waits: list[float] = []
    client(Runtime(aws.ConnectionClosedError(**URL)), sleep=waits.append,
           spread=_spread_wait).call_text(REQUEST)
    assert 2 <= waits[0] <= 4
    assert 8 <= _spread_wait(2, "rate_limit") <= 16
