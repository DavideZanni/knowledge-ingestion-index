"""Il secondo sguardo su una pagina RN/RI rimasta in dubbio, dato per dato.

Rileggere la pagina intera fa sbagliare altrove. Qui si chiede solo il valore in dubbio, con la
pagina ingrandita a riquadri e il valore nascosto nella sua riga: chi risponde non sa che cosa era
stato letto. Vale quello che dicono due modelli diversi; se dicono tutti e due un'altra cosa, il
valore si corregge. Un dato saltato si aggiunge con una piccola correzione di riga, che non può
perdere niente di già scritto. Dopo ogni passo decide lo stesso controllo di sempre (`judge`).
Nei log mai valori.
"""

import logging
import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ingestion.extractors.repair_completeness import word_coverage, words_of
from ingestion.extractors.repair_verify import (
    ROW_KINDS,
    PageJudgement,
    row_values,
    value_key,
)
from ingestion.llm import (
    MODEL_FAILURES,
    SHORT_ANSWER,
    ModelImage,
    ModelMessage,
    ModelRequest,
    ModelText,
    call_context,
)
from ingestion.models import PageOutcome, PageText
from ingestion.readers.page_views import enlarged
from ingestion.readers.pdf import PageReadError
from ingestion.verify.cross_read import SWAP, CrossVerdict, Reading
from ingestion.verify.evidence import FindingKind, extract_candidates
from ingestion.verify.page_numbers import numbers_in

logger = logging.getLogger(__name__)

DOUBTS_VERSION = "doubts.v1"
_WHY = {FindingKind.row_missing: "riga che manca", FindingKind.field_misplaced: "riga da rivedere",
        FindingKind.header_out_of_place: "testata"}
COMPLETE_VERSION = "complete.v1"
PURPOSE = "repair_doubts"
NUMBERS_PURPOSE = "page_numbers"  # i numeri diversi dalla lettura di prima
MAX_GAPS = 40   # di più vuol dire che la pagina è letta male: un valore alla volta non serve
MAX_LINES = 25
ZOOM_GAPS, ZOOM_VIEWS = 8, 3
MOST_HIDDEN = 20  # valori nascosti in una domanda sola, per i numeri diversi da prima
QUICK_GAPS, QUICK_VIEWS = 15, 3   # di più, e rileggere la pagina intera costa uguale
KEEP_WORDS = 0.99
SAME_LINE = 0.6
TWICE = 0.8
_PROMPTS = Path(__file__).resolve().parents[3] / "prompts" / "repair"
NEAR_WORDS = 3  # con meno parole la riga da sola non dice dov'è
_NAMES_RE = re.compile(r"[^\W\d_]+|(?<![\d.,])\d+(?![\d.,])")
_WORD_RE = re.compile(r"[^\W\d_]{2,}")
_RUN_WORD_RE = re.compile(r"[^\W_]{2,}")
_BESIDE_RE = re.compile(r"[ .,'’&/-]{1,3}")


class _Answer(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")


class GapAnswer(_Answer):
    """Che cosa c'è scritto al posto di un valore nascosto."""

    gap: int
    value: str | None = None
    handwritten: bool = False
    image: int | None = None


class GapAnswers(_Answer):
    """La risposta del modello sui valori nascosti."""

    answers: list[GapAnswer] = Field(default_factory=list)


class LineEdit(_Answer):
    """Una riga riscritta, o righe nuove dopo quella."""

    line: int
    action: Literal["replace", "insert_after"]
    text: str


class LineEdits(_Answer):
    """La risposta del modello su quello che manca."""

    edits: list[LineEdit] = Field(default_factory=list)


@dataclass(frozen=True)
class Settled:
    """Che cosa hanno deciso due modelli diversi: `confirmed`, i valori scritti così sul foglio;
    `dismissed`, quelli di un'altra lettura che sul foglio non ci sono."""

    confirmed: frozenset[str] = field(default=frozenset(), repr=False)
    dismissed: frozenset[str] = field(default=frozenset(), repr=False)
    words: frozenset[str] = field(default=frozenset(), repr=False)   # parole decise

    def apply(self, verdict: CrossVerdict) -> CrossVerdict:
        """Il confronto tra le letture, tolti i valori già decisi."""
        mine = [v for v in verdict.missing_in_second if value_key(v) not in self.confirmed]
        theirs = [v for v in verdict.missing_in_first if value_key(v) not in self.dismissed]
        verdict = verdict.without_words(self.words)
        return replace(verdict, missing_in_second=mine, missing_in_first=theirs,
                       agree=verdict.agree or (not mine and not theirs and verdict.enough_words))


Judge = Callable[[str, Settled], PageJudgement]


@dataclass(frozen=True)
class _Gap:
    """Un valore nascosto in una riga della trascrizione (`mine`) o di un'altra lettura."""

    value: str
    lines: Sequence[str]
    row: int
    start: int
    end: int
    mine: bool

    @property
    def line(self) -> str:
        """La riga del valore."""
        return self.lines[self.row]

    def clean(self, answer: str | None) -> str | None:
        """La risposta senza la parola vicina, che a volte il modello ripete."""
        text = " ".join((answer or "").split())
        after = re.match(r"\s*([^\s|<]+)", self.line[self.end:])
        before = re.search(r"([^\s|>]+)\s*$", self.line[:self.start])
        if after and text.endswith(after[1]) and not self.value.endswith(after[1]):
            text = text[:-len(after[1])].strip()
        if before and text.startswith(before[1]) and not self.value.startswith(before[1]):
            text = text[len(before[1]):].strip()
        return text or None


def _same(one: str | None, other: str | None) -> bool:
    if not one or not other:
        return False
    if value_key(other) in {value_key(one), value_key(one.translate(SWAP))}:
        return True
    words = words_of(one)     # solo parole: virgole e maiuscole non contano
    return bool(words) and words == words_of(other) and not re.search(r"\d", one + other)


def places_of(line: str, value: str) -> list[tuple[int, int]]:
    """Dove la riga ha il valore, scritto così o con l'altro segno dei decimali."""
    forms = [value, value.translate(SWAP), re.sub(r"(?<!\d)0(?=[.,]\d)", "", value)]
    for form in dict.fromkeys(forms):
        left = r"(?<!\d)(?<!\d[.,])" if form[0].isdigit() else r"(?<!\w)"
        right = r"(?!\d)" if form[-1].isdigit() else r"(?!\w)"
        pattern = r"\s*".join(re.escape(part) for part in form.split())
        found = [m.span() for m in re.finditer(left + pattern + right, line)]
        if found:
            return found
    return []


def _gaps(values: Iterable[str], lines: Sequence[str], *, mine: bool) -> list[_Gap]:
    """I posti dei valori: tutti nella trascrizione, il primo in un'altra lettura."""
    gaps: list[_Gap] = []
    for value in dict.fromkeys(values):
        found = [_Gap(value, lines, n, start, end, mine)
                 for n, line in enumerate(lines) for start, end in places_of(line, value)]
        gaps += found if mine else found[:1]
    kept: list[_Gap] = []
    for gap in sorted(gaps, key=lambda g: g.start - g.end):  # il più lungo contiene gli altri
        if not any(gap.row == k.row and gap.start < k.end and k.start < gap.end for k in kept):
            kept.append(gap)
    return kept


def _runs(lines: Iterable[str], unseen: frozenset[str]) -> list[str]:
    """Le parole di `unseen` scritte una accanto all'altra, come un valore solo."""
    runs: list[str] = []
    for line in lines:
        start = end = None
        for word in _RUN_WORD_RE.finditer(line):
            new = word[0].casefold() in unseen
            if new and (start is None or not _BESIDE_RE.fullmatch(line[end:word.start()])):
                if start is not None:
                    runs.append(line[start:end])
                start = word.start()
            if new:
                end = word.end()
            elif start is not None:
                runs.append(line[start:end])
                start = None
        if start is not None:
            runs.append(line[start:end])
    return [run for run in dict.fromkeys(runs) if not re.search(r"\d", run)]


def _question(gaps: Mapping[int, _Gap]) -> str:
    """Le righe con i valori nascosti, con il loro numero. Per ritrovarle sul foglio: di una
    tabella la testata, di una riga con poche parole la riga prima e quella dopo, sempre senza i
    valori in dubbio."""
    hidden: dict[tuple[bool, int], str] = {}
    for n, gap in sorted(gaps.items(), key=lambda item: -item[1].start):
        line = hidden.get((gap.mine, gap.row), gap.line)
        hidden[gap.mine, gap.row] = f"{line[:gap.start]}[?{n}]{line[gap.end:]}"
    sources = {gap.mine: gap.lines for gap in gaps.values()}
    out = ["Lines of the page, with the hidden values:"]
    for (mine, row), line in sorted(hidden.items(), key=lambda item: (not item[0][0], item[0][1])):
        lines = sources[mine]
        out.append(f"- {line.strip()}")
        if line.lstrip().startswith("|"):
            top = row
            while top > 0 and lines[top - 1].lstrip().startswith("|"):
                top -= 1
            if top < row:
                out.append(f"  (table header: {hidden.get((mine, top), lines[top]).strip()})")
        elif len(_WORD_RE.findall(re.sub(r"\[\?\d+\]", " ", line))) < NEAR_WORDS:
            for name, step in (("line before", -1), ("line after", 1)):
                at = row + step
                while 0 <= at < len(lines) and not lines[at].strip():
                    at += step
                if 0 <= at < len(lines):
                    out.append(f"  ({name}: {hidden.get((mine, at), lines[at]).strip()})")
    return "\n".join(out)


def _keeps(old: str, new: str) -> bool:
    """La trascrizione corretta ha ancora tutti i dati e le parole di prima."""
    def data(text: str) -> set[str]:
        return {value_key(v) for v in extract_candidates(re.sub(r"<br\s*/?>|\*\*|\|", " ", text))}

    words = word_coverage(new, [old])
    return data(old) <= data(new) and (words is None or words >= KEEP_WORDS)


def _alike(line: str, other: str) -> bool:
    """Le due righe sono la stessa riga del foglio: hanno in comune quasi tutte le parole."""
    one, two = (set(_WORD_RE.findall(text.casefold())) for text in (line, other))
    return len(one & two) >= SAME_LINE * max(len(one), len(two))


def _twice(markdown: str, edits: Sequence[LineEdit]) -> bool:
    """Una riga nuova ha quasi le stesse parole di una che c'è già: andava corretta quella. Le
    sigle e i numeri interi contano: «Zone A» e «Zone B» sono due righe."""
    def words(line: str) -> set[str]:
        return set(_NAMES_RE.findall(line.casefold()))

    there = [words(line) for line in markdown.splitlines()]
    new = [words(line) for e in edits if e.action == "insert_after" for line in e.text.splitlines()]
    return any(one and two and len(one & two) >= TWICE * max(len(one), len(two))
               for one in new for two in there)


def _row_again(markdown: str, edits: Sequence[LineEdit], lost: Collection[str]) -> bool:
    """Una riga nuova è una che c'è già, senza il suo numero: andava corretta quella."""
    return any(_alike(line, new) and numbers_in(line) <= numbers_in(new) - set(lost)
               for e in edits if e.action == "insert_after"
               for new in e.text.splitlines() if _WORD_RE.search(new)
               for line in markdown.splitlines() if _WORD_RE.search(line))


def _edited(markdown: str, edits: Sequence[LineEdit]) -> str:
    """Il testo con le correzioni; una correzione fuori dalle righe non conta."""
    lines = markdown.splitlines()
    out: list[str] = [e.text for e in edits if e.action == "insert_after" and e.line == 0]
    for number, line in enumerate(lines, 1):
        here = [e for e in edits if e.line == number]
        out.append(next((e.text for e in here if e.action == "replace"), line))
        out += [e.text for e in here if e.action == "insert_after"]
    return "\n".join(out)


def _open(judged: PageJudgement) -> int:
    """Quanti dubbi restano."""
    cross = judged.cross
    letters = (0 if cross is None or cross.agree
               else 1 + len(cross.missing_in_first) + len(cross.missing_in_second)
               + (0 if cross.enough_words else sum(map(len, cross.unseen))))
    return len(judged.findings) + len(judged.omitted) + letters


def left_over(judged: PageJudgement) -> list[str]:
    """Che cosa resta in dubbio, dato per dato, per chi guarda la pagina."""
    out = [f"{_WHY.get(f.kind, 'non confermato')}: {f.value}" for f in judged.findings]
    out += [f"manca: {value}" for value in judged.omitted]
    if judged.cross is not None and not judged.cross.agree:
        out += left_over_readings(judged.cross)
    return list(dict.fromkeys(out))


def left_over_readings(cross: CrossVerdict) -> list[str]:
    """Come `left_over`, per due letture che non dicono lo stesso."""
    out = [f"non confermato: {value}" for value in cross.missing_in_second]
    out += [f"manca: {value}" for value in cross.missing_in_first]
    if not cross.enough_words:
        out += [f"parole non confermate: {' '.join(sorted(cross.unseen[0]))}",
                f"parole che mancano: {' '.join(sorted(cross.unseen[1]))}"]
    return list(dict.fromkeys(out))


def _in_doubt(judged: PageJudgement) -> bool:
    return judged.result.outcome is PageOutcome.needs_review


class CloserLook:
    """Due modelli diversi guardano da vicino i dati in dubbio. `first` è quello che costa meno: si
    chiede prima a lui, e l'altro guarda solo i riquadri dove il primo ha trovato i valori."""

    def __init__(self, first: tuple[str, Any], other: tuple[str, Any], *,
                 views: Callable[[int], Sequence[ModelImage]]) -> None:
        self._first, self._other = first, other
        self._views = views

    def settle(self, page: int, judged: PageJudgement, judge: Judge, *, writer: str,
               others: Sequence[Reading], proof: PageText | None,
               quick: bool = False) -> tuple[PageJudgement, bool]:
        """Il giudizio dopo il secondo sguardo (quello di prima se non si è deciso niente), e se
        manca ancora un dato che due modelli hanno visto sul foglio. `writer`: il modello che ha
        scritto la trascrizione; `others`: le letture degli altri; `quick`: solo se costa poco."""
        before, printed = _open(judged), frozenset[str]()
        try:
            with call_context(page=page):
                views = list(self._views(page))
                judged, settled, printed = self._values(judged, judge, writer, others, views,
                                                       quick)
                judged = self._complete(judged, judge, settled, views,
                                        lambda now: _lacking(now, others, proof, printed),
                                        (self._first,) if quick else (self._first, self._other))
        except (*MODEL_FAILURES, PageReadError) as exc:
            logger.warning("closer look page=%d failed error_type=%s", page, type(exc).__name__)
        logger.info("closer look page=%d doubts=%d left=%d", page, before,
                    _open(judged) if _in_doubt(judged) else 0)
        missing = judged.cross.missing_in_first if judged.cross is not None else []
        return judged, any(value_key(value) in printed for value in missing)

    def read_hidden(self, page: int, asked: Sequence[tuple[str, Sequence[str], bool]]
                    ) -> list[tuple[GapAnswer | None, GapAnswer | None]]:
        """Che cosa leggono i due modelli al posto di ogni valore, nascosto nella sua riga. Di ogni
        valore si danno le righe della lettura che lo ha e se è quella di adesso. Dove non dicono
        lo stesso guardano ancora una volta, più da vicino."""
        gaps = _hidden(asked)
        one: dict[int, GapAnswer] = {}
        two: dict[int, GapAnswer] = {}

        def apart() -> dict[int, _Gap]:
            return {n: gap for n, gap in gaps.items() if n in two and not _agree(
                gap, one.get(n), two[n])}

        with call_context(page=page):
            views = list(self._views(page)) if gaps else []
            for some in _in_groups(gaps, MOST_HIDDEN):
                seen = self._ask(self._first[1], DOUBTS_VERSION, views, _question(some), GapAnswers,
                                 NUMBERS_PURPOSE)
                near = _worth(seen, len(some), views)
                checked = self._ask(self._other[1], DOUBTS_VERSION, near, _question(some),
                                    GapAnswers, NUMBERS_PURPOSE)
                one |= {a.gap: a for a in seen.answers if a.gap in some}
                two |= {a.gap: a for a in checked.answers if a.gap in some}
                still = {n: gap for n, gap in apart().items() if n in some}
                where = _worth(GapAnswers(answers=[two[n] for n in still]), len(still), near)
                if still and len(where) <= ZOOM_VIEWS:
                    parts = [part for view in where for part in enlarged(view)]
                    for client, answers in ((self._first[1], one), (self._other[1], two)):
                        again = self._ask(client, DOUBTS_VERSION, parts, _question(still),
                                          GapAnswers, NUMBERS_PURPOSE)
                        answers |= {a.gap: a for a in again.answers if a.gap in still}

        def clean(n: int, answers: Mapping[int, GapAnswer]) -> GapAnswer | None:
            found = answers.get(n)
            return found and found.model_copy(update={"value": gaps[n].clean(found.value)})

        return [(clean(n, one), clean(n, two)) for n in range(1, len(asked) + 1)]

    def put_back(self, page: int, markdown: str, rows: Sequence[str], lost: Collection[str]
                 ) -> str | None:
        """La trascrizione con i numeri di `lost`, che due modelli hanno visto sul foglio, rimessi
        al loro posto; `rows` sono le righe che li avevano. Niente se nessuno dei due ci riesce."""
        with call_context(page=page):
            views = list(self._views(page))
            for client in (self._first[1], self._other[1]):
                edits = self._missing_rows(client, views, markdown, rows, NUMBERS_PURPOSE)
                written = _edited(markdown, edits)
                there, before = numbers_in(written), numbers_in(markdown)
                if (edits and set(lost) <= there <= before | set(lost)
                        and _keeps(markdown, written) and not _row_again(markdown, edits, lost)):
                    return written
        return None

    def _missing_rows(self, client: Any, views: Sequence[ModelImage], markdown: str,
                      missing: Sequence[str], purpose: str = PURPOSE) -> list[LineEdit]:
        numbered = "\n".join(f"{n}: {line}" for n, line in enumerate(markdown.splitlines(), 1))
        text = (f"Transcription:\n{numbered}\n\nPrinted on the page but missing or in the "
                "wrong place:\n" + "\n".join(f"- {line}" for line in missing))
        return self._ask(client, COMPLETE_VERSION, views, text, LineEdits, purpose).edits

    def _ask[T: BaseModel](self, client: Any, prompt: str, views: Sequence[ModelImage],
                           text: str, schema: type[T], purpose: str = PURPOSE) -> T:
        request = ModelRequest(
            system=(_PROMPTS / f"{prompt}.md").read_text(encoding="utf-8"), purpose=purpose,
            answer_tokens=SHORT_ANSWER,
            messages=[ModelMessage(role="user", blocks=[*views, ModelText(text=text)])])
        return client.call_json(request, schema).value

    def _values(self, judged: PageJudgement, judge: Judge, writer: str,
                others: Sequence[Reading], views: Sequence[ModelImage], quick: bool
                ) -> tuple[PageJudgement, Settled, frozenset[str]]:
        """I valori che un'altra lettura o il testo del PDF non confermano. Con il giudizio nuovo
        torna quello che è deciso, e i dati di altre letture che sul foglio ci sono davvero."""
        nothing = judged, Settled(), frozenset[str]()
        lines = judged.markdown.splitlines()
        cross = judged.cross
        doubts = [f.value for f in judged.findings if f.kind is FindingKind.token_not_in_proof]
        doubts += [value for f in judged.findings if f.kind is FindingKind.header_out_of_place
                   for value in extract_candidates(f.value)]
        theirs: Sequence[str] = ()
        if cross is not None and not cross.agree:
            doubts, theirs = [*doubts, *cross.missing_in_second], cross.missing_in_first
        read = [line for other in others for line in other.lines]
        most = QUICK_GAPS if quick else MAX_GAPS
        for f in judged.findings:
            # Una riga che non torna, ma i suoi dati ci sono tutti: si guarda se ognuno sta davvero
            # nella riga dove la trascrizione l'ha messo.
            data = row_values(f) if f.kind in ROW_KINDS else []
            if data and all(any(places_of(line, v.strip()) for line in lines) for v in data):
                more = [*doubts, *(v.strip() for v in data)]
                doubts = more if len(_gaps(more, lines, mine=True)) <= most else doubts
        gaps = [*_gaps(doubts, tuple(lines), mine=True), *_gaps(theirs, read, mine=False)]
        if cross is not None and not cross.enough_words:
            # Parole che ha una lettura sola. Dove c'è già un valore nascosto basta quello: con
            # troppi vuoti la riga non si ritrova più.
            asked = {(gap.mine, gap.row) for gap in gaps}
            gaps += [gap for mine, source, unseen in (
                (True, tuple(lines), cross.unseen[0]), (False, read, cross.unseen[1]))
                for gap in _gaps(_runs(source, unseen), source, mine=mine)
                if (mine, gap.row) not in asked]
        if not gaps or len(gaps) > most:
            return nothing
        numbered = dict(enumerate(gaps, 1))
        question = _question(numbered)
        seen = self._ask(self._first[1], DOUBTS_VERSION, views, question, GapAnswers)
        near = _worth(seen, len(gaps), views)
        if quick and len(near) > QUICK_VIEWS:
            return nothing
        checked = self._ask(self._other[1], DOUBTS_VERSION, near, question, GapAnswers)
        one = {a.gap: a for a in seen.answers}
        two = {a.gap: a for a in checked.answers}

        def by_hand(number: int) -> bool:
            return number in one and number in two and all(
                x[number].handwritten or not x[number].value for x in (one, two))

        # Dove non sono d'accordo, quello che costa meno guarda di nuovo, solo lì, senza sapere che
        # cosa ha detto l'altro: vale solo se adesso dicono lo stesso.
        apart = {n: gap for n, gap in numbered.items() if n in two and not by_hand(n) and not
                 _same(*(gap.clean(x[n].value) if n in x else None for x in (one, two)))}
        if apart:
            where = _worth(GapAnswers(answers=[two[n] for n in apart]), len(apart), near)
            again = self._ask(self._first[1], DOUBTS_VERSION, where, _question(apart), GapAnswers)
            for answer in again.answers:
                gap, before = apart.get(answer.gap), one.get(answer.gap)
                if gap is None:
                    continue
                one[answer.gap] = answer
                if before is not None and not by_hand(answer.gap) and not _same(
                        gap.clean(answer.value), gap.clean(two[answer.gap].value)):
                    one[answer.gap] = before
        still = {n: gap for n, gap in apart.items() if not by_hand(n) and not _same(
            *(gap.clean(x[n].value) if n in x else None for x in (one, two)))}
        if not quick and 0 < len(still) <= ZOOM_GAPS:
            # L'ultima volta: lo stesso riquadro diviso in quattro e ingrandito.
            where = _worth(GapAnswers(answers=[two[n] for n in still]), len(still), near)
            parts = [part for view in where[:ZOOM_VIEWS] for part in enlarged(view)]
            last = [{a.gap: a for a in self._ask(client, DOUBTS_VERSION, parts, _question(still),
                                                 GapAnswers).answers}
                    for client in (self._first[1], self._other[1])]
            for n, gap in still.items():
                now = [x[n] for x in last if n in x]
                if len(now) == 2 and _same(*(gap.clean(a.value) for a in now)):
                    one[n], two[n] = now

        def said(number: int, gap: _Gap) -> list[str | None]:
            return [gap.clean(x[number].value) if number in x else None for x in (one, two)]

        def here(value: str | None, gap: _Gap) -> bool:
            return value is not None and any(places_of(line, value) and _alike(line, gap.line)
                                             for line in lines)

        words: set[str] = set()
        sure: dict[str, bool] = {}   # valore scritto → tutti i suoi posti sono decisi
        fixes: list[tuple[_Gap, str]] = []
        for number, gap in enumerate(gaps, 1):
            if not gap.mine:
                continue
            answers = said(number, gap)
            both = answers[1] if _same(*answers) else None
            right = both is not None and _same(both, gap.value)
            seen_by_another = any(_same(answer, gap.value) for name, answer in zip(
                (self._first[0], self._other[0]), answers, strict=True) if name != writer)
            fixed = both is not None and not right and _looks_like(gap.value, both)
            if both is not None and fixed:
                fixes.append((gap, both))
            elif both is None and all(answers) and by_hand(number):
                fixed = True      # scritto a mano e letto in due modi: non si trascrive
                fixes.append((gap, ""))
            key = value_key(gap.value)
            sure[key] = sure.get(key, True) and (right or fixed or (
                both is None and seen_by_another))
        confirmed = {key for key, all_sure in sure.items() if all_sure}
        for gap, value in sorted(fixes, key=lambda fix: -fix[0].start):
            if value_key(gap.value) in confirmed:
                row = lines[gap.row]
                lines[gap.row] = f"{row[:gap.start]}{value}{row[gap.end:]}"
                if value:
                    confirmed.add(value_key(value))
                    words |= words_of(value)
        words |= {word for gap in gaps if gap.mine and value_key(gap.value) in confirmed
                  for word in words_of(gap.value)}

        dismissed, printed = set(), set()   # i dati che ha solo un'altra lettura
        lonely = {value for value in theirs if len(others) > 1 and sum(
            any(places_of(line, value) for line in other.lines) for other in others) == 1}
        for number, gap in enumerate(gaps, 1):
            if gap.mine:
                continue
            answers = said(number, gap)
            if by_hand(number):
                dismissed.add(value_key(gap.value))    # sul foglio non c'è, o è scritto a mano
            elif _same(*answers) and _same(answers[1], gap.value):
                printed.add(value_key(gap.value))
            elif _same(*answers) and here(answers[1], gap):
                dismissed.add(value_key(gap.value))    # l'altra ha letto male: qui è giusto
            elif gap.value in lonely and any(here(a, gap) for a in answers) and not any(
                    _same(answer, gap.value) for answer in answers):
                dismissed.add(value_key(gap.value))    # l'ha visto una volta sola e nessun altro
        words |= {word for gap in gaps if not gap.mine and value_key(gap.value) in dismissed
                  for word in words_of(gap.value)}
        settled = Settled(frozenset(confirmed), frozenset(dismissed), frozenset(words))
        after = judge("\n".join(lines), settled)
        if _in_doubt(after) and _open(after) >= _open(judged):
            return judged, Settled(), frozenset(printed)
        return after, settled, frozenset(printed)

    def _complete(self, judged: PageJudgement, judge: Judge, settled: Settled,
                  views: Sequence[ModelImage],
                  lacking: Callable[[PageJudgement], list[str]],
                  clients: Sequence[tuple[str, Any]]) -> PageJudgement:
        """I dati saltati: prima li mette il modello che costa meno, poi l'altro se non basta."""
        for _name, client in clients:
            missing = lacking(judged) if _in_doubt(judged) else []
            if not missing or len(missing) > MAX_LINES:
                break
            edits = self._missing_rows(client, views, judged.markdown, missing)
            markdown = _edited(judged.markdown, edits)
            if (not edits or _twice(judged.markdown, edits)
                    or not _keeps(judged.markdown, markdown)):
                continue
            after = judge(markdown, settled)
            if not _in_doubt(after) or _open(after) < _open(judged):
                judged = after
        return judged


def _hidden(asked: Sequence[tuple[str, Sequence[str], bool]]) -> dict[int, _Gap]:
    """Il primo posto di ogni valore. Se nella sua riga c'è due volte, l'altra si copre: chi
    guarda leggerebbe lì la risposta."""
    sides = {mine: list(lines) for _value, lines, mine in asked}
    places: dict[int, _Gap] = {}
    for n, (value, lines, mine) in enumerate(asked, 1):
        for gap in _gaps([value], tuple(lines), mine=False):
            places[n] = gap
            for start, end in places_of(gap.line, value):
                if start != gap.start:
                    row = sides[mine][gap.row]
                    sides[mine][gap.row] = f"{row[:start]}{'?' * (end - start)}{row[end:]}"
    return {n: replace(gap, mine=asked[n - 1][2], lines=tuple(sides[asked[n - 1][2]]))
            for n, gap in places.items()}


def _in_groups(gaps: Mapping[int, _Gap], most: int) -> list[dict[int, _Gap]]:
    """I valori in gruppi, senza dividere una riga: di un valore vicino si vedrebbe la risposta."""
    rows: dict[tuple[bool, int], dict[int, _Gap]] = {}
    for n, gap in gaps.items():
        rows.setdefault((gap.mine, gap.row), {})[n] = gap
    groups: list[dict[int, _Gap]] = []
    for row in rows.values():
        if not groups or len(groups[-1]) + len(row) > most:
            groups.append({})
        groups[-1] |= row
    return groups


def _agree(gap: _Gap, one: GapAnswer | None, two: GapAnswer | None) -> bool:
    """I due modelli dicono lo stesso: lo stesso valore, o tutti e due che lì non c'è."""
    if one is None or two is None:
        return False
    answers = gap.clean(one.value), gap.clean(two.value)
    return answers == (None, None) or _same(*answers)


def same_value(one: str | None, other: str | None) -> bool:
    """Lo stesso valore, anche con l'altro segno dei decimali."""
    return _same(one, other)


def _worth(seen: GapAnswers, gaps: int, views: Sequence[ModelImage]) -> list[ModelImage]:
    """I riquadri dove il primo modello ha trovato i valori; tutti, se di uno non lo dice."""
    at = {a.gap: a.image or 0 for a in seen.answers if a.value}
    if len(at) < gaps or not all(1 <= image <= len(views) for image in at.values()):
        return list(views)
    return [views[n - 1] for n in sorted(set(at.values()))]


def _looks_like(old: str, new: str) -> bool:
    """La correzione è un valore dello stesso genere, non una frase."""
    return (len(new) <= 2 * len(old) + 6 and not re.search(r"[|\n]|\[\?", new)
            and any(c.isdigit() for c in new) == any(c.isdigit() for c in old))


def _lacking(judged: PageJudgement, others: Sequence[Reading], proof: PageText | None,
             printed: frozenset[str]) -> list[str]:
    """Le righe stampate con i dati che mancano: dal testo del PDF, o da un'altra lettura quando
    due modelli diversi hanno visto quel dato sul foglio."""
    rows: list[str] = [f.value for f in judged.findings if f.kind in ROW_KINDS]
    if proof is not None:
        cells: dict[tuple[int, int], list[str]] = {}
        for cell in sorted(proof.cells, key=lambda c: (c.table_index, c.row, c.col)):
            cells.setdefault((cell.table_index, cell.row), []).append(" ".join(cell.text.split()))
        written = [*(" | ".join(row) for row in cells.values()), *(ln.text for ln in proof.lines)]
        wanted: Sequence[str] = judged.omitted
    else:
        written = [line.strip() for other in others for line in other.lines]
        cross = judged.cross
        wanted = [] if cross is None else [
            v for v in [*cross.missing_in_first, *_runs(written, cross.unseen[1])]
            if value_key(v) in printed]
    rows += [next((line for line in written if value_key(value) in value_key(line)), value)
             for value in wanted]
    return list(dict.fromkeys(rows))


__all__ = ["DOUBTS_VERSION", "CloserLook", "GapAnswers", "Judge", "LineEdits", "Settled",
           "left_over_readings",
           "left_over"]
