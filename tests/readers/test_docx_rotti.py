"""Un Word rovinato o gonfiato è «illeggibile», mai un errore del programma."""

import io
import random
import zipfile

import pytest
from docx import Document

from ingestion.readers.docx import DocxError, DocxLimits, read_docx


@pytest.fixture(scope="module")
def word() -> bytes:
    document = Document()
    document.add_heading("Procedura finta", 1)
    document.add_paragraph("1. Pulire la parte.")
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def swap(word: bytes, body: bytes) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(word)) as old, zipfile.ZipFile(
            out, "w", zipfile.ZIP_DEFLATED) as new:
        for name in old.namelist():
            new.writestr(name, body if name == "word/document.xml" else old.read(name))
    return out.getvalue()


def test_a_good_file_is_read(word):
    assert [p.text for p in read_docx(word).paragraphs] == ["Procedura finta",
                                                           "1. Pulire la parte."]


def test_damaged_files_only_give_the_unreadable_error(word):
    chance = random.Random(7)
    for _ in range(300):
        data = bytearray(word)
        for _ in range(chance.randint(1, 12)):
            data[chance.randrange(len(data))] = chance.randrange(256)
        try:
            read_docx(bytes(data[:chance.randint(len(data) // 2, len(data))]
                            if chance.random() < 0.3 else data))
        except DocxError:
            pass


@pytest.mark.parametrize("body", [
    b"<a>", b"", b"<?xml version='1.0' encoding='shift_jis'?><a/>",
    b"<?xml version='1.0' encoding='boh'?><a/>", b"<a>&altro;</a>"])
def test_broken_xml_is_unreadable(word, body):
    with pytest.raises(DocxError):
        read_docx(swap(word, body))


def test_depth_and_size_have_a_limit(word):
    with pytest.raises(DocxError) as deep:
        read_docx(swap(word, b"<a>" * 100 + b"</a>" * 100))
    assert deep.value.kind == "xml_too_deep"
    with pytest.raises(DocxError) as large:
        read_docx(word, DocxLimits(max_xml_bytes=1000))
    assert large.value.kind == "too_large"
