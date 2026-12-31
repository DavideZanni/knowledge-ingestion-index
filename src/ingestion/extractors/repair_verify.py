"""Controllo di fedeltà di una pagina RN/RI (spec I09 §2.5).

Funzioni pure, senza I/O né log: ricavano un `PageText` dalla trascrizione Markdown, la confrontano
con la prova nativa (`verify_evidence` di I03: inventati, righe saltate, valori spostati) e
aggiungono ciò che I03 non fa: i numeri omessi. Nei risultati compaiono conteggi e codici; i valori
(token omessi o inventati) stanno solo negli oggetti `Finding` e in `omitted`, mai in `detail`.
"""

import re
from collections import Counter
from collections.abc import Collection, Sequence
from dataclasses import dataclass, field

from ingestion.extractors.repair_completeness import word_coverage
from ingestion.models import (
    PageProfile,
    PageResult,
    PageSource,
    PageText,
    StepVersion,
    TableCell,
    TextLine,
    center_inside,
)
from ingestion.readers.cross_check import extract_tokens, normalize_token
from ingestion.readers.pdf import line_key
from ingestion.readers.visual import finding_counts, headers_in_body, norm, page_result
from ingestion.verify.cross_read import SWAP, CrossVerdict, frame_line
from ingestion.verify.evidence import (
    ROW_SEPARATOR,
    Finding,
    FindingKind,
    extract_candidates,
    verify_evidence,
)
from ingestion.verify.numbers import holds_decimal, missing_measures, plain_numbers

_SEPARATOR_ROW_RE = re.compile(r"^\|[\s:|\-]+\|?$")
_MARKUP_RE = re.compile(
    r"<br\s*/?>|</?u>|</?sup>|</?sub>|\*\*|\[ILLEGIBLE\]|\[FIGURE\]|\[X\]|\[ \]", re.I)
_FIGURE_RE = re.compile(r"\[FIGURE\]|^> *Labels:", re.M)      # la pagina ha un disegno
_LABEL_RE = re.compile(r"[a-z]{1,2}\d{0,3}[a-z]?|typ")   # una sigla di un disegno
_LETTERS_RE = re.compile(r"\w+(?:[.,]\d+)*")
_ENGINE = "EJ200"  # il nome del motore sta in ogni testata: saltarlo non è perdere un dato
_DECIMAL_RE = re.compile(r"(?<![\w.,])\d+(?:[.,]\d+)+(?!\w)")
# Testo di aspetto delle firme digitali (firmatario, data, certificato): non è contenuto.
_SIGNATURE_RE = re.compile(
    r"digitally signed|digital unterschrieben|firmato digitalmente|signed by"
    r"|^\s*(datum|date|data)\s*:\s*\d{4}[./-]\d{2}[./-]\d{2}"
    r"|^\s*\d{2}:\d{2}:\d{2}\s*(z|[+-]\d{2}'?\d{2}'?)\s*$"
    r"|\bDN\s*:|\bCN\s*=|\bOU\s*=|@[\w.-]+\.\w+",
    re.I)


def _clean(text: str) -> str:
    text = _MARKUP_RE.sub(" ", text).replace("\\|", "|")
    return " ".join(text.split())


def _squash(text: str) -> str:
    return "".join(normalize_token(text).split()).upper()


def value_key(value: str) -> str:
    """Lo stesso valore scritto in due modi ha la stessa chiave."""
    return _squash(plain_numbers(value))


@dataclass
class ParsedMarkdown:
    """Markdown di una pagina scomposto in testo, testo da controllare e righe di figura."""
    text: PageText                 # la trascrizione intera (righe, celle, righe di figura)
    check: PageText                # come `text`, senza le righe di figura (mai provabili)
    figure_lines: list[str]
    body_lines: list[str]
    flat: str = field(repr=False)  # tutto il testo pulito, per i confronti senza spazi
    markdown: str = field(default="", repr=False)


def parse_markdown(page_number: int, markdown: str, *, step: StepVersion, model: str,
                   prompt_version: str) -> ParsedMarkdown:
    """Righe di tabella → `cells`; altre righe → `lines`; righe `>` (figure) a parte."""
    lines: list[TextLine] = []
    body: list[str] = []
    cells: list[TableCell] = []
    figure: list[str] = []
    table_index, row, in_table = -1, 0, False
    for raw in (markdown or "").splitlines():
        s = raw.strip()
        if not s:
            in_table = False
            continue
        if s.startswith("|"):
            if _SEPARATOR_ROW_RE.match(s):
                continue
            if not in_table:
                table_index, row, in_table = table_index + 1, 0, True
            for col, part in enumerate(re.split(r"(?<!\\)\|", s.strip("|"))):
                cell = _clean(part)
                if cell:
                    cells.append(TableCell(table_index=table_index, row=row, col=col,
                                           text=cell, bbox=None))
            row += 1
            continue
        in_table = False
        if s.startswith(">"):
            text = _clean(s.lstrip(">"))
            if text:
                figure.append(text)
            continue
        text = _clean(s.lstrip("#"))
        if text:
            lines.append(TextLine(text=text, bbox=None))
            body.append(text)

    def make(extra: list[TextLine]) -> PageText:
        return PageText(page_number=page_number, source=PageSource.visual, reader=step,
                        lines=[*lines, *extra], cells=cells, model=model,
                        prompt_version=prompt_version)

    flat = " ".join([*body, *figure, *(c.text for c in cells)])
    return ParsedMarkdown(text=make([TextLine(text=t, bbox=None) for t in figure]),
                          check=make([]), figure_lines=figure, body_lines=body, flat=flat,
                          markdown=markdown or "")


# --- Prova ------------------------------------------------------------------------------------


FRAME_SHIFT_PT = 3.0


def page_frame(layers: Sequence[PageText | None]) -> frozenset[str]:
    """Le righe identiche, nello stesso punto, su più di metà delle pagine: sono la cornice del
    documento (codice, issue, data) anche quando le pagine sono solo due o la testata è alta. Il
    modello le omette per regola: non sono dati saltati."""
    places: dict[tuple[str, int], int] = {}
    pages = [layer for layer in layers if layer is not None]
    for layer in pages:
        here = {(norm(ln.text), round(ln.bbox.top / FRAME_SHIFT_PT))
                for ln in layer.lines if ln.bbox is not None}
        for place in here:
            places[place] = places.get(place, 0) + 1
    return frozenset(text for (text, _top), count in places.items()
                     if count >= 2 and count > len(pages) / 2)


def _proof_texts(proof: PageText, profile: PageProfile) -> tuple[list[str], list[str]]:
    """(testi da provare, testi delle intestazioni): firme e righe ripetute tolte dai primi."""
    repeated = set(profile.repeated_lines)
    boiler = list(proof.header_footer)
    texts: list[str] = []
    for ln in proof.lines:
        if line_key(ln.text) in repeated:
            boiler.append(ln.text)
        elif not _SIGNATURE_RE.search(ln.text):
            texts.append(ln.text)
    texts.extend(c.text for c in proof.cells if not _SIGNATURE_RE.search(c.text))
    return texts, boiler


def _all_texts(layer: PageText) -> list[str]:
    return [*(ln.text for ln in layer.lines), *(c.text for c in layer.cells),
            *layer.header_footer, *(d.text for d in layer.deleted_text)]


SCAN_MIN_IMAGE_COVER = 0.5
SCAN_MAX_TEXT_CHARS = 50   # come la soglia di pagina con testo del lettore PDF (DI02-2)
FULL_SCAN_IMAGE_COVER = 0.95
PROOF_MIN_WORDS = 0.5      # parole della trascrizione che un testo buono deve avere


def text_only_over_scan(layer: PageText, profile: PageProfile) -> bool:
    """Scansione con sopra solo il testo di una firma digitale o di un'intestazione: quel testo non
    dice niente della pagina, che va provata con la seconda lettura come ogni scansione."""
    if profile.image_cover < SCAN_MIN_IMAGE_COVER:
        return False
    texts, _boiler = _proof_texts(layer, profile)
    return sum(not ch.isspace() for t in texts for ch in t) < SCAN_MAX_TEXT_CHARS


def text_may_be_recognised(profile: PageProfile) -> bool:
    """Sotto il testo c'è una fotografia di tutto il foglio: il testo l'ha scritto un programma che
    riconosce le lettere, e può sbagliare come un modello."""
    return profile.image_cover >= FULL_SCAN_IMAGE_COVER


def text_is_no_proof(layer: PageText, profile: PageProfile, transcription: str) -> bool:
    """Una scansione a tutta pagina con sopra solo timbri, o un testo riconosciuto male: se non ha
    neanche metà delle parole che si leggono sul foglio, non può dire se la lettura è giusta."""
    if profile.image_cover < FULL_SCAN_IMAGE_COVER:
        return False
    known = word_coverage("\n".join(_all_texts(layer)), [transcription])
    return known is not None and known < PROOF_MIN_WORDS


def _proof_squashed(proof: PageText) -> str:
    parts = [ln.text for ln in proof.lines] + [c.text for c in proof.cells] + proof.header_footer
    return "".join(_squash(p) for p in parts)


def _fix_separators(check: PageText, proof_sq: str) -> tuple[PageText, int]:
    """Comportamento di oggi (`format_changed`): un decimale scritto con l'altro separatore non è
    un rilievo. Si riporta alla forma della prova e si conta."""
    count = 0

    def fix(match: re.Match[str]) -> str:
        nonlocal count
        token = match.group(0)
        if _squash(token) in proof_sq:
            return token
        swapped = token.translate(SWAP)
        if _squash(swapped) in proof_sq:
            count += 1
            return swapped
        return token

    lines = [TextLine(text=_DECIMAL_RE.sub(fix, ln.text), bbox=None) for ln in check.lines]
    cells = [c.model_copy(update={"text": _DECIMAL_RE.sub(fix, c.text)}) for c in check.cells]
    return check.model_copy(update={"lines": lines, "cells": cells}), count


def _same_numbers(layer: PageText) -> PageText:
    """Lo stesso testo con i numeri scritti in una forma sola."""
    return layer.model_copy(update={
        "lines": [ln.model_copy(update={"text": plain_numbers(ln.text)}) for ln in layer.lines],
        "cells": [c.model_copy(update={"text": plain_numbers(c.text)}) for c in layer.cells],
        "header_footer": [plain_numbers(t) for t in layer.header_footer],
        "deleted_text": [d.model_copy(update={"text": plain_numbers(d.text)})
                         for d in layer.deleted_text]})


def _spans(cell: TableCell, others: Sequence[TableCell]) -> int:
    """Quante righe (o colonne) copre una cella unita."""
    if cell.bbox is None:
        return 1
    box = cell.bbox
    rows, columns = {cell.row}, {cell.col}
    for other in others:
        if other.table_index != cell.table_index or other.bbox is None:
            continue
        if box.top < (other.bbox.top + other.bbox.bottom) / 2 < box.bottom:
            rows.add(other.row)
        if box.x0 < (other.bbox.x0 + other.bbox.x1) / 2 < box.x1:
            columns.add(other.col)
    return max(len(rows), len(columns))


def _without_copies(check: PageText, proof: PageText) -> PageText:
    """La trascrizione senza le copie che le regole chiedono: il valore di una cella unita scritto
    in ogni riga che copre, e la testata ripetuta quando la tabella ricomincia. Contano una volta
    sola, come nella prova; ogni altra ripetizione resta un rilievo."""
    spare: Counter[str] = Counter()
    for cell in proof.cells:
        spare[norm(cell.text)] += _spans(cell, proof.cells) - 1

    def rows(layer: PageText) -> dict[tuple[int, int], tuple[str, ...]]:
        found: dict[tuple[int, int], list[str]] = {}
        for cell in sorted(layer.cells, key=lambda c: (c.table_index, c.row, c.col)):
            found.setdefault((cell.table_index, cell.row), []).append(norm(cell.text))
        return {place: tuple(texts) for place, texts in found.items()}

    model_rows = rows(check)
    heads = Counter(texts for (_table, row), texts in model_rows.items() if row == 0)
    heads.subtract(Counter(rows(proof).values()))
    again: set[tuple[int, int]] = set()
    seen: set[tuple[str, ...]] = set()
    for place, texts in model_rows.items():
        if place[1] == 0:
            if texts in seen and heads[texts] > 0:
                heads[texts] -= 1
                again.add(place)
            seen.add(texts)
    at = {(c.table_index, c.row, c.col): norm(c.text) for c in check.cells}
    kept = []
    for cell in check.cells:
        table, row, col, text = cell.table_index, cell.row, cell.col, norm(cell.text)
        if (table, row) in again:
            continue
        beside = (at.get((table, row - 1, col)), at.get((table, row, col - 1)))
        if text in beside and spare[text] > 0:
            spare[text] -= 1
            continue
        kept.append(cell)
    return check.model_copy(update={"cells": kept})


def _titles_out_of_tables(proof: PageText, check: PageText) -> PageText:
    """La prova senza le righe di tabella che la trascrizione, per regola, scrive come titoli: una
    sola cella, larga quanto la tabella. Il loro testo resta nelle righe della pagina."""
    titles = {norm(ln.text) for ln in check.lines}
    width = Counter((c.table_index, c.row) for c in proof.cells)
    return proof.model_copy(update={"cells": [
        c for c in proof.cells
        if width[(c.table_index, c.row)] > 1 or norm(c.text) not in titles]})


ROW_KINDS = frozenset({FindingKind.row_missing, FindingKind.field_misplaced})


def _rows_kept(proof: PageText, parsed: ParsedMarkdown) -> set[tuple[int, int]]:
    """Le righe di tabella della prova i cui dati stanno insieme in un punto della trascrizione,
    anche se lì non è una riga di tabella: un titolo, l'elenco delle scritte di un disegno, la riga
    sopra a cui il PDF la stacca. Ogni dato della trascrizione vale una volta sola, e servono prima
    quelli del testo fuori dalle tabelle. Due righe con più dati l'una non si uniscono mai: non si
    vedrebbe più quale valore è di quale sigla."""

    def data(text: str) -> Counter[str]:
        return Counter(normalize_token(t) for t in extract_tokens(plain_numbers(text)))

    def rows(cells: Sequence[TableCell]) -> dict[tuple[int, int], Counter[str]]:
        found: dict[tuple[int, int], Counter[str]] = {}
        for cell in cells:
            found.setdefault((cell.table_index, cell.row), Counter()).update(data(cell.text))
        return {place: tokens for place, tokens in found.items() if tokens}

    tables = list(rows(parsed.check.cells).values())
    lines = [data(line) for line in [*parsed.body_lines, *parsed.figure_lines]]
    outside = [data(ln.text) for ln in proof.lines
               if not any(center_inside(c.bbox, ln.bbox) for c in proof.cells)]

    full: set[int] = set()

    def take(tokens: Counter[str], hosts: Sequence[Counter[str]]) -> bool:
        more = tokens.total() > 1
        host = next((h for h in hosts if tokens <= h and not (more and id(h) in full)), None)
        if host is None:
            return False
        host.subtract(tokens)
        if more:
            full.add(id(host))
        return True

    for tokens in sorted(outside, key=Counter.total, reverse=True):
        take(tokens, lines)
    wanted = sorted(rows(proof.cells).items(), key=lambda item: -item[1].total())
    return ({place for place, tokens in wanted if take(tokens, [*tables, *lines])}
            | _drawing_letters(proof, parsed))


def _row_words(proof: PageText) -> dict[tuple[int, int], set[str]]:
    rows: dict[tuple[int, int], set[str]] = {}
    for cell in proof.cells:
        rows.setdefault((cell.table_index, cell.row), set()).update(
            _LETTERS_RE.findall(cell.text.casefold()))
    return rows


def _labels(parsed: ParsedMarkdown) -> set[str]:
    """Le scritte di una pagina con un disegno: sotto la figura, o in una riga del testo."""
    drawn = bool(parsed.figure_lines) or _FIGURE_RE.search(parsed.markdown) is not None
    lines = [*parsed.figure_lines, *(parsed.body_lines if drawn else ())]
    return {w for line in lines for w in _LETTERS_RE.findall(line.casefold())}


def with_drawing_labels(markdown: str, proof: PageText | None) -> str:
    """Una sigla del disegno («A12», «B1 (TYP)») che il testo del PDF ha e il modello ha saltato si
    aggiunge alle scritte del disegno. Solo sigle: una riga con un numero o una parola resta un
    dubbio."""
    if proof is None or not _FIGURE_RE.search(markdown):
        return markdown
    written = {w for line in markdown.splitlines()
               for w in _LETTERS_RE.findall(_clean(line).casefold())}
    missing = [word for words in _row_words(proof).values()
               if words and all(_LABEL_RE.fullmatch(w) for w in words)
               and any(w != "typ" for w in words)
               for word in sorted(words - written)]
    if not missing:
        return markdown
    return f"{markdown.rstrip()}\n\n> Labels: {', '.join(dict.fromkeys(missing)).upper()}"


def _drawing_letters(proof: PageText, parsed: ParsedMarkdown) -> set[tuple[int, int]]:
    """Le righe fatte solo di sigle («B1 (TYP)») che la trascrizione ha tra le scritte del disegno:
    non sono una tabella, il PDF ci ha visto dei bordi. La stessa sigla può stare più volte nel
    disegno e una nell'elenco. Con un numero o una parola in più la riga resta persa."""
    written = _labels(parsed)
    return {place for place, words in _row_words(proof).items()
            if words and words <= written and not any(w[0].isdigit() for w in words)}


def row_values(finding: Finding) -> list[str]:
    """I dati di una riga di tabella che non torna."""
    return [value for value in finding.value.split(ROW_SEPARATOR.strip()) if value.strip()]


def _lacks_engine_only(finding: Finding, flat: str) -> bool:
    """La riga non torna solo per il nome del motore, che la trascrizione non ripete: un altro dato
    al massimo, e c'è. Con due dati si deve vedere che stanno nella stessa riga."""
    if finding.kind is not FindingKind.row_missing:
        return False
    values = row_values(finding)
    others = [value for value in values if _squash(value) != _ENGINE]
    return len(others) < min(2, len(values)) and all(_holds(flat, v.strip()) for v in others)


def _holds(text: str, value: str) -> bool:
    """Il testo ha proprio quel valore, non dentro un altro."""
    wanted = re.escape(plain_numbers(value).casefold())
    return re.search(rf"(?<![\w.,-]){wanted}(?![\w-])", plain_numbers(text).casefold()) is not None


def _read_by_others(finding: Finding, mine: str, others: Sequence[str]) -> bool:
    """Un dato che il testo del PDF non ha, letto almeno altrettante volte da un altro modello."""
    if finding.kind is not FindingKind.token_not_in_proof:
        return False
    value = re.escape(plain_numbers(finding.value).casefold())

    def times(text: str) -> int:
        return len(re.findall(rf"(?<![\w.,]){value}(?![\w])", plain_numbers(text).casefold()))

    return any(times(other) >= max(1, times(mine)) for other in others)


def _without_continued(check: PageText) -> tuple[PageText, int]:
    """Via il titolo di una tabella che continua: sta sulla pagina prima, qui non c'è la prova."""
    lines = [ln for ln in check.lines if not norm(ln.text).startswith("(continued)")]
    return check.model_copy(update={"lines": lines}), len(check.lines) - len(lines)


def find_omitted(texts: Sequence[str], boiler: Sequence[str], flat: str) -> list[str]:
    """Dati critici della prova (candidati di I03, regole D-46) assenti dalla trascrizione, tolte
    le intestazioni ripetute (anche frammenti) e le firme. Confronto senza spazi; un decimale deve
    esserci da solo, non dentro un altro numero."""
    texts, flat = [plain_numbers(t) for t in texts], plain_numbers(flat)
    flat_sq = _squash(flat)
    boiler_sq = [b for b in (_squash(plain_numbers(t)) for t in boiler) if b]

    def found(token: str) -> bool:
        key = _squash(token)
        if not _DECIMAL_RE.fullmatch(key):
            return key in flat_sq
        return (holds_decimal(token, flat)
                or re.search(rf"(?<!\d)(?<!\d[.,]){re.escape(key)}", flat_sq) is not None)

    seen: set[str] = set()
    omitted: list[str] = []
    for text in texts:
        for token in extract_candidates(text):
            key = _squash(token)
            if key in seen or key == _ENGINE:
                continue
            seen.add(key)
            if any(key in b for b in boiler_sq):
                continue
            if found(token) or found(token.translate(SWAP)):
                continue
            omitted.append(token)
    return omitted + [m for m in missing_measures(texts, [flat])
                      if not any(_squash(m) in b for b in boiler_sq)]


# --- Testata del foglio -------------------------------------------------------------------------


_PAGE_COUNT_RE = re.compile(r"#\s*/\s*#")
HEADER_MIN_CHARS = 4   # più corta («3», «5/7») può essere anche un dato: si lascia dov'è


def _plain_line(raw: str) -> str:
    """Una riga del Markdown fuori da tabelle e figure, senza i segni; vuota per le altre."""
    line = raw.strip()
    return "" if line.startswith(("|", ">")) else norm(_clean(line.lstrip("#")))


def _is_part(line: str, texts: Collection[str]) -> bool:
    """La riga sta, a parole intere, dentro uno dei testi: la testata può essere una riga sola sul
    foglio e più righe nella trascrizione."""
    return any(f" {line} " in f" {text} " for text in texts)


def without_running_header(page_number: int, markdown: str, proof: PageText | None) -> str:
    """La trascrizione senza le righe della testata e del piè di pagina, che il modello a volte
    ricopia anche se la regola dice di no. Si toglie solo la riga scritta come sul foglio, e
    solo se nel corpo della pagina non c'è. La prima pagina la tiene: dice che documento è."""
    if page_number == 1 or proof is None or not (proof.lines or proof.cells):
        return markdown
    header = {norm(t) for t in proof.header_footer}
    content = {norm(t) for t in [*(ln.text for ln in proof.lines), *(c.text for c in proof.cells)]}

    def is_header(line: str) -> bool:
        return (len(line) >= HEADER_MIN_CHARS and any(ch.isalpha() for ch in line)
                and _is_part(line, header) and not _is_part(line, content))

    rows = markdown.splitlines()
    kept = [raw for raw in rows if not is_header(_plain_line(raw))]
    if len(kept) == len(rows) or not any(raw.strip() for raw in kept):
        return markdown
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip("\n")


# --- Date scritte male nel testo del PDF ---------------------------------------------------------


_DATE_RE = re.compile(r"(?<![\d/.])\d{1,2}([/.])\d{1,2}\1(?:19|20)\d{2}(?![\d/])")
_BAD_DATE_RE = re.compile(r"(?<![\d/.])\d{1,3}\s?[/.]\s?\d{1,3}\s?[/.]\s?\d{3,5}(?![\d/])")


def _only_digits(text: str) -> str:
    return "".join(ch for ch in text if ch.isdigit())


def _dates_as_printed(proof: PageText, seen: Collection[str]) -> PageText:
    """In certi PDF una data ha nel testo una cifra di troppo o fuori posto («12/031 /1999»), e sul
    foglio si legge bene. Diventa quella letta (`seen`: le date viste da due modelli diversi) solo
    se ha le stesse cifre, tolta al massimo quella di troppo e senza al massimo l'ultima, e se
    così com'è non è una data."""
    def right(match: re.Match[str]) -> str:
        found = "".join(match[0].split())
        if _DATE_RE.fullmatch(found):
            return match[0]
        shorter = {found[:n] + found[n + 1:] for n in range(len(found))}
        # In una colonna stretta l'ultima cifra va a capo e finisce sopra la data della riga dopo.
        fits = [date for date in seen
                if date in shorter or date[:-1] in {found, *shorter}
                or _only_digits(date) == _only_digits(found)]
        return fits[0] if len(fits) == 1 else match[0]

    def fix(text: str) -> str:
        return _BAD_DATE_RE.sub(right, text)

    return proof.model_copy(update={
        "lines": [ln.model_copy(update={"text": fix(ln.text)}) for ln in proof.lines],
        "cells": [c.model_copy(update={"text": fix(c.text)}) for c in proof.cells]})


# --- Giudizio sulla pagina ----------------------------------------------------------------------


@dataclass
class PageJudgement:
    """Giudizio su una pagina: risultato, anomalie trovate e valori omessi."""
    result: PageResult
    findings: list[Finding]
    omitted: list[str]
    detail: dict[str, str]
    markdown: str   # la trascrizione da salvare, senza la testata ricopiata
    cross: CrossVerdict | None = field(default=None, repr=False)


def judge_page(page_number: int, profile: PageProfile, proof: PageText | None,
               native_text: PageText | None, markdown: str, *, step: StepVersion, model: str,
               prompt_version: str, cross: CrossVerdict | None = None,
               frame: frozenset[str] = frozenset(),
               stamped: Sequence[str] = (), others: Sequence[str] = (),
               confirmed: Collection[str] = (), pages: int | None = None) -> PageJudgement:
    """`cross`: la seconda lettura (D-115), usata solo quando manca la prova nativa. `frame`: le
    righe di `page_frame`, che la trascrizione può omettere. `stamped`: il poco testo
    scritto sopra una scansione, che non prova la pagina ma dice com'è la testata. `others`: la
    stessa pagina letta da altri modelli; un dato che nel testo del PDF non c'è (una quota
    disegnata, una tabella incollata come immagine) è confermato se l'ha letto anche un altro.
    `confirmed`: le `value_key` dei valori che due modelli diversi hanno visto sul foglio, ognuno
    nella sua riga. `pages`: quante pagine ha il documento."""
    markdown = with_drawing_labels(without_running_header(page_number, markdown, proof), proof)
    parsed = parse_markdown(page_number, markdown, step=step, model=model,
                            prompt_version=prompt_version)
    detail: dict[str, str] = {}
    findings: list[Finding] = []
    omitted: list[str] = []
    reviewed = False
    cross_proven = False

    def own_number(line: str) -> bool:
        """La riga dice il numero di questa pagina e quante pagine ha il documento."""
        return pages is not None and re.findall(r"\d+", line) == [str(page_number), str(pages)]

    def counts_pages(value: str) -> bool:
        lines = [line for line in parsed.body_lines if value in line]
        return bool(lines) and all(own_number(line) and frame_line(line, page_number)
                                   for line in lines)

    if not markdown.strip():
        detail["model_text"] = "empty"
        reviewed = True
    known_headers: list[str] = []
    printed = {norm(t) for t in stamped}
    for layer in (proof, native_text):
        if layer is not None:
            known_headers.extend(layer.header_footer)
            printed |= {norm(t) for t in _all_texts(layer)}
    proven_by_text = proof is not None and bool(proof.lines or proof.cells)
    if proof is None or not proven_by_text:
        # Mai `visual` pulita senza prova (RK-07): la seconda lettura concorde è la prova.
        cross_proven = cross is not None and cross.agree
        detail["proof"] = "cross_read" if cross_proven else "unavailable"
        if cross is not None:
            detail.update(cross.detail())
        reviewed = reviewed or not cross_proven
    else:
        dates = {m[0] for m in _DATE_RE.finditer(parsed.flat)}
        if dates:
            proof = _dates_as_printed(proof, {
                date for date in dates
                if value_key(date) in confirmed or any(date in other for other in others)})
        proof_sq = _proof_squashed(proof)
        check, changed = _fix_separators(parsed.check, proof_sq)
        if changed:
            detail["format_changed"] = str(changed)
        plain = _same_numbers(proof)
        check, continued = _without_continued(_same_numbers(check))
        if continued:
            detail["continued_unverified"] = str(continued)
        check = _without_copies(check, plain)
        plain = _titles_out_of_tables(plain, check)
        verdict = verify_evidence(page_number, plain, check, [],
                                  model_saw_text=native_text is not None)
        kept_rows = _rows_kept(plain, parsed)
        findings = [f for f in verdict.findings if not (
            f.kind in ROW_KINDS and f.location is not None and f.location.cell is not None
            and (f.location.cell.table_index, f.location.cell.row) in kept_rows)]
        findings += [Finding(kind=FindingKind.token_not_in_proof, page_number=page_number, value=m)
                     for m in missing_measures(_all_texts(check), _all_texts(plain))]
        doubtful = [f for f in findings if not (
            _read_by_others(f, parsed.flat, others)
            or (f.kind is FindingKind.token_not_in_proof
                and (value_key(f.value) in confirmed or counts_pages(f.value)))
            or (f.kind in ROW_KINDS and all(value_key(v) in confirmed for v in row_values(f)))
            or _lacks_engine_only(f, parsed.flat))]
        if len(doubtful) < len(findings):
            detail["confirmed_by_other_reading"] = str(len(findings) - len(doubtful))
            findings, cross_proven = doubtful, True
        texts, boiler = _proof_texts(proof, profile)
        known_headers.extend(boiler)
        framed = [t for t in texts if norm(t) in frame]
        omitted = find_omitted([t for t in texts if norm(t) not in frame], [*boiler, *framed],
                               parsed.flat)
        if omitted:
            detail["omitted"] = str(len(omitted))
        figure_unverified = sum(
            1 for line in parsed.figure_lines for tok in extract_candidates(line)
            if _squash(tok) not in proof_sq)
        if figure_unverified:
            detail["figure_unverified"] = str(figure_unverified)  # non manda in revisione (DI09-6)
        coverage = word_coverage(parsed.flat, texts)
        if coverage is not None:
            detail["word_coverage"] = f"{coverage:.4f}"
        reviewed = reviewed or bool(findings) or bool(omitted)

    def seen_on_sheet(line: str) -> bool:
        """La riga l'hanno vista due modelli diversi, o dice proprio il numero di questa pagina."""
        if own_number(line):
            return True
        values = extract_candidates(line)
        wrong_page = "#" in line_key(line) and any(
            int(n) != page_number for n in re.findall(r"(?<![\w-])(\d{1,3})\s*/\s*\d", line))
        return bool(values) and all(value_key(value) in confirmed or (
            not wrong_page and any(_holds(other, value) for other in others)) for value in values)

    printed_keys = {norm(line_key(t)) for t in printed}

    def header_of_the_document(line: str) -> bool:
        """La testata delle altre pagine, che il testo di questa non ha o ha rovinata: è giusta se
        non ha cifre, o se ha solo il numero di questa pagina («SHEET 1/6»)."""
        key = line_key(line)
        if key not in profile.repeated_lines or _is_part(norm(key), printed_keys):
            return False
        return "#" not in key or (key.count("#") == 2 and _PAGE_COUNT_RE.search(key) is not None
                                  and frame_line(line, page_number)
                                  and any(int(n) == page_number for n in
                                          re.findall(r"(\d+)\s*/", line)))

    # Una riga della testata scritta proprio come sul foglio è vera; una diversa è un rilievo, se
    # due modelli non ne hanno visto i dati sul foglio.
    misplaced = headers_in_body(page_number,
                                [ln for ln in parsed.body_lines
                                 if not (_is_part(norm(ln), printed) or seen_on_sheet(ln)
                                         or header_of_the_document(ln))],
                                known_headers, profile.repeated_lines, findings)
    if misplaced:
        findings.extend(misplaced)
        detail["header_in_lines"] = str(len(misplaced))
        reviewed = True
    detail.update(finding_counts(findings))
    result = page_result(parsed.text, reviewed=reviewed, cross_proven=cross_proven)
    return PageJudgement(result=result, findings=findings, omitted=omitted, detail=detail,
                         markdown=markdown, cross=None if proven_by_text else cross)


__all__ = ["ROW_KINDS", "PageJudgement", "ParsedMarkdown", "find_omitted", "judge_page",
           "page_frame", "parse_markdown", "row_values", "text_is_no_proof",
           "text_may_be_recognised", "text_only_over_scan", "value_key"]
