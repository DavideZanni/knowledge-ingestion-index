"""Lettore DOCX (spec I06 §4.1, DI06-6 A). Input ostile: prima dei controlli su archivio e
sull'XML non si usa alcuna libreria di lettura; nessuna entità esterna, nessuna macro eseguita,
nessun accesso a file o rete. I messaggi d'errore non contengono mai il contenuto del file."""

import hashlib
import io
import re
import zipfile
from xml.parsers import expat

from docx import Document
from docx.oxml.ns import qn

from ingestion.models import Contract, ReasonCode, StepVersion

READER = StepVersion(name="docx", version="2")  # 2: testo nei contenitori trasparenti (A3)
_DOCTYPE_RE = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)
_HEADING_STYLE_RE = re.compile(r"(?i)^(heading|titolo|title)\s*\d*$")
_WIDE_MARKS = (b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff")
_RATIO_FLOOR = 100_000  # sotto questa dimensione il rapporto di compressione non si controlla


class DocxLimits(Contract):
    """Tetti provvisori (R-P4)."""

    max_input_bytes: int = 50 * 1024 * 1024
    max_entries: int = 2000
    max_uncompressed_bytes: int = 200 * 1024 * 1024
    max_xml_bytes: int = 30 * 1024 * 1024  # in memoria l'XML occupa molte volte tanto
    max_ratio: int = 200
    max_xml_depth: int = 64


class DocxError(Exception):
    """File non leggibile. `kind` è un'etichetta fissa; il contenuto non entra nel messaggio."""

    reason = ReasonCode.unreadable_document

    def __init__(self, kind: str) -> None:
        super().__init__(f"docx_unreadable:{kind}")
        self.kind = kind


class DocxParagraph(Contract):
    """Paragrafo di un file docx."""

    text: str
    bold: bool
    style: str | None
    num_level: int | None


class DocxTable(Contract):
    """Tabella di un file docx, come righe di celle di testo."""

    rows: list[list[str]]
    level: int
    after_paragraph: int


class DocxFigure(Contract):
    """Immagine incorporata in un file docx."""

    format: str
    size_bytes: int
    sha256: str
    after_paragraph: int


class DocxContent(Contract):
    """Contenuto letto da un file docx: paragrafi, tabelle e figure."""

    paragraphs: list[DocxParagraph]
    tables: list[DocxTable]
    figures: list[DocxFigure]
    headers: list[str]
    footers: list[str]


# --- Controlli sul pacchetto, prima di qualunque lettura ---------------------------------------


def _check_package(data: bytes, limits: DocxLimits) -> None:
    """Un archivio rovinato può dare qualunque errore: per chi chiama è un file illeggibile."""
    try:
        _check_parts(data, limits)
    except DocxError:
        raise
    except Exception:  # noqa: BLE001 - mai il messaggio, che può avere testo del file
        raise DocxError("xml_invalid") from None


def _check_parts(data: bytes, limits: DocxLimits) -> None:
    if len(data) > limits.max_input_bytes:
        raise DocxError("too_large")
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise DocxError("not_zip") from None
    with zf:
        infos = zf.infolist()
        if len(infos) > limits.max_entries:
            raise DocxError("too_many_entries")
        if sum(i.file_size for i in infos) > limits.max_uncompressed_bytes:
            raise DocxError("too_large")
        for info in infos:
            if (info.file_size >= _RATIO_FLOOR
                    and info.file_size > limits.max_ratio * max(info.compress_size, 1)):
                raise DocxError("compression_ratio")
        names = {i.filename for i in infos}
        if "word/document.xml" not in names or "[Content_Types].xml" not in names:
            raise DocxError("not_ooxml")
        parts = [i for i in infos if i.filename.endswith((".xml", ".rels"))]
        if sum(i.file_size for i in parts) > limits.max_xml_bytes:
            raise DocxError("too_large")
        for info in parts:
            part = zf.read(info)
            if part.startswith(_WIDE_MARKS) or part[:2] in {b"<\x00", b"\x00<"}:
                raise DocxError("xml_invalid")  # UTF-16/32: la ricerca di DOCTYPE non vale
            if _DOCTYPE_RE.search(part):
                raise DocxError("external_entity")
            _check_depth(part, limits.max_xml_depth)


def _check_depth(xml: bytes, max_depth: int) -> None:
    """Legge tutto l'XML senza tenerlo in memoria."""
    depth = 0

    def opened(_name: str, _attributes: object) -> None:
        nonlocal depth
        depth += 1
        if depth > max_depth:
            raise DocxError("xml_too_deep")

    def closed(_name: str) -> None:
        nonlocal depth
        depth -= 1

    parser = expat.ParserCreate()
    parser.StartElementHandler, parser.EndElementHandler = opened, closed
    parser.Parse(xml, True)


# --- Lettura ------------------------------------------------------------------------------------


def _flag_on(element) -> bool:
    value = element.get(qn("w:val"))
    return value is None or value.lower() not in {"0", "false", "off"}


# Contenitori trasparenti: il loro contenuto vale come se fosse fuori (controlli contenuto,
# XML personalizzato, inserimenti revisionati, collegamenti, campi semplici, smart tag).
# python-docx non li apre e il testo si perdeva senza segnale (revisione I01-I20, A3).
_WRAPPERS = frozenset(qn(t) for t in ("w:sdt", "w:sdtContent", "w:customXml", "w:ins",
                                      "w:hyperlink", "w:fldSimple", "w:smartTag",
                                      "w:moveTo"))
# Mai testo valido: cancellato o spostato altrove nella revisione; proprietà del controllo.
_SKIPPED = frozenset(qn(t) for t in ("w:del", "w:moveFrom", "w:sdtPr", "w:sdtEndPr",
                                     "w:customXmlPr", "w:pPr", "w:rPr", "w:txbxContent"))
_TEXT_TAGS = {qn("w:t"): None, qn("w:tab"): "\t", qn("w:ptab"): "\t", qn("w:cr"): "\n",
              qn("w:noBreakHyphen"): "-"}  # come Paragraph.text di python-docx 1.2


def _break_text(br) -> str:
    # python-docx: solo l'a capo di riga diventa «\n»; interruzioni di pagina e colonna no.
    return "\n" if br.get(qn("w:type")) in (None, "textWrapping") else ""


def _paragraph_text(el) -> str:
    parts: list[str] = []

    def walk(node) -> None:
        for child in node:
            if child.tag in _SKIPPED:
                continue
            if child.tag == qn("w:br"):
                parts.append(_break_text(child))
                continue
            if child.tag in _TEXT_TAGS:
                replacement = _TEXT_TAGS[child.tag]
                parts.append((child.text or "") if replacement is None else replacement)
                continue
            walk(child)

    walk(el)
    return "".join(parts)


def _children(container, tags: frozenset[str]):
    """Figli con uno dei `tags`, attraversando i contenitori trasparenti in ordine."""
    for child in container:
        if child.tag in tags:
            yield child
        elif child.tag in _WRAPPERS:
            yield from _children(child, tags)


_BLOCKS = frozenset({qn("w:p"), qn("w:tbl")})
_ROWS = frozenset({qn("w:tr")})
_CELLS = frozenset({qn("w:tc")})


def _paragraph(el) -> DocxParagraph:
    text = _paragraph_text(el)
    runs = [r for r in el.iter(qn("w:r"))
            if "".join(t.text or "" for t in r.iter(qn("w:t"))).strip()]
    bold = bool(runs) and all(
        (rpr := r.find(qn("w:rPr"))) is not None
        and (b := rpr.find(qn("w:b"))) is not None and _flag_on(b)
        for r in runs)
    ppr = el.find(qn("w:pPr"))
    style = num_level = None
    if ppr is not None:
        pstyle = ppr.find(qn("w:pStyle"))
        style = pstyle.get(qn("w:val")) if pstyle is not None else None
        numpr = ppr.find(qn("w:numPr"))
        if numpr is not None:
            num_id = numpr.find(qn("w:numId"))
            ilvl = numpr.find(qn("w:ilvl"))
            if num_id is not None and num_id.get(qn("w:val")) != "0":
                num_level = int(ilvl.get(qn("w:val"), "0")) if ilvl is not None else 0
    return DocxParagraph(text=text, bold=bold, style=style, num_level=num_level)


def is_heading_style(style: str | None) -> bool:
    """Dice se il nome di stile è quello di un titolo; riceve lo stile, restituisce True/False."""
    return bool(style and _HEADING_STYLE_RE.match(style))


class _Walker:
    def __init__(self, doc) -> None:
        self.doc = doc
        self.paragraphs: list[DocxParagraph] = []
        self.tables: list[DocxTable] = []
        self.figures: list[DocxFigure] = []

    def body(self) -> None:
        for child in _children(self.doc.element.body, _BLOCKS):
            if child.tag == qn("w:p"):
                self._figures(child)
                self.paragraphs.append(_paragraph(child))
            else:
                self._table(child, 0)

    def _figures(self, element) -> None:
        for blip in element.iter(qn("a:blip")):
            rid = blip.get(qn("r:embed"))
            part = self.doc.part.related_parts.get(rid) if rid else None
            blob = part.blob if part is not None else b""
            fmt = part.partname.ext.lower() if part is not None else "missing"
            self.figures.append(DocxFigure(
                format=fmt, size_bytes=len(blob), sha256=hashlib.sha256(blob).hexdigest(),
                after_paragraph=len(self.paragraphs)))

    def _table(self, tbl, level: int) -> None:
        index = len(self.tables)
        self.tables.append(DocxTable(rows=[], level=level, after_paragraph=len(self.paragraphs)))
        rows: list[list[str]] = []
        nested = []
        for tr in _children(tbl, _ROWS):
            cells = []
            for tc in _children(tr, _CELLS):
                texts = []
                for child in _children(tc, _BLOCKS):
                    if child.tag == qn("w:p"):
                        self._figures(child)
                        texts.append(_paragraph_text(child))
                    else:
                        nested.append(child)
                cells.append("\n".join(t for t in texts if t))
            rows.append(cells)
        self.tables[index] = self.tables[index].model_copy(update={"rows": rows})
        for inner in nested:
            self._table(inner, level + 1)


def _header_footer_texts(doc) -> tuple[list[str], list[str]]:
    headers: list[str] = []
    footers: list[str] = []
    for section in doc.sections:
        for target, part in ((headers, section.header), (footers, section.footer)):
            if part.is_linked_to_previous:  # non crea definizioni nuove
                continue
            text = "\n".join(p.text for p in part.paragraphs if p.text.strip())
            if text and text not in target:
                target.append(text)
    return headers, footers


def read_docx(data: bytes, limits: DocxLimits | None = None) -> DocxContent:
    """Legge un file docx dai suoi byte, rispettando i limiti; restituisce il contenuto."""
    _check_package(data, limits or DocxLimits())
    try:
        doc = Document(io.BytesIO(data))
        walker = _Walker(doc)
        walker.body()
        headers, footers = _header_footer_texts(doc)
    except DocxError:
        raise
    except Exception:  # noqa: BLE001 - ogni difetto del pacchetto diventa un esito, senza contenuto
        raise DocxError("xml_invalid") from None
    return DocxContent(paragraphs=walker.paragraphs, tables=walker.tables,
                       figures=walker.figures, headers=headers, footers=footers)
