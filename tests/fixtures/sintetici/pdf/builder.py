"""Scrittore minimo di PDF sintetici per i test di I02 (spec I02 §4). Nessuna libreria esterna."""

import zlib
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Run:
    """Testo Helvetica dalla linea di base (x, y). Con `gap` > 0 le parole sono posate senza
    il carattere spazio, a `gap` punti l'una dall'altra (testo giustificato)."""

    x: float
    y: float
    size: float
    text: str
    gap: float = 0.0


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float
    fill: tuple[float, float, float]


@dataclass(frozen=True)
class Seg:
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass(frozen=True)
class Img:
    x: float
    y: float
    w: float
    h: float


@dataclass
class Page:
    runs: list[Run] = field(default_factory=list)
    rects: list[Rect] = field(default_factory=list)
    segs: list[Seg] = field(default_factory=list)
    images: list[Img] = field(default_factory=list)
    rotate: int = 0
    width: float = 612
    height: float = 792


def _esc(text: str) -> bytes:
    raw = text.encode("cp1252")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _show(run: Run) -> bytes:
    if run.gap <= 0:
        return b"(" + _esc(run.text) + b") Tj"
    shift = f" {-run.gap * 1000 / run.size:.1f} ".encode()
    return b"[" + shift.join(b"(" + _esc(w) + b")" for w in run.text.split(" ")) + b"] TJ"


def _content(page: Page) -> bytes:
    out = []
    for r in page.rects:
        red, green, blue = r.fill
        out.append(f"q {red} {green} {blue} rg {r.x} {r.y} {r.w} {r.h} re f Q".encode())
    for i, im in enumerate(page.images):
        out.append(f"q {im.w} 0 0 {im.h} {im.x} {im.y} cm /Im{i} Do Q".encode())
    for s in page.segs:
        out.append(f"0.5 w {s.x0} {s.y0} m {s.x1} {s.y1} l S".encode())
    for r in page.runs:
        out.append(f"BT /F1 {r.size} Tf 0 0 0 rg {r.x} {r.y} Td ".encode() + _show(r) + b" ET")
    return b"\n".join(out)


def _image() -> bytes:
    data = zlib.compress(bytes((200, 30, 30)) * 64)
    return (b"<< /Type /XObject /Subtype /Image /Width 8 /Height 8 /ColorSpace /DeviceRGB "
            b"/BitsPerComponent 8 /Filter /FlateDecode /Length " + str(len(data)).encode()
            + b" >>\nstream\n" + data + b"\nendstream")


def make_pdf(pages: list[Page], encrypt: bool = False) -> bytes:
    """PDF 1.4 valido; con `encrypt` ha un gestore Standard con password utente non vuota."""
    objs: list[bytes] = []

    def add(body: bytes) -> int:
        objs.append(body)
        return len(objs)

    catalog, pages_id = add(b""), add(b"")
    font = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica "
               b"/Encoding /WinAnsiEncoding >>")
    kids = []
    for page in pages:
        xobjs = " ".join(f"/Im{i} {add(_image())} 0 R" for i in range(len(page.images)))
        content = _content(page)
        cid = add(f"<< /Length {len(content)} >>\nstream\n".encode() + content + b"\nendstream")
        res = f"<< /Font << /F1 {font} 0 R >> /XObject << {xobjs} >> >>"
        kids.append(add(f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {page.width} "
                        f"{page.height}] /Rotate {page.rotate} /Resources {res} "
                        f"/Contents {cid} 0 R >>".encode()))
    objs[catalog - 1] = f"<< /Type /Catalog /Pages {pages_id} 0 R >>".encode()
    refs = " ".join(f"{k} 0 R" for k in kids)
    objs[pages_id - 1] = f"<< /Type /Pages /Kids [{refs}] /Count {len(kids)} >>".encode()
    extra = ""
    if encrypt:
        enc = add(b"<< /Filter /Standard /V 1 /R 2 /O <" + b"41" * 32 + b"> /U <"
                  + b"42" * 32 + b"> /P -4 >>")
        extra = f" /Encrypt {enc} 0 R /ID [<{'43' * 16}> <{'43' * 16}>]"

    buf = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for n, body in enumerate(objs, start=1):
        offsets.append(len(buf))
        buf += f"{n} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(buf)
    buf += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        buf += f"{off:010d} 00000 n \n".encode()
    buf += (f"trailer\n<< /Size {len(objs) + 1} /Root {catalog} 0 R{extra} >>\n"
            f"startxref\n{xref}\n").encode() + b"%%EOF\n"
    return bytes(buf)
