"""Quando un indice più piccolo si ferma e quando passa."""

import json

import pytest
from fakes.giro import Store

from ingestion.knowledge.build import build_index
from ingestion.knowledge.entries import CatalogDoc, Entries
from ingestion.knowledge.publish import publish_index
from ingestion.knowledge.run import OutputStoreAdapter

ROOT = "knowledge/ej200"


def publish(store: Store, version: str, documents: int):
    docs = [CatalogDoc(code=f"RN-{i}", kind="RN", document_id=f"d{i}", lines=("testo",), issue="1",
                       title="t") for i in range(documents)]
    index = build_index("ej200", Entries(catalog=docs), version=version)
    return publish_index(OutputStoreAdapter(store), ROOT, index)


@pytest.mark.parametrize("before, after, status", [
    (9, 8, "published"), (30, 26, "published"), (30, 25, "drop_blocked"), (4, 1, "drop_blocked"),
    (100, 95, "published"), (100, 89, "drop_blocked"), (3, 5, "published")])
def test_a_small_drop_passes_and_a_real_one_stops(before, after, status):
    store = Store()
    publish(store, "v1", before)
    result = publish(store, "v2", after)
    assert result.status == status
    assert result.drops == ((("documents", before, after),) if status == "drop_blocked" else ())


def test_consent_is_good_for_one_drop():
    store = Store()
    publish(store, "v1", 30)
    store.put(f"{ROOT}/accept_drop.json", json.dumps({"version": "v1"}).encode())
    assert publish(store, "v2", 20).status == "published"
    assert publish(store, "v3", 10).status == "drop_blocked"
