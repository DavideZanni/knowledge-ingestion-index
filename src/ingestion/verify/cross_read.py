"""Seconda lettura indipendente di una pagina senza prova nel livello testo (D-115).

Le pagine scansionate non hanno un livello testo con cui provare la trascrizione del modello, e
per RK-07 restavano sempre da rivedere. Qui un secondo modello, più economico (Haiku), trascrive
la stessa immagine senza vedere né la prima trascrizione né un livello testo; le due letture si
confrontano nei due versi su:

- i dati critici (numeri, codici, P/N, limiti: `extract_candidates` di I03), tutti;
- le parole distinte, con una copertura minima (`MIN_WORD_COVERAGE`, valore provvisorio).

Se concordano, la pagina vale come provata con esito `cross_checked`, distinto da una prova sul
testo nativo: gli errori di due modelli possono essere correlati (O-15). Se non concordano resta
da rivedere. Nei risultati ci sono solo conteggi; i valori in disaccordo stanno in `CrossVerdict`
(mai nei log né in `detail`).
"""

import logging
import re
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ingestion.extractors.repair_completeness import word_coverage, words_of
from ingestion.llm import (
    MODEL_FAILURES,
    ModelImage,
    ModelMessage,
    ModelRequest,
    ModelSettings,
    call_context,
    call_context_fields,
    failure_kind,
)
from ingestion.models import Contract, PageText
from ingestion.readers.cross_check import normalize_token
from ingestion.verify.evidence import extract_candidates
from ingestion.verify.numbers import holds_decimal, missing_measures, plain_numbers

logger = logging.getLogger(__name__)

PURPOSE = "cross_read"
# Come la prima lettura RN/RI (scrittura a mano, timbri e intestazioni ripetute a parte), con
# schema semplice e tollerante; righe della cornice nelle intestazioni, diametro unificato.
PROMPT_VERSION = "cross_read.v3"
# Provvisorio (come le soglie di 02 §9.3): quota di parole distinte di una lettura presenti
# nell'altra, nei due versi.
MIN_WORD_COVERAGE = 0.85
_SAMPLE = 5  # valori in disaccordo per pagina nel registro diagnostico della run

SYSTEM_PROMPT = (
    "You transcribe one page of a technical document from its image, for a check of another "
    "transcription. Copy every PRINTED or typed word, number, code, unit and symbol exactly as it "
    "appears: never correct, translate, complete or summarise; keep every language of a "
    "bilingual page. Do not transcribe handwriting (signatures, initials, handwritten dates or "
    "notes, ticks), rubber stamps or decorative logos. Put running headers and footers repeated "
    "on every page (classification banners, document codes in the page frame, 'SHEET x/y', "
    "'Page x of y') only in `header_footer`. Everything else goes in `lines`, one printed line per "
    "item, in reading order; write a table row as one line with its cells separated by ' | ', "
    "and the labels of a drawing as one line."
)

_DECIMAL_RE = re.compile(r"\d+[.,]\d+")
SWAP = str.maketrans({",": ".", ".": ","})  # punto e virgola dei decimali


_LIST_END_RE = re.compile(r'"\s*\]\s*,\s*"(?:header_footer"\s*:\s*\[\s*"?)?')


class CrossPageOutput(BaseModel):
    """Tollerante (run finale del 16/11: 30 risposte di Haiku fuori schema): campi in più
    ignorati, intestazioni facoltative, righe nulle tolte, testo unico diviso in righe."""

    model_config = ConfigDict(frozen=True, extra="ignore")

    lines: list[str]
    header_footer: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _closed_too_late(cls, data: Any) -> Any:
        """Il modello a volte scrive la fine dell'elenco dentro una riga («…text."],"SHEET 8/8»):
        da lì in poi sono le intestazioni."""
        lines = data.get("lines") if isinstance(data, dict) else None
        if not isinstance(lines, list):
            return data
        for n, line in enumerate(lines):
            parts = _LIST_END_RE.split(line, maxsplit=1) if isinstance(line, str) else []
            if len(parts) == 2:
                more = data.get("header_footer")
                frame = [_LIST_END_RE.sub(" ", str(v)) for v in (parts[1], *lines[n + 1:]) if v]
                return {**data, "lines": [*lines[:n], parts[0]],
                        "header_footer": [*frame, *(more if isinstance(more, list) else ())]}
        return data

    @field_validator("lines", "header_footer", mode="before")
    @classmethod
    def _as_lines(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.splitlines()
        if isinstance(value, list):
            return [str(v) for v in value if v is not None]
        return value


class CrossReadSettings(Contract):
    """Impostazioni della seconda lettura di controllo: modello e dpi."""
    model: ModelSettings
    dpi: int = Field(gt=0)


@dataclass(frozen=True)
class Reading:
    """Una lettura della pagina: il corpo, i cui dati si cercano nell'altra lettura, e tutto il
    testo (con intestazioni e, per RN/RI, righe di figura), in cui si cercano i dati dell'altra."""

    body: str
    full: str
    model: str = field(default="", compare=False)    # chi l'ha scritta
    written: str = field(default="", compare=False)  # riga per riga com'è sul foglio

    @property
    def lines(self) -> list[str]:
        """Le righe della pagina, con le tabelle una riga per riga."""
        return (self.written or self.full).splitlines()


@dataclass(frozen=True)
class CrossVerdict:
    """Verdetto del confronto tra due letture: se concordano e cosa manca in ciascuna."""
    agree: bool
    missing_in_second: list[str] = field(default_factory=list, repr=False)
    missing_in_first: list[str] = field(default_factory=list, repr=False)
    coverage: tuple[float | None, float | None] = (None, None)
    # Le parole che mancano, nei due versi come `coverage`, e quante sono in tutto.
    unseen: tuple[frozenset[str], frozenset[str]] = field(
        default=(frozenset(), frozenset()), repr=False, compare=False)
    words: tuple[int, int] = field(default=(0, 0), compare=False)
    failure: str | None = None   # tipo di guasto del secondo modello, se non ha risposto
    reading: Reading | None = field(default=None, repr=False, compare=False)  # la seconda lettura

    @property
    def enough_words(self) -> bool:
        """Le parole in comune bastano, nei due versi."""
        return _enough(self.coverage)

    def without_words(self, settled: Collection[str]) -> "CrossVerdict":
        """Il confronto senza le parole già decise."""
        first, second = (words - set(settled) for words in self.unseen)
        coverage = tuple(1 - len(left) / total if total else known for left, total, known in
                         zip((first, second), self.words, self.coverage, strict=True))
        return replace(self, unseen=(first, second), coverage=(coverage[0], coverage[1]))

    def detail(self) -> dict[str, str]:
        """Solo conteggi e codici: va nei report e nel record."""
        if self.failure is not None:
            return {"cross_read": f"failed:{self.failure}"}
        out = {"cross_read": "agree" if self.agree else "disagree",
               "cross_missing_in_second": str(len(self.missing_in_second)),
               "cross_missing_in_first": str(len(self.missing_in_first))}
        for name, value in zip(("cross_coverage_first", "cross_coverage_second"), self.coverage,
                               strict=True):
            if value is not None:
                out[name] = f"{value:.4f}"
        return out

    def diagnostic(self) -> dict[str, str]:
        """Per il registro diagnostico della run (D-18: testo ammesso nei log del progetto, mai in
        memoria persistente): i primi valori in disaccordo, per tarare il confronto."""
        return {**self.detail(),
                "sample_missing_in_second": " ; ".join(self.missing_in_second[:_SAMPLE]),
                "sample_missing_in_first": " ; ".join(self.missing_in_first[:_SAMPLE])}


_DASH = r"[-–—−]"
# Cornice della pagina che la prima lettura RN/RI omette per regola e Haiku a volte mette nel
# corpo: contatore della pagina («5/22», «SHEET 5/22»), codice del documento, logo del programma.
_FRAME_WORD_RE = re.compile(r"\b(sheet|foglio|page|pagina|blatt|seite)\b\s*\d", re.I)
_COUNTER_RE = re.compile(r"(?<![\d/.,])(\d{1,3})\s*/\s*\d{1,3}(?![\d/.,])")
_DOC_CODE_RE = re.compile(
    rf"\b(?:RN|RI)\s*{_DASH}\s*[A-Z]{{2,3}}\s*{_DASH}|\bEF\s?\d{{3}}[A-Z]\d{{3,4}}", re.I)
_LOGOS = frozenset({"EJ200", "CONSORZIO"})
_DIAMETER = str.maketrans({**dict.fromkeys("ΦφϕøØ⌀", "Ø"), "º": "°"})


def frame_line(line: str, page_number: int | None) -> bool:
    """Dice se la riga fa parte della cornice della pagina (loghi, codici, numeri)."""
    text = line.strip()
    if text.upper() in _LOGOS or _FRAME_WORD_RE.search(text) or _DOC_CODE_RE.search(text):
        return True
    return page_number is not None and any(
        int(m.group(1)) == page_number for m in _COUNTER_RE.finditer(text))


def reading_of_output(output: CrossPageOutput, page_number: int | None = None) -> Reading:
    """Le righe della cornice lette come corpo passano alle intestazioni: si cercano ancora
    nella prima lettura solo se lei le ha (mai richieste)."""
    body = [ln for ln in output.lines if not frame_line(ln, page_number)]
    frame = [ln for ln in output.lines if frame_line(ln, page_number)]
    return Reading(body="\n".join(body), full="\n".join([*body, *frame, *output.header_footer]))


def reading_of_page_text(text: PageText) -> Reading:
    """Prima lettura visiva (RDR, SP, DR): il corpo senza le intestazioni."""
    body = "\n".join([*(ln.text for ln in text.lines), *(c.text for c in text.cells),
                      *(d.text for d in text.deleted_text)])
    return Reading(body=body, full="\n".join([body, *text.header_footer]))


def _squash(text: str) -> str:
    # «l» minuscola e «I» maiuscola hanno la stessa forma in molti caratteri tipografici
    # (Ti-6Al-4V letto Ti-6AI-4V): si confrontano come uguali, come le forme del simbolo del
    # diametro (Φ, Ø, ⌀) e «º» con «°» (Nº2, N°2). Cifre e altre lettere restano distinte.
    text = text.replace("l", "I").translate(_DIAMETER)
    return "".join(normalize_token(text).split()).upper()


def _missing(source: str, other: str) -> list[str]:
    """Dati critici di `source` assenti da `other` (confronto senza spazi, separatore decimale
    indifferente), una volta per valore."""
    other = re.sub(r"<br\s*/?>|\*\*|\|", " ", other)
    other_sq = _squash(other)

    def there(token: str) -> bool:
        key = _squash(token)
        if not _DECIMAL_RE.fullmatch(key):
            return key in other_sq
        # «2.9» non è scritto dentro «12.96»: un decimale conta solo se è intero.
        return (holds_decimal(token, other)
                or re.search(rf"(?<!\d)(?<!\d[.,]){re.escape(key)}(?!\d)", other_sq) is not None)

    seen: set[str] = set()
    out: list[str] = []
    for token in extract_candidates(source):
        key = _squash(token)
        if key in seen:
            continue
        seen.add(key)
        if not there(token) and not there(token.translate(SWAP)):
            out.append(token)
    return out + missing_measures([source], [other])


def _plain(reading: Reading) -> Reading:
    """I numeri scritti in una forma sola, come nel controllo sul testo nativo."""
    return Reading(plain_numbers(reading.body), plain_numbers(reading.full))


def _enough(coverage: tuple[float | None, float | None]) -> bool:
    return all(c is None or c >= MIN_WORD_COVERAGE for c in coverage)


def _words_left(mine: str, theirs_all: str, theirs: str, mine_all: str) -> dict[str, Any]:
    one, two = words_of(mine), words_of(theirs)
    return {"unseen": (frozenset(one - words_of(theirs_all)), frozenset(two - words_of(mine_all))),
            "words": (len(one), len(two))}


def compare(first: Reading | str, second: Reading | str) -> CrossVerdict:
    """Concordanza delle due letture: i dati critici del corpo di ciascuna si trovano in tutto il
    testo dell'altra, e lo stesso per almeno `MIN_WORD_COVERAGE` delle parole."""
    a = _plain(first if isinstance(first, Reading) else Reading(first, first))
    b = _plain(second if isinstance(second, Reading) else Reading(second, second))
    # Pagina di soli disegni (RN/RI): il corpo è vuoto, si prova tutto il testo, etichette
    # comprese: altrimenti le due letture risultano in disaccordo solo per questo.
    if not a.body.strip():
        a = Reading(a.full, a.full)
    if not b.body.strip():  # Haiku ha messo tutto nelle intestazioni (SP, run finale)
        b = Reading(b.full, b.full)
    missing_second, missing_first = _missing(a.body, b.full), _missing(b.body, a.full)
    coverage = (word_coverage(b.full, [a.body]), word_coverage(a.full, [b.body]))
    empty = not a.body.strip() or not b.body.strip()
    return CrossVerdict(agree=not (missing_second or missing_first) and not empty
                        and _enough(coverage),
                        missing_in_second=missing_second, missing_in_first=missing_first,
                        coverage=coverage, **_words_left(a.body, b.full, b.body, a.full))


def majority(mine: Reading, others: Sequence[Reading]) -> CrossVerdict:
    """Una lettura contro le altre, dato per dato e parola per parola: ogni suo dato deve stare
    anche in un'altra, e non deve mancarle un dato che le altre hanno tutte; per le parole ne basta
    la quota di sempre. Se un'altra dice già lo stesso, basta."""
    verdicts = [compare(mine, other) for other in others]
    for verdict in verdicts:
        if verdict.agree or len(verdicts) == 1:
            return verdict
    texts = [_plain(other).full for other in others]
    alone = [value for value in verdicts[0].missing_in_second
             if all(value in v.missing_in_second for v in verdicts)]
    lacking = dict.fromkeys(value for v in verdicts for value in v.missing_in_first
                            if not any(_missing(value, text) for text in texts))
    common = set.intersection(*(set(re.findall(r"\w+", t.casefold())) for t in texts))
    coverage = (word_coverage("\n".join(texts), [_plain(mine).body or _plain(mine).full]),
                word_coverage(_plain(mine).full, [" ".join(common)]))
    return CrossVerdict(agree=not alone and not lacking and _enough(coverage),
                        missing_in_second=alone, missing_in_first=list(lacking),
                        coverage=coverage, **_words_left(
                            _plain(mine).body or _plain(mine).full, "\n".join(texts),
                            " ".join(common), _plain(mine).full))


def every_value(mine: Reading, others: Sequence[Reading]) -> CrossVerdict:
    """Come `majority`, ma basta che una sola delle altre letture abbia un dato in più: serve
    quando ogni dato si può andare a riguardare sul foglio."""
    verdict = majority(mine, others)
    theirs = dict.fromkeys(v for o in others for v in compare(mine, o).missing_in_first)
    return replace(verdict, missing_in_first=list(theirs), agree=verdict.enough_words
                   and not theirs and not verdict.missing_in_second)


class CrossReader:
    """Il secondo modello legge la sola immagine; `check` confronta con la prima lettura."""

    def __init__(self, client, settings: CrossReadSettings, *,
                 render: Callable[[int], bytes]) -> None:
        self._client = client
        self._settings = settings
        self._render = render

    @property
    def model_id(self) -> str:
        """Restituisce l'identificativo del modello usato per la seconda lettura."""
        return self._settings.model.model_id

    def check(self, page_number: int, first: Reading | str) -> CrossVerdict:
        """Rilegge la pagina con il modello e la confronta con la prima lettura."""
        return self.verdict(page_number, first, self.read(page_number))

    def read(self, page_number: int) -> Reading | str:
        """La seconda lettura, che non sa niente della prima: si può chiedere insieme a lei. Se il
        modello non risponde, il tipo di guasto."""
        request = ModelRequest(system=SYSTEM_PROMPT, purpose=PURPOSE, messages=[ModelMessage(
            role="user", blocks=[ModelImage(format="png", data=self._render(page_number))])])
        try:
            with call_context(page=page_number):
                called = self._client.call_json(request, CrossPageOutput)
        except MODEL_FAILURES as exc:
            return failure_kind(exc)
        return replace(reading_of_output(called.value, page_number), model=self.model_id)

    def verdict(self, page_number: int, first: Reading | str,
                second: Reading | str) -> CrossVerdict:
        """Il confronto con la seconda lettura, o il guasto che l'ha fermata."""
        verdict = (CrossVerdict(agree=False, failure=second) if isinstance(second, str)
                   else replace(compare(first, second), reading=second))
        logger.info("cross read", extra={**call_context_fields(), "page": page_number,
                                         **verdict.diagnostic()})
        return verdict


__all__ = [
    "MIN_WORD_COVERAGE", "PROMPT_VERSION", "CrossPageOutput", "CrossReadSettings", "CrossReader",
    "CrossVerdict", "Reading", "compare", "every_value", "majority", "reading_of_output",
    "reading_of_page_text",
]
