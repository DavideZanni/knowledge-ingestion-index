"""Una pagina di RN che il modello non ha letto resta visibile nell'indice."""

import json

from ingestion.knowledge.ingestion import read_ingestion_records


def rn(**extraction) -> bytes:
    fields = {"doc_type": "RN", "document_code": "RN-1000", "issue": "01", "title": None,
              "page_markdown": {"1": "# Prima", "3": "Terza"},
              "pages": [{"page_number": 1, "outcome": "native"},
                        {"page_number": 2, "outcome": "failed"},
                        {"page_number": 3, "outcome": "native"}], **extraction}
    return json.dumps({"status": "blocked", "reasons": ["model_unavailable"],
                       "extraction": fields}).encode()


def lines(data: bytes) -> tuple[str, ...]:
    entries, skipped = read_ingestion_records([("rn/RN-1000/RN-1000.json", data)], "ej200")
    assert not skipped
    return entries.catalog[0].lines


def test_an_unread_page_is_visible():
    assert lines(rn()) == ("<!-- page 1 -->", "# Prima", "<!-- page 2 -->",
                           "[pagina 2 non letta]", "<!-- page 3 -->", "Terza")


def test_a_record_without_pages_reads_as_before():
    assert lines(rn(pages=None)) == ("<!-- page 1 -->", "# Prima", "<!-- page 3 -->", "Terza")
