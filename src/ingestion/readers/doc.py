"""Lettore offline del testo Word binario .doc (CFB + CLX, senza conversioni esterne)."""

import struct

from pydantic import Field

from ingestion.models import REASONS, Contract, FileStatus, ReasonCode, StepVersion

OLE_MAGIC = bytes.fromhex("D0CF11E0A1B11AE1")
READER = StepVersion(name="doc", version="2")

_FREE = 0xFFFFFFFF
_END = 0xFFFFFFFE
_MAX_INPUT_BYTES = 50 * 1024 * 1024
_MAX_SECTORS = _MAX_INPUT_BYTES // 512
_CLX_PAIR_INDEX = 33


class LegacyDoc(Contract):
    """Risultato della lettura di un file .doc: stato e testo estratto."""

    status: FileStatus
    reason: ReasonCode | None
    action: str | None
    size_bytes: int
    paragraphs: list[str] = Field(default_factory=list, repr=False)
    incomplete: bool = False


class _DocParseError(Exception):
    pass


def _unreadable(size: int) -> LegacyDoc:
    info = REASONS[ReasonCode.unreadable_document]
    return LegacyDoc(status=info.status or FileStatus.rejected,
                     reason=ReasonCode.unreadable_document, action=info.action,
                     size_bytes=size)


def _u16(data: bytes, offset: int) -> int:
    try:
        return struct.unpack_from("<H", data, offset)[0]
    except struct.error:
        raise _DocParseError from None


def _u32(data: bytes, offset: int) -> int:
    try:
        return struct.unpack_from("<I", data, offset)[0]
    except struct.error:
        raise _DocParseError from None


def _u64(data: bytes, offset: int) -> int:
    try:
        return struct.unpack_from("<Q", data, offset)[0]
    except struct.error:
        raise _DocParseError from None


class _CompoundFile:
    def __init__(self, data: bytes) -> None:
        if len(data) > _MAX_INPUT_BYTES or len(data) < 512 or data[:8] != OLE_MAGIC:
            raise _DocParseError
        self.data = data
        major = _u16(data, 26)
        if _u16(data, 28) != 0xFFFE or major not in (3, 4):
            raise _DocParseError
        self.sector_size = 1 << _u16(data, 30)
        self.mini_sector_size = 1 << _u16(data, 32)
        if (self.sector_size != (512 if major == 3 else 4096) or
                self.mini_sector_size != 64 or len(data) < self.sector_size):
            raise _DocParseError
        self.sector_count = (len(data) - self.sector_size) // self.sector_size
        if self.sector_count < 1 or self.sector_count > _MAX_SECTORS:
            raise _DocParseError

        self.fat = self._read_fat()
        directory = self._read_chain(_u32(data, 48))
        self.entries = self._read_directory(directory)
        self.mini_cutoff = _u32(data, 56)
        self.mini_fat = self._read_mini_fat()
        root = next((entry for entry in self.entries if entry["type"] == 5), None)
        self.mini_stream = (self._read_chain(int(root["start"]), int(root["size"]))
                            if root and root["size"] else b"")

    def _sector(self, sector_id: int) -> bytes:
        if sector_id >= self.sector_count:
            raise _DocParseError
        offset = (sector_id + 1) * self.sector_size
        part = self.data[offset:offset + self.sector_size]
        if len(part) != self.sector_size:
            raise _DocParseError
        return part

    def _read_fat(self) -> list[int]:
        count = _u32(self.data, 44)
        if count == 0 or count > self.sector_count:
            raise _DocParseError
        fat_sectors = [_u32(self.data, 76 + i * 4) for i in range(109)]
        fat_sectors = [s for s in fat_sectors if s not in (_FREE, _END)]
        next_difat = _u32(self.data, 68)
        difat_count = _u32(self.data, 72)
        if difat_count > self.sector_count:
            raise _DocParseError
        entries_per_sector = self.sector_size // 4
        visited: set[int] = set()
        for _ in range(difat_count):
            if next_difat in (_FREE, _END) or next_difat in visited:
                raise _DocParseError
            visited.add(next_difat)
            values = self._sector(next_difat)
            for i in range(entries_per_sector - 1):
                sector_id = _u32(values, i * 4)
                if sector_id not in (_FREE, _END):
                    fat_sectors.append(sector_id)
            next_difat = _u32(values, (entries_per_sector - 1) * 4)
        if len(fat_sectors) < count or len(set(fat_sectors[:count])) != count:
            raise _DocParseError
        fat_values: list[int] = []
        for sector_id in fat_sectors[:count]:
            if sector_id >= self.sector_count:
                raise _DocParseError
            sector = self._sector(sector_id)
            fat_values.extend(_u32(sector, i * 4) for i in range(entries_per_sector))
        if len(fat_values) < self.sector_count:
            raise _DocParseError
        return fat_values

    def _read_chain(self, start: int, size: int | None = None) -> bytes:
        if start in (_FREE, _END):
            if size in (None, 0):
                return b""
            raise _DocParseError
        chunks = []
        visited: set[int] = set()
        current = start
        while current not in (_FREE, _END):
            if (current >= self.sector_count or current >= len(self.fat)
                    or current in visited or len(visited) >= _MAX_SECTORS):
                raise _DocParseError
            visited.add(current)
            chunks.append(self._sector(current))
            current = self.fat[current]
        result = b"".join(chunks)
        if size is not None:
            if size > len(result):
                raise _DocParseError
            return result[:size]
        return result

    def _read_directory(self, data: bytes) -> list[dict[str, int | str]]:
        entries: list[dict[str, int | str]] = []
        for offset in range(0, len(data) - 127, 128):
            part = data[offset:offset + 128]
            name_size = _u16(part, 64)
            entry_type = part[66]
            if entry_type == 0:
                continue
            if not 2 <= name_size <= 64 or name_size % 2:
                raise _DocParseError
            try:
                name = part[:name_size - 2].decode("utf-16le")
            except UnicodeDecodeError:
                raise _DocParseError from None
            size = _u64(part, 120)
            if _u16(self.data, 26) == 3:
                size &= 0xFFFFFFFF
            entries.append({"name": name, "type": entry_type, "start": _u32(part, 116),
                            "size": size})
        if not entries:
            raise _DocParseError
        return entries

    def _read_mini_fat(self) -> list[int]:
        start = _u32(self.data, 60)
        count = _u32(self.data, 64)
        if count == 0:
            return []
        if count > self.sector_count:
            raise _DocParseError
        data = self._read_chain(start, count * self.sector_size)
        return [_u32(data, i * 4) for i in range(len(data) // 4)]

    def stream(self, name: str) -> bytes:
        entry = next((e for e in self.entries
                      if e["type"] == 2 and e["name"] == name), None)
        if entry is None:
            raise _DocParseError
        size = int(entry["size"])
        start = int(entry["start"])
        if size > _MAX_INPUT_BYTES:
            raise _DocParseError
        if size >= self.mini_cutoff:
            return self._read_chain(start, size)
        if not self.mini_fat or not self.mini_stream:
            raise _DocParseError
        result = bytearray()
        visited: set[int] = set()
        current = start
        while current not in (_FREE, _END) and len(result) < size:
            if current >= len(self.mini_fat) or current in visited:
                raise _DocParseError
            visited.add(current)
            offset = current * self.mini_sector_size
            sector = self.mini_stream[offset:offset + self.mini_sector_size]
            if len(sector) != self.mini_sector_size:
                raise _DocParseError
            result.extend(sector)
            current = self.mini_fat[current]
        if len(result) < size:
            raise _DocParseError
        return bytes(result[:size])


def read_doc(data: bytes) -> LegacyDoc:
    """Estrae il testo principale del .doc senza avviare applicazioni o usare servizi esterni."""
    size = len(data)
    if size > _MAX_INPUT_BYTES or data[:8] != OLE_MAGIC:
        return _unreadable(size)
    try:
        paragraphs, incomplete = _word_paragraphs(_CompoundFile(data))
    except _DocParseError:
        return _unreadable(size)
    if not any(paragraph.strip() for paragraph in paragraphs):
        info = REASONS[ReasonCode.no_text]
        return LegacyDoc(status=info.status or FileStatus.blocked, reason=ReasonCode.no_text,
                         action=info.action, size_bytes=size)
    return LegacyDoc(status=FileStatus.ok, reason=None, action=None, size_bytes=size,
                     paragraphs=paragraphs, incomplete=incomplete)


def _word_paragraphs(compound: _CompoundFile) -> tuple[list[str], bool]:
    word = compound.stream("WordDocument")
    if (len(word) < 32 or _u16(word, 0) != 0xA5EC
            or not 0x00C1 <= _u16(word, 2) <= 0x0112):
        raise _DocParseError
    flags = _u16(word, 10)
    if flags & (0x0100 | 0x8000):
        raise _DocParseError
    table_name = "1Table" if flags & 0x0200 else "0Table"

    csw = _u16(word, 32)
    if csw > 64:
        raise _DocParseError
    cslw_offset = 34 + csw * 2
    cslw = _u16(word, cslw_offset)
    lw_offset = cslw_offset + 2
    if cslw <= 10:
        raise _DocParseError
    main_text_chars = _u32(word, lw_offset + 3 * 4)
    unextracted_stories = any(_u32(word, lw_offset + i * 4) for i in range(4, 11))
    pair_count_offset = lw_offset + cslw * 4
    pair_count = _u16(word, pair_count_offset)
    if pair_count <= _CLX_PAIR_INDEX:
        raise _DocParseError
    pairs_offset = pair_count_offset + 2
    fc_clx = _u32(word, pairs_offset + _CLX_PAIR_INDEX * 8)
    lcb_clx = _u32(word, pairs_offset + _CLX_PAIR_INDEX * 8 + 4)
    table = compound.stream(table_name)
    if lcb_clx == 0 or fc_clx + lcb_clx > len(table):
        raise _DocParseError
    pcdt = _plc_pcd(table[fc_clx:fc_clx + lcb_clx])
    if main_text_chars == 0:
        return [], unextracted_stories or bool(flags & 0x0008)
    paragraphs, has_structural_markers = _decode_pieces(word, pcdt, main_text_chars)
    return paragraphs, unextracted_stories or bool(flags & 0x0008) or has_structural_markers


def _plc_pcd(clx: bytes) -> bytes:
    pos = 0
    while pos < len(clx):
        kind = clx[pos]
        if kind == 1:
            if pos + 3 > len(clx):
                raise _DocParseError
            length = _u16(clx, pos + 1)
            pos += 3 + length
            if pos > len(clx):
                raise _DocParseError
        elif kind == 2:
            length = _u32(clx, pos + 1)
            start = pos + 5
            if start + length > len(clx) or length < 4 or (length - 4) % 12:
                raise _DocParseError
            return clx[start:start + length]
        else:
            raise _DocParseError
    raise _DocParseError


def _decode_pieces(word: bytes, plc: bytes, char_limit: int) -> tuple[list[str], bool]:
    piece_count = (len(plc) - 4) // 12
    cps = [_u32(plc, i * 4) for i in range(piece_count + 1)]
    if (cps[0] != 0 or cps[-1] < char_limit
            or any(start >= end for start, end in zip(cps, cps[1:], strict=False))):
        raise _DocParseError
    pcd_offset = (piece_count + 1) * 4
    text_parts = []
    decode_errors = False
    cp_offset = 0
    for i in range(piece_count):
        cp_start, cp_end = cps[i], min(cps[i + 1], char_limit)
        if cp_start >= char_limit:
            break
        if cp_start != cp_offset or cp_end <= cp_start or cp_end - cp_start > _MAX_INPUT_BYTES:
            raise _DocParseError
        pcd = pcd_offset + i * 8
        fc = _u32(plc, pcd + 2)
        if fc & 0x80000000:
            raise _DocParseError
        compressed = bool(fc & 0x40000000)
        fc &= 0x3FFFFFFF
        count = cp_end - cp_start
        if compressed:
            start, byte_count, encoding = fc >> 1, count, "cp1252"
        else:
            start, byte_count, encoding = fc, count * 2, "utf-16le"
        if start + byte_count > len(word):
            raise _DocParseError
        raw_text = word[start:start + byte_count]
        try:
            text_parts.append(raw_text.decode(encoding, errors="strict"))
        except UnicodeDecodeError:
            decode_errors = True
            text_parts.append(raw_text.decode(encoding, errors="replace"))
        cp_offset = cp_end
    if cp_offset < min(char_limit, cps[-1]):
        raise _DocParseError
    text = "".join(text_parts)
    structural_markers = any(ch in text for ch in ("\x01", "\x07", "\x08", "\x13",
                                                     "\x14", "\x15"))
    text = text.replace("\x07", "\t").replace("\x0b", "\n").replace("\x0c", "\n")
    text = "".join(ch for ch in text if ch in "\t\r\n" or ord(ch) >= 0x20)
    return ([part.strip() for part in text.split("\r") if part.strip()],
            structural_markers or decode_errors)
