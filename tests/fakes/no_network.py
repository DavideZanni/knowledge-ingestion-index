"""Plugin pytest (caricato da addopts): ogni test gira senza rete."""

import socket

import pytest


class NetworkBlockedError(RuntimeError):
    pass


def _deny(*args, **kwargs):
    raise NetworkBlockedError("network access is blocked in tests")


@pytest.fixture(autouse=True)
def block_network(monkeypatch):
    monkeypatch.setattr(socket.socket, "connect", _deny)
    monkeypatch.setattr(socket, "create_connection", _deny)
    monkeypatch.setattr(socket, "getaddrinfo", _deny)
