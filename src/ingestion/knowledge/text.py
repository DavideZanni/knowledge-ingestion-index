"""Testo a righe con i marcatori di pagina e intervalli dei task.

Le righe si contano da 1, come fanno i lettori di cycle-validation-v2 (`str.splitlines`).
Ogni pagina comincia con una riga `<!-- page N -->`.
"""

import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from ingestion.knowledge.codes import DASHES, normalize_code

DEFAULT_TASK_CODE = r"\d{2}-\d{2}-\d{2}-\d{3}-\d{3}"
# Titolo di una riparazione: «72-00-01 REPAIR 001» oppure «CIR 72-00-01, REPAIR 002».
DEFAULT_REPAIR_TITLE = r"(?:CIR\s+)?(?P<ata>\d{2}-\d{2}-\d{2})\s*,?\s+REPAIR\s+(?P<number>\d{3})"
# Un data module LEAP è tutto un solo task: il codice sta nel nome del documento e si ripete in
# testata. cycle-validation-v2 cerca il task con quel codice.
_DOCUMENT_CODE = re.compile(
    r"(?<![0-9A-Z])LEAP-[0-9A-Z]{2,4}-[0-9A-Z]{2}-[0-9A-Z]{2}-[0-9A-Z]{2,4}-[0-9A-Z]{2}[A-Z]{1,3}"
    r"-[0-9A-Z]{3}[A-Z]-[A-Z](?![0-9A-Z])"
)
# Riga di sommario: codice seguito da puntini (anche spaziati) e numero di pagina.
DEFAULT_TOC_LINE = r"(?:\.\s*){4,}\d+\s*$"
DEFAULT_LONG_TASK_LINES = 400

PAGE_MARKER = re.compile(r"^<!--\s*page\s+(\d+)\s*-->\s*$")
UNREAD_PAGE = re.compile(r"^\[pagina \d+ non letta\]$")
_HEADING_START = r"^\s*(?:#{1,6}\s*)?[*_]*\s*"
# A code followed by a title in parentheses is a cross reference, not a heading.
_NO_PARENTHESIS = r"(?![*_\s]*\()"
DEFAULT_REFERENCE_CHAPTERS = ("70",)
# The line before a heading must not leave a sentence open: a cross reference split over two
# lines («… Refer to» / «TASK <codice> (TITOLO)») would otherwise open a false task.
_OPEN_SENTENCE = re.compile(
    r"(?:[,;(]|\b(?:refer\s+to(?:\s+the)?|per|see|to|the|of|for|with|and|or|in|on|at|by"
    r"|from|into|than)[*_]*)\s*$",
    re.IGNORECASE,
)
# «Maximum depth 0.010 in»: here «in» is inches and the sentence is over.
_INCHES = re.compile(r"(?<![\w.,/-])(?:\d+[\s-])?\d*[.,/]?\d+\s*in[*_]*\s*$", re.IGNORECASE)
_CHAPTER = re.compile(r"^(\d{2})-")
_REPAIR_REF = re.compile(DEFAULT_REPAIR_TITLE + r"(?![\dA-Za-z])", re.IGNORECASE)


def repair_code(ata: str, number: str) -> str:
    """Codice di una riparazione nella forma scritta in tasks.json: «72-00-01 REPAIR 001»."""
    return f"{ata} REPAIR {number}"


def task_key(code: str) -> str:
    """Chiave di confronto di un task: le due forme di una riparazione diventano una sola,
    poi `normalize_code` (spazi, trattini, maiuscole) come in cycle-validation-v2."""
    text = code.translate(DASHES)
    match = _REPAIR_REF.search(text)
    if match is not None:
        text = repair_code(match["ata"], match["number"])
    return normalize_code(text)


def has_text(lines: Iterable[str]) -> bool:
    """Almeno una riga di testo vero, oltre ai marcatori e alle pagine non lette."""
    return any(line.strip() and not PAGE_MARKER.match(line) and not UNREAD_PAGE.match(line)
               for line in lines)


def unread_count(lines: Iterable[str]) -> int:
    """Quante pagine non lette ha il documento."""
    return sum(1 for line in lines if UNREAD_PAGE.match(line))


def page_marker(number: int) -> str:
    """Restituisce il marcatore di inizio della pagina indicata."""
    return f"<!-- page {number} -->"


def unread_page(number: int) -> str:
    """Restituisce la riga che segnala una pagina non letta."""
    return f"[pagina {number} non letta]"


def split_lines(lines: Iterable[str]) -> list[str]:
    """Una riga per elemento: un a capo dentro una riga la spezzerebbe nel file scritto."""
    out: list[str] = []
    for line in lines:
        out.extend(line.splitlines() or [""])
    return out


@dataclass(frozen=True)
class Page:
    """Una pagina di documento con il suo numero e le righe di testo."""

    number: int
    lines: tuple[str, ...] | None  # None = pagina senza testo valido


def pages_text(pages: Iterable[Page]) -> list[str]:
    """Per ogni pagina il marcatore e poi le sue righe; una pagina senza testo lo dice."""
    out: list[str] = []
    for page in pages:
        out.append(page_marker(page.number))
        out.extend([unread_page(page.number)] if page.lines is None else split_lines(page.lines))
    return out


def markdown_pages_text(page_markdown: Mapping[int, str | None]) -> list[str]:
    """Stessa forma di `pages_text` per il markdown per pagina (RN, RI)."""
    return pages_text(
        Page(number, None if text is None else tuple(text.splitlines()))
        for number, text in sorted(page_markdown.items())
    )


@dataclass(frozen=True)
class TaskRules:
    """Come si riconosce l'inizio di un task.

    Una riga apre un task solo se, tolti spazi, `#` del markdown e grassetto, comincia con il
    codice oppure con `TASK` seguito dal codice, oppure con il titolo di una riparazione
    (`repair_title`, codice scritto come «72-00-01 REPAIR 001»). I trattini tipografici valgono
    come «-». Un codice citato dentro una frase non apre nulla, e nemmeno un codice seguito da
    un titolo tra parentesi («TASK <codice> (TITOLO)»: è un rimando). Le righe di sommario
    (`toc_line`) non aprono nulla. In `scan_tasks` valgono anche il contesto (la riga prima non
    deve lasciare la frase a metà) e il capitolo (`reference_chapters`).
    """

    task_code: str = DEFAULT_TASK_CODE
    toc_line: str | None = DEFAULT_TOC_LINE
    long_task_lines: int = DEFAULT_LONG_TASK_LINES
    repair_title: str | None = DEFAULT_REPAIR_TITLE
    # Capitoli citati da manuali di altri capitoli (pratiche standard): un loro codice apre un
    # task solo nei manuali dello stesso capitolo.
    reference_chapters: tuple[str, ...] = DEFAULT_REFERENCE_CHAPTERS
    _heading: re.Pattern[str] = field(init=False, repr=False, compare=False)
    _repair: re.Pattern[str] | None = field(init=False, repr=False, compare=False)
    _toc: re.Pattern[str] | None = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        try:
            heading = re.compile(
                _HEADING_START + r"(?:TASK\b[\s:.\-]*)?[*_]*\s*"
                rf"(?P<code>{self.task_code})(?![\dA-Za-z]){_NO_PARENTHESIS}",
                re.IGNORECASE,
            )
        except re.error as exc:
            raise ValueError(f"regole: codice_task non valido ({exc})") from exc
        try:
            repair = (
                re.compile(
                    _HEADING_START + self.repair_title + r"(?![\dA-Za-z])" + _NO_PARENTHESIS,
                    re.IGNORECASE,
                )
                if self.repair_title
                else None
            )
        except re.error as exc:
            raise ValueError(f"regole: titolo_riparazione non valido ({exc})") from exc
        if repair is not None and not {"ata", "number"} <= set(repair.groupindex):
            raise ValueError("regole: titolo_riparazione senza i gruppi (?P<ata>) e (?P<number>)")
        try:
            toc = re.compile(self.toc_line) if self.toc_line else None
        except re.error as exc:
            raise ValueError(f"regole: riga_sommario non valida ({exc})") from exc
        if self.long_task_lines < 1:
            raise ValueError("regole: avviso_righe deve essere almeno 1")
        object.__setattr__(self, "_heading", heading)
        object.__setattr__(self, "_repair", repair)
        object.__setattr__(self, "_toc", toc)

    def _code(self, line: str) -> str | None:
        line = line.translate(DASHES)
        match = self._heading.match(line)
        if match is not None:
            return match.group("code").upper()
        match = self._repair.match(line) if self._repair is not None else None
        return None if match is None else repair_code(match["ata"], match["number"])

    def opening(self, line: str) -> str | None:
        """Codice del task che la riga apre, oppure None."""
        code = self._code(line)
        return None if code is None or self.is_toc(line) else code

    def is_toc(self, line: str) -> bool:
        """True se la riga è una riga di sommario."""
        return self._toc is not None and self._toc.search(line) is not None

    def looks_like_heading(self, line: str) -> bool:
        """True se la riga sembra un titolo."""
        return self._code(line) is not None


@dataclass(frozen=True)
class TaskScan:
    """Risultato della ricerca dei task: intervalli di righe, ripetuti e righe di sommario."""

    ranges: dict[str, tuple[int, int]]
    # Codici aperti in più punti separati da altri task: si tiene il blocco più lungo.
    repeated: dict[str, int]
    toc_lines: int


def _trim(lines: Sequence[str], start: int, end: int) -> tuple[int, int]:
    while end > start and (not lines[end - 1].strip() or PAGE_MARKER.match(lines[end - 1])):
        end -= 1
    return start, end


def _previous_text(lines: Sequence[str], index: int) -> str:
    """The last line with text before `index` (0-based), skipping blanks and page markers."""
    for position in range(index - 1, -1, -1):
        line = lines[position]
        if line.strip() and not PAGE_MARKER.match(line):
            return line
    return ""


def leaves_open(line: str) -> bool:
    """The line leaves a sentence open: the next one goes on with it."""
    return _OPEN_SENTENCE.search(line) is not None and _INCHES.search(line) is None


def _chapter(code: str) -> str | None:
    match = _CHAPTER.match(code)
    return None if match is None else match.group(1)


def _own_chapter(codes: Sequence[str], reference: Sequence[str]) -> str | None:
    """The manual's chapter: the most frequent chapter of its headings outside `reference`;
    None when all of them are reference chapters (a manual of that chapter)."""
    found = Counter(c for c in map(_chapter, codes) if c is not None and c not in reference)
    return found.most_common(1)[0][0] if found else None


def scan_tasks(lines: Sequence[str], rules: TaskRules | None = None) -> TaskScan:
    """Intervalli (riga iniziale, riga finale), da 1 e incluse, per codice.

    Il task finisce alla riga prima dell'apertura di un codice diverso, oppure all'ultima riga;
    righe vuote e marcatori di pagina finali non ne fanno parte. Un'apertura dello stesso codice
    subito dopo (intestazione ripetuta in cima alla pagina) non chiude il task. Non apre nulla
    una riga che segue una frase lasciata a metà (rimando su due righe) né, in un manuale di un
    altro capitolo, un codice di un capitolo di `reference_chapters`.
    """
    rules = rules or TaskRules()
    candidates: list[tuple[int, str]] = []
    toc_lines = 0
    for number, line in enumerate(lines, start=1):
        code = rules.opening(line)
        if code is not None:
            if not leaves_open(_previous_text(lines, number - 1)):
                candidates.append((number, code))
        elif rules.looks_like_heading(line) and rules.is_toc(line):
            toc_lines += 1
    own = _own_chapter([code for _, code in candidates], rules.reference_chapters)
    openings = [
        (number, code)
        for number, code in candidates
        if own is None or _chapter(code) not in rules.reference_chapters
    ]

    blocks: dict[str, list[tuple[int, int]]] = {}
    current: str | None = None
    start = 0
    for number, code in openings:
        if code == current:
            continue
        if current is not None:
            blocks[current].append(_trim(lines, start, number - 1))
        current, start = code, number
        blocks.setdefault(code, [])
    if current is not None:
        blocks[current].append(_trim(lines, start, len(lines)))

    ranges = {
        code: max(found, key=lambda block: block[1] - block[0]) for code, found in blocks.items()
    }
    repeated = {code: len(found) for code, found in blocks.items() if len(found) > 1}
    return TaskScan(ranges=ranges, repeated=repeated, toc_lines=toc_lines)


def task_ranges(lines: Sequence[str], rules: TaskRules | None = None) -> dict[str, tuple[int, int]]:
    """Riceve le righe e restituisce, per ogni codice task, l'intervallo di righe."""
    return scan_tasks(lines, rules).ranges


def document_task(lines: Sequence[str], names: Iterable[str | None],
                  header_lines: Iterable[str] = ()) -> dict[str, tuple[int, int]]:
    """Il task di un documento che è tutto un solo task (data module LEAP): il codice e le righe,
    dalla prima all'ultima con del testo. Vuoto per gli altri documenti.

    Il codice viene dal nome, ma il nome da solo non basta: deve essere da solo su una riga del
    testo, o intero in una testata. Un codice citato in una frase è un rimando."""
    found = (_DOCUMENT_CODE.search(name.translate(DASHES).upper()) for name in names if name)
    code = next((match.group() for match in found if match), None)
    if code is None:
        return {}

    def codes(line: str) -> list[str]:
        return _DOCUMENT_CODE.findall(re.sub(r"\s*-\s*", "-", line.translate(DASHES).upper()))

    def alone(line: str) -> bool:
        return codes(line) == [code] and len(re.sub(r"[\s#*_|]", "", line)) == len(code)

    if not (any(map(alone, lines)) or any(code in codes(line) for line in header_lines)):
        return {}
    content = [number for number, line in enumerate(lines, start=1)
               if line.strip() and not PAGE_MARKER.match(line)]
    return {code: (content[0], content[-1])} if content else {}
