"""Test di I02 (spec I02 §5): lettore PDF nativo e controllo incrociato, solo PDF sintetici."""

import io
import logging
import re

import pdfplumber
import pytest
from fakes.builders import run, spm_key
from fixtures.sintetici.pdf.builder import Img, Page, Rect, Run, Seg, make_pdf

from ingestion.models import (
    BBox,
    FileStatus,
    GlyphHealth,
    PageReadError,
    PageSource,
    ReaderTemporaryError,
    ReasonCode,
    SourceFile,
    StepVersion,
    TableCell,
    TextLine,
    UnreadableDocument,
)
from ingestion.readers import pdf as pdf_module
from ingestion.readers.cross_check import cross_check, extract_tokens, normalize_token
from ingestion.readers.pdf import PdfReader

SENTINEL = "SENTINEL-I02"


def _pdf(*texts: str, **page_kw) -> bytes:
    return make_pdf([Page(runs=[Run(72, 700 - 20 * i, 10, t) for i, t in enumerate(texts)],
                          **page_kw)])


def _line(text: str, top: float = 100.0) -> TextLine:
    return TextLine(text=text, bbox=BBox(x0=50, top=top, x1=300, bottom=top + 10))


# --- Task 1: controllo incrociato ---------------------------------------------------------------


def test_token_codici_e_numeri():
    text = "Task 72-00-00-200-801 e 05-10-01, valore 0.25 e 1,5; P/N ABC123"
    assert extract_tokens(text) == ["72-00-00-200-801", "05-10-01", "0.25", "1,5", "ABC123"]
    assert extract_tokens("Remove the cover and inspect") == []


def test_trattino_unicode_normalizzato():
    assert normalize_token("72‐00‐00") == "72-00-00"
    assert extract_tokens("step 72‐00‐00") == ["72‐00‐00"]


def test_accordo_pieno():
    lines = [_line("Task 05-10-01 torque 0.25")]
    r = cross_check(1, lines, lines, [], [])
    assert r.agreement == 1.0
    assert r.tokens_pdfium == 2
    assert r.missing_in_pdfplumber == [] and r.only_in_pdfplumber == [] and r.suspect_tables == []


def test_codice_tolto_da_pdfplumber():
    r = cross_check(3, [_line("Task 05-10-01 torque 0.25")], [_line("Task torque 0.25")], [], [])
    assert r.page_number == 3
    assert r.missing_in_pdfplumber == ["05-10-01"]
    assert r.agreement == 0.5


def test_codice_solo_in_pdfplumber():
    r = cross_check(1, [_line("torque 0.25")], [_line("torque 0.25 9.75")], [], [])
    assert r.only_in_pdfplumber == ["9.75"]
    assert r.missing_in_pdfplumber == []


def test_multiinsieme():
    r = cross_check(1, [_line("05-10-01 then 05-10-01")], [_line("05-10-01")], [], [])
    assert r.missing_in_pdfplumber == ["05-10-01"]
    assert r.agreement == 0.5


def test_tabella_sospetta():
    box = BBox(x0=40, top=90, x1=320, bottom=130)
    lines = [_line("05-10-01 0.25", top=100)]
    cell = TableCell(table_index=0, row=0, col=0, text="0.25", bbox=None)
    assert cross_check(1, lines, lines, [cell], [box]).suspect_tables == [0]
    full = TableCell(table_index=0, row=0, col=1, text="05-10-01", bbox=None)
    assert cross_check(1, lines, lines, [cell, full], [box]).suspect_tables == []


def test_nessun_token():
    r = cross_check(1, [_line("no codes here")], [], [], [])
    assert r.agreement == 1.0 and r.tokens_pdfium == 0


# --- Task 2: apertura ---------------------------------------------------------------------------


_DAMAGED = b"%PDF-1.4\n1 0 obj << /Type /Catalog " + SENTINEL.encode() + b"\n%%EOF\n"
_ENCRYPTED = make_pdf([Page(runs=[Run(72, 700, 10, SENTINEL)])], encrypt=True)


@pytest.mark.parametrize("data", [_DAMAGED, _ENCRYPTED, SENTINEL.encode() * 20],
                         ids=["danneggiato", "cifrato", "non_pdf"])
def test_pdf_illeggibile(data):
    with pytest.raises(UnreadableDocument) as exc:
        PdfReader().open(data)
    assert SENTINEL not in str(exc.value)
    assert exc.value.__cause__ is None and exc.value.__context__ is None


def test_pdf_senza_pagine():
    # PDFium rifiuta un albero delle pagine vuoto: il file è scartato come illeggibile.
    with pytest.raises(UnreadableDocument):
        PdfReader().open(make_pdf([]))


def test_pipeline_rifiuta_pdf_illeggibile(tmp_path):
    report = run(tmp_path, [SourceFile(key=spm_key(), data=_DAMAGED)], reader=PdfReader())
    outcome = report.files[0]
    assert outcome.status is FileStatus.rejected
    assert [r.code for r in outcome.reasons] == [ReasonCode.unreadable_pdf]


def test_sessione_chiude_i_documenti():
    data = _pdf("Task 05-10-01")
    with pytest.raises(RuntimeError):
        with PdfReader().open(data) as session:
            raise RuntimeError("boom")
    assert session.closed
    with PdfReader().open(data) as again:
        assert again.page_count == 1


def test_nome_e_versione():
    reader = PdfReader()
    assert (reader.name, reader.version) == ("pdf_native", "0.1.0")


# --- Task 3: profilo delle pagine e righe -------------------------------------------------------

_CELLS = [["Task", "72-00-00-200-801"], ["Ref", "05-10-01"], ["Torque", "0.25"]]


def _table_page(top_y: float = 700, before: list[Run] | None = None,
                after: list[Run] | None = None, cells: list[list[str]] = _CELLS,
                gap: float = 0.0) -> Page:
    """Tabella a righe disegnate, celle alte 20 pt, colonne a x 72, 222, 372."""
    ys = [top_y - 20 * i for i in range(len(cells) + 1)]
    segs = [Seg(72, y, 372, y) for y in ys] + [Seg(x, ys[-1], x, ys[0]) for x in (72, 222, 372)]
    runs = [Run(76 + 150 * c, ys[r] - 14, 10, text, gap=gap)
            for r, row in enumerate(cells) for c, text in enumerate(row)]
    return Page(runs=(before or []) + runs + (after or []), segs=segs)


def _texts(page_text) -> list[str]:
    return [line.text for line in page_text.lines]


def test_tabella_con_codici():
    note = [Run(72, 600, 10, "Install the part and apply the torque listed above")]
    with PdfReader().open(make_pdf([_table_page(after=note)])) as s:
        (profile,) = s.analyze_pages()
        text = " ".join(_texts(s.read_native(1)))
    assert profile.has_text and profile.ruled_tables == 1
    assert profile.glyph_health is GlyphHealth.ok and profile.rotation == 0
    for token in ("72-00-00-200-801", "05-10-01", "0.25"):
        assert token in text


def test_pagina_letta_come_native():
    with PdfReader().open(_pdf("Task 05-10-01 torque 0.25 " * 3)) as s:
        page = s.read_native(1)
    assert page.source is PageSource.native and page.page_number == 1
    assert page.reader == StepVersion(name="pdf_native", version="0.1.0")
    assert page.model is None and page.prompt_version is None


def test_pagina_solo_immagine(tmp_path):
    data = make_pdf([Page(runs=[Run(72, 700, 10, "Task 05-10-01 torque 0.25 " * 3)]),
                     Page(images=[Img(0, 0, 612, 792)])])
    with PdfReader().open(data) as s:
        profile = s.analyze_pages()[1]
    assert profile.has_text is False and profile.image_cover > 0.9
    assert profile.vector_text is False
    outcome = run(tmp_path, [SourceFile(key=spm_key(), data=data)], reader=PdfReader()).files[0]
    assert outcome.pages_failed == [2]
    assert outcome.status is FileStatus.blocked


@pytest.mark.parametrize(("chars", "has_text"), [(49, False), (50, True)])
def test_soglia_del_testo(chars, has_text):
    with PdfReader().open(_pdf("A" * chars)) as s:
        assert s.analyze_pages()[0].has_text is has_text


@pytest.mark.parametrize(("segs", "image_frac", "vector"),
                         [(99, 0.0, False), (100, 0.0, True), (120, 0.4, True), (120, 0.6, False)])
def test_testo_vettoriale(segs, image_frac, vector):
    lines = [Seg(72 + i * 0.5, 100, 72 + i * 0.5, 400) for i in range(segs)]
    images = [Img(0, 0, 612, 792 * image_frac)] if image_frac else []
    with PdfReader().open(make_pdf([Page(segs=lines, images=images)])) as s:
        (profile,) = s.analyze_pages()
    assert profile.vector_text is vector and profile.has_text is False


def test_rapporto_glifi_rotti():
    assert pdf_module._glyph_ratio("ab\ufffd\x01") == 0.5
    assert pdf_module._glyph_ratio("a\r\nb\t") == 0.0
    assert pdf_module._glyph_ratio("") == 0.0


def _broken_glyphs(good: int, bad: int) -> bytes:
    # Il byte 0x01 non ha glifo in WinAnsi: PDFium lo restituisce come U+0001 (categoria Cc).
    return make_pdf([Page(runs=[Run(72, 700, 4, "A" * good + "\x01" * bad)])])


@pytest.mark.parametrize(("good", "bad", "health"), [(100, 1, GlyphHealth.ok),
                                                     (99, 1, GlyphHealth.degraded),
                                                     (91, 9, GlyphHealth.degraded),
                                                     (90, 10, GlyphHealth.broken)])
def test_glifi_rotti(good, bad, health):
    with PdfReader().open(_broken_glyphs(good, bad)) as s:
        assert s.analyze_pages()[0].glyph_health is health


@pytest.mark.parametrize(("good", "bad"), [(99, 1), (90, 10)])
def test_glifi_rotti_alla_lettura_visiva(tmp_path, good, bad):
    data = _broken_glyphs(good, bad)
    outcome = run(tmp_path, [SourceFile(key=spm_key(), data=data)], reader=PdfReader()).files[0]
    assert outcome.pages_failed == [1]
    assert outcome.status is FileStatus.blocked


def test_pagina_ruotata():
    with PdfReader().open(_pdf("Task 05-10-01 torque 0.25 " * 3, rotate=90)) as s:
        (profile,) = s.analyze_pages()
        page = s.read_native(1)
    assert profile.rotation == 90
    assert "05-10-01" in " ".join(_texts(page))
    for line in page.lines:  # spazio della pagina ruotata: 792 di larghezza, 612 di altezza
        assert 0 <= line.bbox.top < line.bbox.bottom <= 612
        assert 0 <= line.bbox.x0 < line.bbox.x1 <= 792


def test_ordine_di_lettura():
    steps = [Run(72, 760 - 15 * i, 10, f"{i + 1}. Step number {i + 1}") for i in range(3)]
    note = [Run(72, 600, 10, "Note after the table")]
    # Ordine = ordine di PDFium (DI02-1), cioè del flusso del file: qui quello di lettura.
    with PdfReader().open(make_pdf([_table_page(top_y=700, before=steps, after=note)])) as s:
        texts = _texts(s.read_native(1))
    order = [next(i for i, t in enumerate(texts) if key in t)
             for key in ("1. Step", "2. Step", "3. Step", "Task", "Ref", "Torque", "Note after")]
    assert order == sorted(order)


def test_bbox_in_alto_a_sinistra():
    with PdfReader().open(_pdf("Task 05-10-01")) as s:
        (line,) = s.read_native(1).lines
    assert 84 < line.bbox.top < 86 and 91 < line.bbox.bottom < 93
    assert 71 < line.bbox.x0 < 73


def test_eccezione_su_una_pagina(monkeypatch):
    data = make_pdf([Page(runs=[Run(72, 400, 10, f"Page {n} code 05-10-0{n}")]) for n in (1, 2, 3)])
    original = pdf_module.PdfSession._lines

    def failing(self, n):
        if n == 2:
            raise ValueError(SENTINEL)
        return original(self, n)

    monkeypatch.setattr(pdf_module.PdfSession, "_lines", failing)
    with PdfReader().open(data) as s:
        assert s.read_native(1).lines and s.read_native(3).lines
        with pytest.raises(PageReadError) as exc:
            s.read_native(2)
    assert str(exc.value) == "page 2"


# --- Task 4: intestazioni, piè di pagina e celle ------------------------------------------------

_BODY = "Remove the cover, inspect the seal and record the measured value."


def _header_doc(pages: int, header_on: int) -> bytes:
    out = []
    for n in range(1, pages + 1):
        runs = [Run(72, 400, 10, _BODY), Run(72, 20, 8, "Rev 2")]
        if n <= header_on:
            runs.append(Run(72, 770, 8, f"MANUALE ABC0000 Pagina {n}"))
        if n == 1:
            runs.append(Run(72, 380, 10, "MANUALE ABC0000 Pagina 9"))
        out.append(Page(runs=runs))
    return make_pdf(out)


def test_intestazioni_tolte():
    with PdfReader().open(_header_doc(pages=4, header_on=3)) as s:
        profiles = s.analyze_pages()
        first = s.read_native(1)
    assert "MANUALE ABC# Pagina #" in profiles[0].repeated_lines
    assert "Rev #" in profiles[0].repeated_lines
    texts = _texts(first)
    assert "MANUALE ABC0000 Pagina 1" not in texts and "Rev 2" not in texts
    assert "MANUALE ABC0000 Pagina 9" in texts and _BODY in texts
    assert sorted(first.header_footer) == ["MANUALE ABC0000 Pagina 1", "Rev 2"]


def test_due_pagine_niente_intestazioni():
    with PdfReader().open(_header_doc(pages=2, header_on=2)) as s:
        assert s.analyze_pages()[0].repeated_lines == []
        page = s.read_native(1)
    assert "Rev 2" in _texts(page) and page.header_footer == []


def test_meta_delle_pagine_non_basta():
    with PdfReader().open(_header_doc(pages=4, header_on=2)) as s:
        repeated = s.analyze_pages()[0].repeated_lines
    assert "MANUALE ABC# Pagina #" not in repeated and "Rev #" in repeated


def test_fascia_del_15_per_cento():
    # Fondo della riga a 92 pt dall'alto: dentro il 15% (118,8 pt), fuori dal 5% (39,6 pt).
    # La riga a 640 pt ha il fondo a 152 pt: fuori dalla fascia anche se ripetuta.
    pages = [Page(runs=[Run(72, 700, 8, "Engine manual"), Run(72, 640, 8, "Repeated body"),
                        Run(72, 400, 10, _BODY)]) for _ in range(3)]
    with PdfReader().open(make_pdf(pages)) as s:
        page = s.read_native(1)
    assert page.header_footer == ["Engine manual"]
    assert "Repeated body" in _texts(page)


def test_celle_della_tabella():
    with PdfReader().open(make_pdf([_table_page()])) as s:
        cells = s.read_native(1).cells
    assert {(c.table_index, c.row, c.col, c.text) for c in cells} == {
        (0, r, c, text) for r, row in enumerate(_CELLS) for c, text in enumerate(row)}
    assert all(c.bbox is not None for c in cells)


def test_cross_check_dalla_sessione():
    with PdfReader().open(make_pdf([_table_page()])) as s:
        result = s.cross_check(1)
    assert result.page_number == 1 and result.tokens_pdfium == 3
    assert result.agreement == 1.0 and result.suspect_tables == []


def test_cross_check_senza_intestazioni_e_barrato():
    pages = [Page(runs=[Run(72, 770, 8, f"Manual ABC1234 page {n}"),
                        Run(72, 400, 10, "Install part ABC123 with torque 0.25 as listed"),
                        *_struck(72, 300, "WARNING")]) for n in (1, 2, 3)]
    with PdfReader().open(make_pdf(pages)) as s:
        assert s.read_native(1).header_footer == ["Manual ABC1234 page 1"]
        result = s.cross_check(1)
    assert result.only_in_pdfplumber == [] and result.missing_in_pdfplumber == []
    assert result.tokens_pdfium == 2 and result.agreement == 1.0


def test_celle_con_spazi_stretti():
    cells = [["Remove the cover", "Install the seal"]]
    with PdfReader().open(make_pdf([_table_page(cells=cells, gap=1.8)])) as s:
        texts = sorted(c.text for c in s.read_native(1).cells)
    assert texts == ["Install the seal", "Remove the cover"]


# --- Task 5: barrato, evidenziato, testo giustificato -------------------------------------------

_FILLER = Run(72, 400, 10, "This sentence keeps enough native text on the page to read it.")


_HELVETICA = {"W": 944, "A": 667, "R": 722, "N": 722, "I": 278, "G": 778, "O": 778, "L": 556,
              "D": 722}  # millesimi di em


def _box_char(text: str, x0: float, x1: float):
    return pdf_module._Char(text, (x0, 0.0, x1, 10.0))


@pytest.mark.parametrize(("dash_end", "struck"), [(4.0, False), (5.0, True), (6.0, True)])
def test_soglia_del_barrato(dash_end, struck):
    # Lettera larga 10 pt; il trattino ne copre 4, 5 o 6 pt (soglia: almeno metà, DI02-6).
    chars = [_box_char("—", dash_end - 10, dash_end), _box_char("W", 0, 10)]
    assert pdf_module._struck_indexes(chars) == ({0, 1} if struck else set())


@pytest.mark.parametrize(("color", "yellow"), [((0.9, 0.9, 0.85), True), ((1, 1, 0), True),
                                               ((0.89, 1, 0), False), ((0.7, 1, 0.5), False),
                                               ((1, 0.89, 0), False), ((1, 1, 0.86), False),
                                               ((0.95,), False), (None, False)])
def test_soglia_del_giallo(color, yellow):
    assert pdf_module._is_yellow(color) is yellow


def _struck(x: float, y: float, word: str, size: float = 10) -> list[Run]:
    """Ogni lettera con un trattino lungo U+2014 sovrapposto, come nei documenti revisionati;
    le lettere avanzano della loro larghezza Helvetica."""
    runs = []
    for ch in word:
        runs += [Run(x, y, size, "\u2014"), Run(x, y, size, ch)]
        x += _HELVETICA[ch] * size / 1000
    return runs


def test_barrato_fuori_dal_testo():
    runs = [Run(72, 660, 10, "Keep this caution"), *_struck(72, 640, "WARNING"), _FILLER]
    with PdfReader().open(make_pdf([Page(runs=runs)])) as s:
        page = s.read_native(1)
    text = " ".join(_texts(page))
    assert "WARNING" not in text and "\u2014" not in text and "W" not in text
    assert "Keep this caution" in text
    assert [(d.text, d.page_number) for d in page.deleted_text] == [("WARNING", 1)]
    assert page.deleted_text[0].bbox is not None


def test_trattino_normale_resta():
    runs = [Run(72, 640, 10, "A \u2014 B"), Run(72, 620, 10, "pre\u2014fix"), _FILLER]
    with PdfReader().open(make_pdf([Page(runs=runs)])) as s:
        page = s.read_native(1)
    assert "A \u2014 B" in _texts(page) and "pre\u2014fix" in _texts(page)
    assert page.deleted_text == []


def test_evidenziato():
    runs = [Run(72, 600, 10, "Changed step"), Run(72, 560, 10, "Grey box text"), _FILLER]
    rects = [Rect(70, 596, 80, 14, (1, 1, 0.75)), Rect(70, 556, 80, 14, (0.9, 0.9, 0.9))]
    with PdfReader().open(make_pdf([Page(runs=runs, rects=rects)])) as s:
        page = s.read_native(1)
    assert "Changed step" in _texts(page)
    assert [(c.text, c.page_number) for c in page.changed_in_issue] == [("Changed step", 1)]


_GLUED = re.compile(r"[A-Za-z]{20,}")
_JUSTIFIED = "Ifnecessary start the blend of the two compounds and wait for curing"


def test_testo_giustificato():
    # Spazi stretti di 1,8 pt (spec §5.7): pdfplumber con la tolleranza di default (3 pt)
    # incolla le parole; PDFium e pdfplumber a 1,5 pt le tengono separate.
    runs = [Run(72, 700 - 20 * i, 10, _JUSTIFIED, gap=1.8) for i in range(3)]
    data = make_pdf([Page(runs=runs)])
    with pdfplumber.open(io.BytesIO(data)) as pl:
        default = " ".join(w["text"] for w in pl.pages[0].extract_words())
    assert _GLUED.search(default) is not None
    with PdfReader().open(data) as s:
        assert _GLUED.search(" ".join(_texts(s.read_native(1)))) is None
        assert _GLUED.search(" ".join(w.text for w in s._words(1))) is None


@pytest.mark.parametrize(("gap", "words"), [(1.2, 1), (1.8, 4)])
def test_tolleranza_delle_parole(gap, words):
    data = make_pdf([Page(runs=[Run(72, 700, 10, "Remove the cover now", gap=gap)])])
    with PdfReader().open(data) as s:
        assert len(s._words(1)) == words


def test_nessun_testo_nei_messaggi(caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    runs = [Run(72, 600, 10, f"{SENTINEL} code 05-10-01"), _FILLER]
    data = make_pdf([Page(runs=runs, segs=[Seg(70, 590, 300, 590)])])
    with PdfReader().open(data) as s:
        s.analyze_pages()
        s.read_native(1)
        s.cross_check(1)
        monkeypatch.setattr(pdf_module.PdfSession, "_lines",
                            lambda self, n: (_ for _ in ()).throw(ValueError(SENTINEL)))
        with pytest.raises(PageReadError) as exc:
            s.read_native(1)
        with pytest.raises(PageReadError) as cross_exc:
            s.cross_check(1)
    for error in (exc.value, cross_exc.value):
        assert str(error) == "page 1"
        assert error.__cause__ is None and error.__context__ is None
    assert SENTINEL not in caplog.text


# --- Riparazione 2 (review 1) -------------------------------------------------------------------


def test_carattere_fuori_pagina(tmp_path):
    hidden = [Run(700, 300, 10, "HIDDEN 99-99-99"), Run(-200, 300, 10, "LEFT"),
              Run(560, 400, 10, "Edge text running off the page")]
    data = make_pdf([Page(runs=[Run(72, 700, 10, _BODY)]),
                     Page(runs=[Run(72, 700, 10, _BODY), *hidden])])
    with PdfReader().open(data) as s:
        assert [p.page_number for p in s.analyze_pages()] == [1, 2]
        page = s.read_native(2)
    text = " ".join(_texts(page))
    assert "HIDDEN" not in text and "LEFT" not in text and "Edge text" in text
    for line in page.lines:
        assert 0 <= line.bbox.x0 <= line.bbox.x1 <= 612
    outcome = run(tmp_path, [SourceFile(key=spm_key(), data=data)], reader=PdfReader()).files[0]
    assert outcome.status is not FileStatus.failed_bug and outcome.pages_failed == []


def test_profilo_rotto_resta_sulla_pagina(tmp_path, monkeypatch):
    data = make_pdf([Page(runs=[Run(72, 700, 10, f"{_BODY} {n}")]) for n in (1, 2, 3)])
    original = pdf_module.PdfSession._profile

    def failing(self, n):
        if n == 2:
            raise ValueError(SENTINEL)
        return original(self, n)

    monkeypatch.setattr(pdf_module.PdfSession, "_profile", failing)
    with PdfReader().open(data) as s:
        assert [p.page_number for p in s.analyze_pages()] == [1, 3]
    outcome = run(tmp_path, [SourceFile(key=spm_key(), data=data)], reader=PdfReader()).files[0]
    assert outcome.pages_failed == [2]
    assert outcome.status is not FileStatus.failed_bug


@pytest.mark.parametrize("rotate", [90, 180, 270])
def test_pagina_ruotata_stesso_sistema(rotate):
    """Righe PDFium e celle pdfplumber nello spazio della pagina ruotata (Review Focus 2)."""
    page = _table_page(top_y=700, before=[Run(72, 740, 10, _BODY)])
    page.rotate = rotate
    width, height = (792, 612) if rotate in (90, 270) else (612, 792)
    with PdfReader().open(make_pdf([page])) as s:
        text = s.read_native(1)
        check = s.cross_check(1)
    (line,) = [x for x in text.lines if "05-10-01" in x.text or "Ref" in x.text]
    row_cells = [c.bbox for c in text.cells if c.text in ("Ref", "feR", "05-10-01", "10-01-50")]
    assert len(row_cells) == 2 and all(_overlap(line.bbox, box) > 0 for box in row_cells)
    for box in [x.bbox for x in text.lines] + [c.bbox for c in text.cells]:
        assert 0 <= box.x0 <= box.x1 <= width and 0 <= box.top <= box.bottom <= height
    if rotate == 90:
        assert check.only_in_pdfplumber == [] and check.missing_in_pdfplumber == []
        assert check.suspect_tables == []
    # A 180 e 270 il testo sintetico è capovolto rispetto alla pagina e pdfplumber lo legge al
    # contrario: il controllo incrociato lo segnala (direzione sicura), non lo nasconde.


def _overlap(a: BBox, b: BBox) -> float:
    return max(0.0, min(a.x1, b.x1) - max(a.x0, b.x0)) * max(0.0, min(a.bottom, b.bottom)
                                                          - max(a.top, b.top))


def test_fascia_della_pagina_ruotata():
    """Su una pagina ruotata di 90° l'altezza visibile è 612: una riga entro 92 pt dal bordo
    alto visibile sta nella fascia del 15%: prima la riga restava nello spazio non ruotato.
    Il piè di pagina a top 560 è nella fascia bassa solo con l'altezza ruotata (520 contro 673)."""
    pages = []
    for n in (1, 2, 3):
        page = Page(runs=[Run(5, 400, 8, "ABC1234 header"), Run(560, 650, 8, "Page footer"),
                          Run(150, 200, 10, f"{_BODY} {n}")], rotate=90)
        pages.append(page)
    with PdfReader().open(make_pdf(pages)) as s:
        text = s.read_native(1)
    assert sorted(text.header_footer) == ["ABC1234 header", "Page footer"]


def test_pagine_pdfplumber_rilasciate():
    data = make_pdf([_table_page(top_y=700, before=[Run(72, 740, 10, _BODY)])
                     for _ in range(3)])
    with PdfReader().open(data) as s:
        s.analyze_pages()
        for n in (1, 2, 3):
            s.read_native(n)
            s.cross_check(n)
        for page in s._plumber.pages:
            assert not hasattr(page, "_objects") and not hasattr(page, "_layout")
        assert len(s._chars_cache) <= 1


def test_memoria_di_pdfplumber_temporanea(monkeypatch):
    def no_memory(*_a, **_k):
        raise MemoryError(SENTINEL)

    monkeypatch.setattr(pdf_module.pdfplumber, "open", no_memory)
    with pytest.raises(ReaderTemporaryError) as exc:
        PdfReader().open(_pdf(_BODY))
    assert exc.value.__context__ is None and SENTINEL not in str(exc.value)


def test_chiusura_anche_se_pdfplumber_fallisce():
    closed = []

    class _Doc:
        def close(self):
            closed.append("pdfium")

    class _Plumber:
        def close(self):
            raise OSError("boom")

    s = PdfReader().open(_pdf(_BODY))
    s._plumber.close()
    s._doc.close()
    s._doc, s._plumber = _Doc(), _Plumber()
    with pytest.raises(OSError):
        s.close()
    assert closed == ["pdfium"]


def test_barrato_non_comprime_gli_altri_spazi(monkeypatch):
    """PDFium comprime già gli spazi doppi: la regola si prova sulle righe di caratteri."""
    def ch(text: str, marked: bool = False):
        box = None if text.isspace() else (0.0, 0.0, 5.0, 10.0)
        return pdf_module._Char(text, box), marked

    row = [ch("A"), ch(" "), ch(" "), ch("B"), ch(" "), ch("X", True), ch("—", True),
           ch(" "), ch("C")]
    glued = [ch("A"), ch("X", True), ch("—", True), ch(" "), ch("C")]
    monkeypatch.setattr(pdf_module.PdfSession, "_rows", lambda self, n: [row, glued])
    with PdfReader().open(_pdf(_BODY)) as s:
        assert [line.text for line in s._lines(1)] == ["A  B C", "A C"]


def test_barrato_in_mezzo_alla_riga():
    runs = [Run(72, 640, 10, "Torque"), *_struck(110, 640, "OLD"), Run(140, 640, 10, "0.25 Nm"),
            _FILLER]
    with PdfReader().open(make_pdf([Page(runs=runs)])) as s:
        page = s.read_native(1)
    assert "Torque 0.25 Nm" in _texts(page)
    assert [d.text for d in page.deleted_text] == ["OLD"]


# --- ricognizione D-26: confini di parola e pagine con pochi token ------------------------------


def test_codice_con_prefisso_in_una_sola_fonte_non_e_disaccordo():
    r = cross_check(1, [_line("W S5"), _line("W S6")], [_line("WS5"), _line("WS6")], [], [])
    assert r.missing_in_pdfplumber == [] and r.only_in_pdfplumber == []
    assert r.agreement == 1.0


def test_numero_dentro_un_altro_numero_resta_disaccordo():
    r = cross_check(1, [_line("torque 9.75")], [_line("torque 19.75")], [], [])
    assert r.missing_in_pdfplumber == ["9.75"] and r.only_in_pdfplumber == ["19.75"]


def test_codice_spezzato_da_pdfplumber_e_recuperato():
    words = [_line("70-21"), _line("-0"), _line("1-200-801")]
    r = cross_check(1, [_line("SP 70-21-01-200-801")], words, [], [])
    assert r.missing_in_pdfplumber == [] and r.agreement == 1.0


def test_recupero_rispetta_il_multiinsieme():
    r = cross_check(1, [_line("ABC123 ABC123")], [_line("ABC123")], [], [])
    assert r.missing_in_pdfplumber == ["ABC123"]


def test_codice_con_una_cifra_in_piu_resta_disaccordo():
    r = cross_check(1, [_line("WS11")], [_line("WS1")], [], [])
    assert r.missing_in_pdfplumber == ["WS11"]


def test_poche_pagine_di_token_non_sono_significative():
    assert cross_check(1, [_line("N02 0.25")], [], [], []).significant is False
    five = _line("A1 B2 C3 D4 E5")
    assert cross_check(1, [five], [five], [], []).significant is True
    assert cross_check(1, [_line("no codes")], [], [], []).significant is False



# --- Immagini per la lettura visiva -------------------------------------------------------------


def test_png_oltre_il_limite_del_modello_viene_ridotto(monkeypatch):
    from PIL import Image

    data = _pdf(*[f"Riga {i} " * 8 for i in range(30)])
    with pdf_module.PdfSession(data) as session:
        full = session.render_png(1, 200)
        limit = len(full) // 3
        monkeypatch.setattr(pdf_module, "MAX_IMAGE_BYTES", limit)
        small = session.render_png(1, 200)
    assert len(small) <= limit
    with Image.open(io.BytesIO(small)) as image, Image.open(io.BytesIO(full)) as original:
        assert image.format == "PNG" and image.width < original.width


def test_png_sotto_il_limite_resta_invariato(monkeypatch):
    data = _pdf("Riga breve")
    with pdf_module.PdfSession(data) as session:
        before = session.render_png(1, 200)
        monkeypatch.setattr(pdf_module, "MAX_IMAGE_BYTES", len(before))
        assert session.render_png(1, 200) == before

# --- parole spezzate a fine riga (OCR) ------------------------------------------------------


def _lines(*texts: str) -> list:
    from ingestion.models import TextLine

    return [TextLine(text=text, bbox=None) for text in texts]


@pytest.mark.parametrize(("source", "expected"), [
    (("the inspec-", "tion of the part"), ["the inspection", "of the part"]),
    (("clean the sur\u00adface", "x"), ["clean the sur\u00adface", "x"]),
    (("clean the sur\u00ad", "face now"), ["clean the surface", "now"]),
    (("see the bro-", "ken"), ["see the broken"]),
    (("TASK 72-00-", "01-110-001"), ["TASK 72-00-", "01-110-001"]),
    (("GE-", "Aviation"), ["GE-", "Aviation"]),
    (("a list -", "item"), ["a list -", "item"]),
])
def test_broken_words_are_joined_only_between_lowercase_letters(source, expected):
    from ingestion.readers.pdf import join_broken_words

    assert [line.text for line in join_broken_words(_lines(*source))] == expected
