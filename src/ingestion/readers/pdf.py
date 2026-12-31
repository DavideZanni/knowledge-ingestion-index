"""Lettore dei PDF digitali (spec I02 §3): PDFium per il testo, pdfplumber per celle e grafica.

Nessun messaggio d'eccezione contiene testo o byte del documento: solo nomi di errore e pagine.
"""

import contextlib
import io
import logging
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass
from typing import TYPE_CHECKING, Self

import pdfplumber
import pypdfium2 as pdfium
from pdfplumber.table import TableSettings, edges_to_intersections, merge_edges
from pdfplumber.utils import filter_edges

if TYPE_CHECKING:
    from PIL import Image

    from ingestion.llm import ModelImage

from ingestion.models import (
    BBox,
    GlyphHealth,
    PageProfile,
    PageReadError,
    PageSource,
    PageText,
    ReaderTemporaryError,
    StepVersion,
    TableCell,
    TextLine,
    TextSpan,
    UnreadableDocument,
    center_inside,
)
from ingestion.readers.cross_check import PageCrossCheck, cross_check
from ingestion.readers.page_layout import INK_SCALE, PageLayout, page_layout
from ingestion.readers.page_views import page_views
from ingestion.readers.upright import LONG_SIDE, turn_of

# pdfminer (sotto pdfplumber) scrive in DEBUG il contenuto delle pagine: mai testo nei log.
for _name in ("pdfminer", "pdfplumber"):
    logging.getLogger(_name).setLevel(logging.WARNING)

logger = logging.getLogger(__name__)

NAME = "pdf_native"
VERSION = "0.1.0"
MIN_TEXT_CHARS = 50          # DI02-2, come operators/repair/pages.py
GLYPH_OK, GLYPH_DEGRADED = 0.01, 0.10   # DI02-3
VECTOR_MIN_OBJECTS = 100     # DI02-4
VECTOR_MAX_IMAGE_COVER = 0.5
TABLE_SETTINGS = {"vertical_strategy": "lines", "horizontal_strategy": "lines"}
MAX_CROSSINGS = 10_000       # una tabella vera non ci arriva: 100 righe per 100 colonne
MAX_LINE_PAIRS = 4_000_000   # oltre, anche contare gli incroci dura troppo
_LINE_BREAKS = ("\r\n", "\n", "\r")
BAND_FRAC = 0.15            # DI02-5
REPEATED_MIN_PAGES = 3
WORD_X_TOLERANCE = 1.5       # parole e testo delle celle (spec §3, RK-21)
STRIKE_CHAR = "—"       # DI02-6
STRIKE_MIN_OVERLAP = 0.5
# Bedrock Converse rifiuta (ValidationException) immagini oltre 3,75 MB: margine sotto il limite.
MAX_IMAGE_BYTES = 3_750_000
STRIKE_WINDOW = 2
LINE_TOL_PT = 2.0            # parole sulla stessa riga per l'evidenziato
_SPACES_RE = re.compile(r"\s+")
_DIGITS_RE = re.compile(r"\d+")
# Word broken at the end of a line (OCR text layers): a lowercase letter and a hyphen, or a
# soft hyphen; the next line must start with a lowercase letter.
_BROKEN_END = re.compile(r"(?:(?<=[^\W\d_])-|\u00ad)$")
_NEXT_WORD = re.compile(r"(\S+)\s*")
# PDFium writes one of these in place of the hyphen that ends a line, and joins the two lines.
_LINE_END_HYPHENS = ("\ufffe", "\x02")


def join_broken_words(lines: list[TextLine]) -> list[TextLine]:
    """«inspec-» + «tion of the part» → «inspection» + «of the part». Only between a
    lowercase letter before the hyphen and a lowercase letter after it, so codes
    («72-00-» + «01») and names in capitals stay as they are. A line left empty disappears."""
    out: list[TextLine] = []
    for line in lines:
        if out and _BROKEN_END.search(out[-1].text):
            previous = out[-1].text
            before = previous[:-1]
            match = _NEXT_WORD.match(line.text)
            if (match is not None and line.text[:1].islower()
                    and (previous.endswith("\u00ad") or before[-1:].islower())):
                out[-1] = out[-1].model_copy(update={"text": before + match.group(1)})
                rest = line.text[match.end():]
                if not rest:
                    continue
                line = line.model_copy(update={"text": rest})
        out.append(line)
    return out


def line_key(text: str) -> str:
    """Chiave delle righe ripetute: spazi compressi, numeri sostituiti da #."""
    return _DIGITS_RE.sub("#", _SPACES_RE.sub(" ", text).strip())


def _glyph_ratio(text: str) -> float:
    """Quota di caratteri rotti (U+FFFD, controllo, uso privato) sui caratteri non spazio."""
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return 0.0
    bad = sum(c == "�" or unicodedata.category(c) in ("Cc", "Co") for c in chars)
    return bad / len(chars)


def _health(ratio: float) -> GlyphHealth:
    if ratio < GLYPH_OK:
        return GlyphHealth.ok
    return GlyphHealth.degraded if ratio < GLYPH_DEGRADED else GlyphHealth.broken


Box = tuple[float, float, float, float]   # x0, top, x1, bottom: leggero, uno per carattere


@dataclass(frozen=True)
class _Char:
    text: str
    box: Box | None   # None per spazi e fine riga generati da PDFium


@dataclass(frozen=True)
class _View:
    """Dallo spazio PDF (y verso l'alto, pagina non ruotata) allo spazio della pagina come si
    vede, ruotata, con origine in alto a sinistra: lo stesso di pdfplumber (Review Focus 2)."""

    left: float
    bottom: float
    width: float    # MediaBox non ruotata
    height: float
    rotation: int

    @classmethod
    def of(cls, page) -> Self:
        left, bottom, right, top = page.get_mediabox()
        return cls(left, bottom, right - left, top - bottom, page.get_rotation() % 360)

    @property
    def size(self) -> tuple[float, float]:
        if self.rotation in (90, 270):
            return self.height, self.width
        return self.width, self.height

    def box(self, x0: float, y0: float, x1: float, y1: float) -> Box | None:
        """Riquadro tagliato alla pagina; None se il carattere è tutto fuori (non visibile)."""
        xa, xb = sorted((x0 - self.left, x1 - self.left))
        ya, yb = sorted((y0 - self.bottom, y1 - self.bottom))
        w, h = self.width, self.height
        if self.rotation == 90:
            u0, u1, top, bottom = ya, yb, xa, xb
        elif self.rotation == 180:
            u0, u1, top, bottom = w - xb, w - xa, ya, yb
        elif self.rotation == 270:
            u0, u1, top, bottom = h - yb, h - ya, w - xb, w - xa
        else:
            u0, u1, top, bottom = xa, xb, h - yb, h - ya
        view_w, view_h = self.size
        u0, u1 = max(0.0, u0), min(view_w, u1)
        top, bottom = max(0.0, top), min(view_h, bottom)
        if u0 > u1 or top > bottom:
            return None
        return u0, top, u1, bottom


@dataclass(frozen=True)
class _PlumberRead:
    """Quello che serve di pdfplumber per leggere una pagina, calcolato una volta sola."""

    cells: list[TableCell]
    table_boxes: list[BBox]
    words: list[TextLine] | None  # solo se c'è del giallo: servono a poche pagine
    yellow: list[BBox]


@dataclass(frozen=True)
class _PlumberPage:
    """Una passata sola di pdfplumber: i numeri del profilo e la lettura. `read` è None se la
    lettura non è riuscita: il profilo vale lo stesso e il guasto esce da `read_native`."""

    image_cover: float
    vectors: int
    tables: int
    read: _PlumberRead | None


class PdfSession:
    """Sessione di lettura di un PDF aperto dai suoi byte."""

    def __init__(self, data: bytes):
        self.closed = False
        self._step = StepVersion(name=NAME, version=VERSION)
        # Errori sollevati fuori dai blocchi except: né __cause__ né __context__ portano
        # l'eccezione originale, che può contenere byte del file.
        error: Exception | None = None
        try:
            self._doc = pdfium.PdfDocument(data)
        except pdfium.PdfiumError:
            error = UnreadableDocument("unreadable_pdf")
        except (MemoryError, OSError):
            error = ReaderTemporaryError("reader_unavailable")
        if error is not None:
            raise error
        try:
            self._plumber = pdfplumber.open(io.BytesIO(data))
        except MemoryError:
            error = ReaderTemporaryError("reader_unavailable")
        except Exception:  # noqa: BLE001 - PDFium opened it, pdfplumber cannot: still unreadable
            error = UnreadableDocument("unreadable_pdf")
        if error is not None:
            self._doc.close()
            raise error
        self.page_count = len(self._doc)
        # I caratteri di una pagina sola: sono tanti. Righe e celle, che poi finiscono comunque
        # nel risultato, restano per tutto il documento: ogni pagina si analizza una volta.
        self._chars_cache: dict[int, list[_Char]] = {}
        self._rows_cache: dict[int, list[list[tuple[_Char, bool]]]] = {}
        self._lines_cache: dict[int, list[TextLine]] = {}
        self._deleted_cache: dict[int, list[TextSpan]] = {}
        self._glyphs_cache: dict[int, tuple[bool, float]] = {}
        self._plumber_cache: dict[int, _PlumberPage] = {}
        self._repeated: frozenset[str] | None = None
        self._turns: dict[int, int] = {}

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        """Chiude la sessione e libera il PDF; si può chiamare più volte."""
        if not self.closed:
            self.closed = True
            try:
                self._plumber.close()
            finally:
                self._doc.close()

    # --- PDFium ---------------------------------------------------------------------------------

    def _chars(self, n: int) -> list[_Char]:
        """Caratteri della pagina nell'ordine di PDFium, nello spazio della pagina ruotata.
        I caratteri tutti fuori dalla pagina non si vedono e vengono scartati."""
        chars = self._chars_cache.get(n)
        if chars is None:
            page = self._doc[n - 1]
            view = _View.of(page)
            textpage = page.get_textpage()
            try:
                chars = []
                i = 0
                for ch in textpage.get_text_range():
                    position, i = i, i + (2 if ord(ch) > 0xFFFF else 1)  # «𝐴» vale due posti
                    if ch.isspace():
                        chars.append(_Char(ch, None))
                        continue
                    box = view.box(*textpage.get_charbox(position))
                    if box is not None:
                        chars.append(_Char(ch, box))
            finally:
                textpage.close()
            chars = _restore_hyphens(chars)
            self._chars_cache = {n: chars}
        return chars

    def _rows(self, n: int) -> list[list[tuple[_Char, bool]]]:
        """Caratteri divisi ai fine riga di PDFium, ciascuno con il segno «barrato» (DI02-6)."""
        if n not in self._rows_cache:
            self._rows_cache = {n: _split_rows(self._chars(n))}
        return self._rows_cache[n]

    def _read_layer(self, n: int) -> None:
        """Il livello testo della pagina, una volta sola: righe, barrato e salute dei glifi."""
        text = "".join(c.text for c in self._chars(n))
        lines, deleted = self._make_lines(n), self._make_deleted(n)
        self._glyphs_cache[n] = (sum(not c.isspace() for c in text) >= MIN_TEXT_CHARS,
                                 _glyph_ratio(text))
        self._lines_cache[n], self._deleted_cache[n] = lines, deleted

    def _lines(self, n: int) -> list[TextLine]:
        if n not in self._lines_cache:
            self._read_layer(n)
        return self._lines_cache[n]

    def _deleted(self, n: int) -> list[TextSpan]:
        if n not in self._deleted_cache:
            self._read_layer(n)
        return self._deleted_cache[n]

    def _make_lines(self, n: int) -> list[TextLine]:
        lines = []
        for row in self._rows(n):
            kept: list[_Char] = []
            dropped = False
            for c, marked in row:
                if marked:
                    dropped = True
                    continue
                if c.text.isspace() and dropped and kept and kept[-1].text.isspace():
                    continue   # solo lo spazio doppio lasciato dalla parola barrata
                if not c.text.isspace():
                    dropped = False
                kept.append(c)
            line = _make_line(kept)
            if line is not None:
                lines.append(line)
        return lines

    def _make_deleted(self, n: int) -> list[TextSpan]:
        spans = []
        for row in self._rows(n):
            current: list[_Char] = []
            for c, marked in [*row, (_Char(".", None), False)]:  # sentinel closes the last span
                if marked and c.text != STRIKE_CHAR:
                    current.append(c)
                elif c.text.isspace() and current:
                    current.append(c)
                elif not marked:
                    line = _make_line(current)
                    if line is not None:
                        spans.append(TextSpan(text=line.text, page_number=n, bbox=line.bbox))
                    current = []
        return spans

    def _height(self, n: int) -> float:
        """Altezza della pagina come si vede (ruotata)."""
        return _View.of(self._doc[n - 1]).size[1]

    def _in_band(self, line: TextLine, n: int) -> bool:
        h = self._height(n)
        return line.bbox is not None and (line.bbox.bottom <= BAND_FRAC * h
                                          or line.bbox.top >= (1 - BAND_FRAC) * h)

    def _repeated_keys(self) -> frozenset[str]:
        """Righe delle fasce alta e bassa ripetute su più della metà delle pagine (DI02-5)."""
        if self._repeated is None:
            counts: Counter[str] = Counter()
            if self.page_count >= REPEATED_MIN_PAGES:
                for n in range(1, self.page_count + 1):
                    try:
                        lines = self._lines(n)
                    except Exception:  # noqa: BLE001 - a broken page must not break the others
                        continue
                    counts.update({line_key(x.text) for x in lines if self._in_band(x, n)})
            self._repeated = frozenset(k for k, c in counts.items() if c > self.page_count / 2)
        return self._repeated

    # --- pdfplumber -----------------------------------------------------------------------------

    @contextlib.contextmanager
    def _plumber_page(self, n: int):
        """Pagina pdfplumber rilasciata dopo l'uso: altrimenti tiene tutti i suoi oggetti."""
        page = self._plumber.pages[n - 1]
        try:
            yield page
        finally:
            page.close()

    def _plumbed(self, n: int) -> _PlumberPage:
        found = self._plumber_cache.get(n)
        if found is None:
            with self._plumber_page(n) as page:
                vectors = len(page.lines) + len(page.curves) + len(page.rects)
                tables: list = []
                read = None
                try:
                    tables = _find_tables(page, n) if vectors else []
                    read = _read_page(page, tables)
                except Exception as exc:  # noqa: BLE001 - il profilo serve anche senza lettura
                    logger.warning("page %d: tables not read error_type=%s", n, type(exc).__name__)
                found = _PlumberPage(_image_cover(page), vectors, len(tables), read)
            self._plumber_cache[n] = found
        return found

    def _plumber_read(self, n: int) -> _PlumberRead:
        read = self._plumbed(n).read
        if read is None:
            raise PageReadError(f"page {n}")
        return read

    def _flow_words(self, n: int, excluded: list[BBox]) -> list[TextLine]:
        with self._plumber_page(n) as page:
            flow = page.extract_words(x_tolerance=WORD_X_TOLERANCE, use_text_flow=True)
        words = [TextLine(text=w["text"], bbox=_bbox((w["x0"], w["top"], w["x1"], w["bottom"])))
                 for w in flow]
        return [w for w in words if not any(center_inside(w.bbox, box) for box in excluded)]

    def _cells(self, n: int) -> tuple[list[TableCell], list[BBox]]:
        read = self._plumber_read(n)
        return read.cells, read.table_boxes

    def _words(self, n: int) -> list[TextLine]:
        words = self._plumber_read(n).words
        if words is None:
            with self._plumber_page(n) as page:
                words = _page_words(page)
        return words

    def _changed(self, n: int) -> list[TextSpan]:
        """Parole con il centro in un rettangolo pieno giallo, unite per riga (DI02-7)."""
        read = self._plumber_read(n)
        if not read.yellow or read.words is None:
            return []
        spans: list[TextSpan] = []
        group: list[tuple[TextLine, BBox]] = []
        for word in [*read.words, None]:  # None closes the last group
            box = word.bbox if word is not None else None
            hit = box is not None and any(center_inside(box, b) for b in read.yellow)
            same_row = (hit and bool(group) and box is not None
                        and abs(box.top - group[-1][1].top) <= LINE_TOL_PT)
            if group and not same_row:
                spans.append(TextSpan(text=" ".join(w.text for w, _ in group), page_number=n,
                                      bbox=_union([b for _, b in group])))
                group = []
            if hit and word is not None and box is not None:
                group.append((word, box))
        return spans

    # --- interfaccia ReaderSession --------------------------------------------------------------

    def analyze_pages(self) -> list[PageProfile]:
        """Una pagina il cui profilo fallisce resta fuori dall'elenco: la pipeline la segna
        page_missing e le altre pagine si leggono comunque."""
        profiles = []
        for n in range(1, self.page_count + 1):
            try:
                profiles.append(self._profile(n))
            except Exception as exc:  # noqa: BLE001 - una pagina rotta non ferma le altre
                logger.warning("page %d: not analysed error_type=%s", n, type(exc).__name__)
        return profiles

    def _profile(self, n: int) -> PageProfile:
        self._lines(n)
        has_text, glyph_ratio = self._glyphs_cache[n]
        plumbed = self._plumbed(n)
        cover, vectors = plumbed.image_cover, plumbed.vectors
        return PageProfile(
            page_number=n,
            has_text=has_text,
            glyph_health=_health(glyph_ratio),
            image_cover=cover,
            vector_text=(not has_text and cover < VECTOR_MAX_IMAGE_COVER
                         and vectors >= VECTOR_MIN_OBJECTS),
            ruled_tables=plumbed.tables,
            rotation=self._doc[n - 1].get_rotation() % 360,
            repeated_lines=sorted(self._repeated_keys()),
        )

    def _split(self, n: int) -> tuple[list[TextLine], list[TextLine]]:
        """Righe del corpo e righe d'intestazione o piè di pagina (DI02-5)."""
        repeated = self._repeated_keys()
        body, header_footer = [], []
        for line in self._lines(n):
            if self._in_band(line, n) and line_key(line.text) in repeated:
                header_footer.append(line)
            else:
                body.append(line)
        return body, header_footer

    def _page_text(self, n: int) -> PageText:
        body, header_footer = self._split(n)
        body = join_broken_words(body)
        cells, _boxes = self._cells(n)
        return PageText(page_number=n, source=PageSource.native, reader=self._step,
                        lines=body, cells=cells,
                        header_footer=[line.text for line in header_footer],
                        deleted_text=self._deleted(n), changed_in_issue=self._changed(n))

    def _page_cross_check(self, n: int) -> PageCrossCheck:
        """Stesse aree da entrambe le parti: le parole pdfplumber su intestazioni, piè di pagina
        e barrato sono tolte come le righe PDFium corrispondenti."""
        body, header_footer = self._split(n)
        excluded = ([line.bbox for line in header_footer if line.bbox is not None]
                    + [d.bbox for d in self._deleted(n) if d.bbox is not None])
        words = [w for w in self._words(n)
                 if not any(center_inside(w.bbox, box) for box in excluded)]
        cells, boxes = self._cells(n)
        return cross_check(n, body, words, cells, boxes, self._flow_words(n, excluded))

    # Un guasto della pagina diventa PageReadError("page N"), sollevata fuori dal blocco che
    # sopprime l'errore originale: nessun testo in messaggio, __cause__ o __context__.

    def read_native(self, page_number: int) -> PageText:
        """Legge il testo nativo di una pagina; riceve il numero pagina, restituisce il testo."""
        with contextlib.suppress(Exception):
            return self._page_text(page_number)
        raise PageReadError(f"page {page_number}")

    def cross_check(self, page_number: int) -> PageCrossCheck:
        """Confronta il testo di una pagina con la sua resa; restituisce l'esito."""
        with contextlib.suppress(Exception):
            return self._page_cross_check(page_number)
        raise PageReadError(f"page {page_number}")

    def layout(self, page_number: int) -> PageLayout:
        """Com'è fatta la pagina: i disegni, e se il testo del PDF basta senza il modello."""
        with contextlib.suppress(Exception), self._plumber_page(page_number) as page:
            vectors = page.lines or page.curves or page.rects
            printed = self._doc[page_number - 1].render(scale=INK_SCALE).to_pil()
            return page_layout(page, _find_tables(page, page_number) if vectors else [], printed)
        raise PageReadError(f"page {page_number}")

    def _turn(self, page_number: int) -> int:
        """Di quanti gradi girare la pagina per leggerla dritta; si calcola una volta sola. Una
        pagina con il suo testo e senza una scansione sotto è già dritta."""
        if page_number not in self._turns:
            page, turn = self._doc[page_number - 1], 0
            with contextlib.suppress(Exception):
                profile = self._profile(page_number)
                if profile.has_text and profile.image_cover < VECTOR_MAX_IMAGE_COVER:
                    self._turns[page_number] = 0
                    return 0
                small = page.render(scale=LONG_SIDE / max(page.get_size())).to_pil()
                turn = turn_of(small)
            self._turns[page_number] = turn
            if turn:
                logger.info("page=%d turned degrees=%d", page_number, turn)
        return self._turns[page_number]

    def render_views(self, page_number: int, zone: BBox | None = None) -> "list[ModelImage]":
        """La pagina, o una sua zona, intera e poi in riquadri ingranditi, per i disegni."""
        with contextlib.suppress(Exception):
            page = self._doc[page_number - 1]
            if page.get_cropbox() != page.get_mediabox():
                zone = None  # il foglio disegnato è tagliato: la zona sarebbe spostata
            return page_views(page.get_size(),
                              lambda scale: page.render(scale=scale).to_pil().convert("RGB"),
                              zone, self._turn(page_number))
        raise PageReadError(f"page {page_number}")

    def render_png(self, page_number: int, dpi: int, max_side_px: int = 4000) -> bytes:
        """PNG della pagina per la lettura visiva; il lato lungo non supera `max_side_px` e i byte
        non superano MAX_IMAGE_BYTES."""
        error: Exception | None = None
        try:
            page = self._doc[page_number - 1]
            width, height = page.get_size()
            scale = min(dpi / 72, max_side_px / max(width, height))
            image = page.render(scale=scale).to_pil().convert("RGB")
            image = image.rotate(self._turn(page_number), expand=True)
            png = _png_bytes(image)
            while len(png) > MAX_IMAGE_BYTES:
                # Scansioni rumorose: si riduce il lato finché il PNG sta nel limite del modello.
                factor = max(0.5, min(0.9, (MAX_IMAGE_BYTES / len(png)) ** 0.5))
                image = image.resize((max(1, round(image.width * factor)),
                                      max(1, round(image.height * factor))))
                png = _png_bytes(image)
            return png
        except Exception:  # noqa: BLE001 - mai byte o testo del file nel messaggio
            error = PageReadError(f"page {page_number}")
        raise error


def _png_bytes(image: "Image.Image") -> bytes:
    buffer = io.BytesIO()
    without_colours(image).save(buffer, format="PNG", compress_level=3)
    return buffer.getvalue()


def without_colours(image: "Image.Image") -> "Image.Image":
    """La stessa immagine con un canale solo se è già tutta in grigio: ogni punto è uguale, ma il
    file è più piccolo e si scrive molto prima."""
    from PIL import ImageChops

    if image.mode != "RGB":
        return image
    red, green, blue = image.split()
    same = ImageChops.difference(red, green).getbbox() is None and ImageChops.difference(
        green, blue).getbbox() is None
    return red if same else image


def _restore_hyphens(chars: list[_Char]) -> list[_Char]:
    """Trattino di fine riga che PDFium sostituisce con un segno suo. Tra due minuscole è una parola
    spezzata e il segno si toglie («inspec» + «tion»); altrimenti torna trattino («X9-A-11»)."""
    out: list[_Char] = []
    for i, c in enumerate(chars):
        if c.text not in _LINE_END_HYPHENS:
            out.append(c)
            continue
        following = chars[i + 1].text if i + 1 < len(chars) else ""
        if not (out and out[-1].text.islower() and following.islower()):
            out.append(_Char("-", c.box))
    return out


def _split_rows(chars: list[_Char]) -> list[list[tuple[_Char, bool]]]:
    struck = _struck_indexes(chars)
    text = "".join(c.text for c in chars)
    rows: list[list[tuple[_Char, bool]]] = []
    current: list[tuple[_Char, bool]] = []
    i = 0
    while i <= len(chars):
        brk = next((b for b in _LINE_BREAKS if text.startswith(b, i)), None)
        if i == len(chars) or brk:
            rows.append(current)
            current = []
            i += len(brk) if brk else 1
            continue
        current.append((chars[i], i in struck))
        i += 1
    return rows


def _struck_indexes(chars: list[_Char]) -> set[int]:
    """Indici delle lettere coperte per almeno metà larghezza da un trattino U+2014 vicino
    (entro STRIKE_WINDOW caratteri) e di quei trattini (DI02-6). La finestra serve perché
    PDFium scarta un trattino quasi sovrapposto al precedente (lo tratta come grassetto)."""
    out: set[int] = set()
    if not any(c.text == STRIKE_CHAR for c in chars):
        return out
    for j, letter in enumerate(chars):
        if not letter.text.isalpha() or letter.box is None:
            continue
        lx0, _top, lx1, _bottom = letter.box
        width = lx1 - lx0
        for i in range(max(0, j - STRIKE_WINDOW), min(len(chars), j + STRIKE_WINDOW + 1)):
            dash = chars[i]
            if dash.text != STRIKE_CHAR or dash.box is None or width <= 0:
                continue
            overlap = min(dash.box[2], lx1) - max(dash.box[0], lx0)
            if overlap >= STRIKE_MIN_OVERLAP * width:
                out.update((i, j))
    return out


def _make_line(chars: list[_Char]) -> TextLine | None:
    text = "".join(c.text for c in chars).strip()
    boxes = [c.box for c in chars if c.box is not None]
    if not text or not boxes:
        return None
    return TextLine(text=text, bbox=BBox(x0=min(b[0] for b in boxes),
                                         top=min(b[1] for b in boxes),
                                         x1=max(b[2] for b in boxes),
                                         bottom=max(b[3] for b in boxes)))


def _union(boxes: list[BBox]) -> BBox:
    return BBox(x0=min(b.x0 for b in boxes), top=min(b.top for b in boxes),
                x1=max(b.x1 for b in boxes), bottom=max(b.bottom for b in boxes))


def _rotated_char_dir(page, box: Box) -> str:
    """Verso di lettura dei caratteri ruotati di una tabella. pdfplumber li legge dall'alto in
    basso: il testo ruotato in senso antiorario (matrice b > 0) si legge dal basso in alto e
    senza questa scelta esce rovesciato («morF» per «From»)."""
    x0, top, x1, bottom = box
    turns = [1 if c["matrix"][1] > 0 else -1 for c in page.chars
             if not c.get("upright", True) and x0 <= c["x0"] <= x1 and top <= c["top"] <= bottom]
    return "btt" if sum(turns) > 0 else "ttb"


def _crossings(page) -> int:
    """Quanti incroci tra le linee vede davvero pdfplumber, che prima unisce i pezzi della stessa
    linea e lascia fuori i trattini di loghi, tratteggi e quote. Le linee oblique non contano: non
    fanno tabelle, e `merge_edges` non le accetta."""
    settings = TableSettings.resolve(TABLE_SETTINGS)
    straight = [edge for way in ("v", "h") for edge in filter_edges(
        page.edges, way, min_length=settings.edge_min_length_prefilter)]
    lines = merge_edges(
        straight,
        settings.snap_x_tolerance, settings.snap_y_tolerance,
        settings.join_x_tolerance, settings.join_y_tolerance)
    lines = filter_edges(lines, min_length=settings.edge_min_length)
    down = sum(line["orientation"] == "v" for line in lines)
    if down * (len(lines) - down) > MAX_LINE_PAIRS:
        return MAX_CROSSINGS + 1
    return len(edges_to_intersections(lines))


def _find_tables(page, n: int) -> list:
    """Le tabelle con le linee. Un disegno pieno di linee non ne ha e cercarle può durare minuti:
    oltre MAX_CROSSINGS incroci la pagina resta con il solo testo."""
    crossings = _crossings(page)
    if crossings > MAX_CROSSINGS:
        logger.warning("page %d: too many lines (over %d crossings), tables not searched", n,
                       MAX_CROSSINGS)
        return []
    return page.find_tables(TABLE_SETTINGS)


def _read_page(page, tables: list) -> _PlumberRead:
    cells, boxes = _cells(page, tables)
    yellow = [_bbox((r["x0"], r["top"], r["x1"], r["bottom"])) for r in page.rects
              if r.get("fill") and _is_yellow(r.get("non_stroking_color"))]
    return _PlumberRead(cells, boxes, _page_words(page) if yellow else None, yellow)


def _page_words(page) -> list[TextLine]:
    return [TextLine(text=w["text"], bbox=_bbox((w["x0"], w["top"], w["x1"], w["bottom"])))
            for w in page.extract_words(x_tolerance=WORD_X_TOLERANCE)]


def _cells(page, tables: list) -> tuple[list[TableCell], list[BBox]]:
    cells, boxes = [], []
    for t_index, table in enumerate(tables):
        boxes.append(_bbox(table.bbox))
        # La tolleranza va passata a extract: quella delle impostazioni non arriva al testo.
        texts_by_row = table.extract(x_tolerance=WORD_X_TOLERANCE,
                                     char_dir_rotated=_rotated_char_dir(page, table.bbox))
        for r, (row, texts) in enumerate(zip(table.rows, texts_by_row, strict=True)):
            for c, (cell, text) in enumerate(zip(row.cells, texts, strict=True)):
                if cell is not None and text and text.strip():
                    cells.append(TableCell(table_index=t_index, row=r, col=c,
                                           text=text.strip(), bbox=_bbox(cell)))
    return cells, boxes


def _is_yellow(color) -> bool:
    """Rosso e verde ≥ 0,9, blu ≤ 0,85 (DI02-7); solo colori RGB."""
    if not isinstance(color, (tuple, list)) or len(color) != 3:
        return False
    red, green, blue = (float(v) for v in color)
    return red >= 0.9 and green >= 0.9 and blue <= 0.85


def _bbox(box) -> BBox:
    x0, top, x1, bottom = (float(v) for v in box)
    return BBox(x0=min(x0, x1), top=min(top, bottom), x1=max(x0, x1), bottom=max(top, bottom))


def _image_cover(pl_page) -> float:
    w, h = float(pl_page.width), float(pl_page.height)
    area = 0.0
    for im in pl_page.images:
        dx = min(w, float(im["x1"])) - max(0.0, float(im["x0"]))
        dy = min(h, float(im["bottom"])) - max(0.0, float(im["top"]))
        area += max(0.0, dx) * max(0.0, dy)
    return min(1.0, area / (w * h)) if w and h else 0.0


class PdfReader:
    """Lettore di PDF che usa il testo nativo delle pagine."""

    name = NAME
    version = VERSION

    def open(self, data: bytes) -> PdfSession:
        """Apre un PDF dai suoi byte; restituisce la sessione di lettura."""
        return PdfSession(data)
