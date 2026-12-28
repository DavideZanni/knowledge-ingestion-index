"""Lettura visiva di una pagina (spec I05, passo C di 03 §4.1) seguita dalla prova indipendente.

Una pagina per chiamata: immagine (renderer iniettato) più, se c'è, il testo PDFium. Il modello
risponde a schema (`VisualPageOutput`); `read_page` ne ricava un `PageText` con `source=visual`,
chiama `verify_evidence` (I03) e assegna l'esito. I guasti del modello diventano pagine `failed`;
configurazione ed errori imprevisti si propagano. Nessuna rete, nessun file, nessun log di
contenuto: solo numero di pagina, esito, codici e conteggi (RQ-09).

Costo: il livello testo nativo (righe, celle, intestazioni, barrato) viene inviato per intero, senza
tetto né deduplica; `detail["native_text_chars"]` ne dà la dimensione. Su pagine molto dense i
token in ingresso crescono con essa: la misura e l'eventuale tetto spettano a E6/I19.
"""

import logging
from collections import Counter
from collections.abc import Callable, Sequence

from pydantic import BaseModel, Field, field_validator

from ingestion.llm import (
    ModelImage,
    ModelMessage,
    ModelPermanentError,
    ModelRequest,
    ModelSchemaError,
    ModelSettings,
    ModelTemporaryError,
    ModelText,
    ModelUsage,
    call_context,
)
from ingestion.models import (
    Contract,
    PageOutcome,
    PageProfile,
    PageResult,
    PageSource,
    PageText,
    ReasonCode,
    StepVersion,
    TableCell,
    TextLine,
    TextSpan,
)
from ingestion.readers.pdf import line_key
from ingestion.verify.cross_read import CrossReader, reading_of_page_text
from ingestion.verify.evidence import (
    Claim,
    Finding,
    FindingKind,
    PageVerdict,
    verify_evidence,
)

logger = logging.getLogger(__name__)

STEP_NAME = "read_visual"
STEP_VERSION = "0.1.0"
PROMPT_VERSION = "visual_page.v1"
# v1 più le regole di tabella (archiviato: la run del 17/11 15:40 perdeva ancora il livello
# superiore delle intestazioni, es. GENX e LEAP sopra «MANUALE_1 Rev 1»).
_TABLE_ROWS_PROMPT_VERSION = "visual_page.v2"
# v1 con tabelle in due parti: intestazione per colonna, livello per livello, e righe di dati.
# Usato per le SP (documents.VISUAL_PROMPTS); schema `VisualTablePageOutput`.
TABLE_PROMPT_VERSION = "visual_page.v3"
PURPOSE = "visual_read"

SYSTEM_PROMPT = (
    "You transcribe one page of a technical document from its image. Copy the text exactly as "
    "printed: never correct, translate, complete or summarise. Put each table only in `tables` "
    "(table > row > cell, null for an empty cell) and never repeat its content in `lines`. Put "
    "running headers and footers only in `header_footer`, and struck-through text only in "
    "`deleted_text`. Everything else goes in `lines`, one printed line per item, in reading "
    "order. If a text layer is provided it may be incomplete or wrong: the image is the source."
)
TABLE_RULES = (
    " Tables: transcribe every column, from the left border of the table to its right border. "
    "A cell that is blacked out, redacted, covered or illegible is null, and the cells to its "
    "right are still transcribed: never stop a row or a table at such a cell. Give every row of "
    "a table one cell per column of its finest grid: the text of a cell spanning several columns "
    "goes in the first of them and the others are null, the text of a cell spanning several rows "
    "goes in the first of them, so every value stays under its own header. A header printed on "
    "several levels takes one row per level."
)
TABLE_HEADER_PROMPT = (
    "You transcribe one page of a technical document from its image. Copy the text exactly as "
    "printed: never correct, translate, complete or summarise. Put each table only in `tables` "
    "and never repeat its content in `lines`. Put running headers and footers only in "
    "`header_footer`, and struck-through text only in `deleted_text`. Everything else goes in "
    "`lines`, one printed line per item, in reading order. If a text layer is provided it may "
    "be incomplete or wrong: the image is the source."
    " Each table has `columns` and `rows`. `columns` has one item per column of the finest grid "
    "of the table, from its left border to its right border. Each item lists the header labels "
    "printed above that column, from the top header level down to the level just above the "
    "data, one entry per level; use null for a level that has no label above that column. A "
    "label spanning several columns is written in the first column it spans and is null in the "
    "others. Read every header level, including an upper level printed above only some of the "
    "columns or outside the frame of the lower level: never drop a level. `rows` holds only the "
    "data rows, one cell per column in the order of `columns`, null for an empty cell; the text "
    "of a cell spanning several rows goes in the first of them. A cell or label that is blacked "
    "out, redacted, covered or illegible is null, and the cells to its right are still "
    "transcribed: never stop a row or a table at such a cell."
)
SYSTEM_PROMPTS: dict[str, str] = {PROMPT_VERSION: SYSTEM_PROMPT,
                                  _TABLE_ROWS_PROMPT_VERSION: SYSTEM_PROMPT + TABLE_RULES,
                                  TABLE_PROMPT_VERSION: TABLE_HEADER_PROMPT}
# v3 più una regola sulle righe: la lettura v3 di una pagina Cleaning (prova mirata del 17/11,
# 16:57) ha tolto 12 righe su 22, tutte con le celle a destra oscurate o fuse in una fascia
# grigia oscurata. v3 resta invariato perché la persona ha accettato la lettura FPI con v3.
TABLE_ROWS_PROMPT_VERSION = "visual_page.v4"
TABLE_ROW_RULES = (
    " Every data row printed in the table is one item of `rows`, in order: keep a row whose "
    "other cells are all empty, blacked out or covered, and a row whose cells after the first "
    "ones are merged into one band (for example a grey cancellation band): the band text goes "
    "in the first column it spans, null when it is covered. Never skip, merge or summarise data "
    "rows."
)
SYSTEM_PROMPTS[TABLE_ROWS_PROMPT_VERSION] = TABLE_HEADER_PROMPT + TABLE_ROW_RULES

# --- Contratti ----------------------------------------------------------------------------------


class VisualPageOutput(BaseModel):
    """Risposta del modello: la pagina separata in corpo, tabelle, intestazioni e barrato."""

    lines: list[str]
    tables: list[list[list[str | None]]]
    header_footer: list[str]
    deleted_text: list[str]


class VisualTable(BaseModel):
    """Tabella con l'intestazione per colonna: `columns[c]` sono le etichette sopra la colonna
    c, dal livello più alto al più basso; `rows` le sole righe di dati."""

    columns: list[list[str | None]]
    rows: list[list[str | None]]

    def as_rows(self) -> list[list[str | None]]:
        """Intestazione allineata in basso (il livello più basso tocca i dati), poi i dati: ogni
        etichetta resta nella colonna sopra cui è stampata."""
        depth = max((len(c) for c in self.columns), default=0)
        padding: list[str | None] = [None]
        stacks = [padding * (depth - len(c)) + list(c) for c in self.columns]
        header = [[stack[level] for stack in stacks] for level in range(depth)]
        return [row for row in header if any(row)] + [list(r) for r in self.rows]


class VisualTablePageOutput(BaseModel):
    """Come `VisualPageOutput`, con le tabelle in forma `VisualTable` (TABLE_PROMPT_VERSION)."""

    lines: list[str]
    tables: list[VisualTable]
    header_footer: list[str]
    deleted_text: list[str]


TABLE_SCHEMA_PROMPTS = frozenset({TABLE_PROMPT_VERSION, TABLE_ROWS_PROMPT_VERSION})


class VisualReadSettings(Contract):
    """Impostazioni della lettura visiva: modello e versione del prompt."""

    model: ModelSettings
    dpi: int = Field(gt=0)  # scelta aperta (I19); il renderer iniettato deve rispettarla
    prompt_version: str = PROMPT_VERSION
    max_pages_per_call: int = Field(default=1, ge=1, le=1)  # solo una pagina per chiamata

    @field_validator("prompt_version")
    @classmethod
    def _known_prompt(cls, value: str) -> str:
        if value not in SYSTEM_PROMPTS:
            raise ValueError(f"unknown visual prompt {value}")
        return value

    @property
    def system_prompt(self) -> str:
        """Restituisce il testo del prompt di sistema della versione scelta."""
        return SYSTEM_PROMPTS[self.prompt_version]

    @property
    def output_schema(self) -> type[BaseModel]:
        """Restituisce lo schema della risposta attesa dal modello."""
        return (VisualTablePageOutput if self.prompt_version in TABLE_SCHEMA_PROMPTS
                else VisualPageOutput)


class VisualPageInput(Contract):
    """Pagina da leggere in modo visivo: numero e immagine."""

    page_number: int = Field(ge=1)
    profile: PageProfile
    reason: ReasonCode | None
    native_text: PageText | None = Field(repr=False)
    proof: PageText | None = Field(repr=False)
    layer_disagreement: list[str] = Field(default_factory=list, repr=False)
    claims: list[Claim] = Field(default_factory=list, repr=False)  # aggiunta a §3 (DI05-1)


class VisualPageReport(Contract):
    """Risultato della lettura visiva di una pagina, con i dati di controllo."""

    result: PageResult = Field(repr=False)
    findings: list[Finding] = Field(default_factory=list, repr=False)
    verdict: PageVerdict | None = Field(default=None, repr=False)
    detail: dict[str, str] = Field(default_factory=dict)  # kind, conteggi: mai contenuti
    usage: ModelUsage | None = None


# --- Costruzione del testo del modello (spec §5, regole 1-2 e 4) --------------------------------


def _norm(text: str) -> str:
    return " ".join(text.split()).casefold()


def _table_texts(tables: Sequence[Sequence[Sequence[str | None]]]) -> set[str]:
    """Celle e sequenze contigue di celle di una riga, come le ripeterebbe un testo di pagina."""
    out: set[str] = set()
    for table in tables:
        for row in table:
            cells = [c for c in (_norm(c) for c in row if c) if c]
            for i in range(len(cells)):
                for j in range(i, len(cells)):
                    run = cells[i:j + 1]
                    out.add(" ".join(run))
                    out.add(" | ".join(run))
    return out


def build_page_text(page_number: int, out: "VisualPageOutput | VisualTablePageOutput",
                    settings: VisualReadSettings) -> PageText:
    """Righe fuori tabella in `lines` (le ripetizioni di celle si tolgono), celle in `cells`.
    Una `VisualTable` diventa righe d'intestazione (un livello per riga) seguite dai dati."""
    tables = [t.as_rows() if isinstance(t, VisualTable) else t for t in out.tables]
    in_tables = _table_texts(tables)
    lines = [TextLine(text=t, bbox=None) for t in out.lines if _norm(t) not in in_tables]
    cells = [TableCell(table_index=ti, row=ri, col=ci, text=text, bbox=None)
             for ti, table in enumerate(tables)
             for ri, row in enumerate(table)
             for ci, text in enumerate(row) if text]
    return PageText(
        page_number=page_number, source=PageSource.visual,
        reader=StepVersion(name=STEP_NAME, version=f"{STEP_VERSION}+dpi{settings.dpi}"),
        lines=lines, cells=cells, header_footer=list(out.header_footer),
        deleted_text=[TextSpan(text=t, page_number=page_number, bbox=None)
                      for t in out.deleted_text],
        model=settings.model.model_id, prompt_version=settings.prompt_version)


def _layer_text(layer: PageText) -> str:
    """Tutto il livello testo (righe, celle, intestazioni, barrato): il modello lo ha visto,
    quindi `model_saw_text=True` è vero (scelta della persona, opzione a)."""
    parts = ["Text layer of this page (may be wrong):", *(ln.text for ln in layer.lines)]
    rows: dict[tuple[int, int], list[TableCell]] = {}
    for c in sorted(layer.cells, key=lambda c: (c.table_index, c.row, c.col)):
        rows.setdefault((c.table_index, c.row), []).append(c)
    if rows:
        parts.append("Table cells (one row per line):")
        parts.extend(" | ".join(c.text for c in row) for row in rows.values())
    if layer.header_footer:
        parts.append("Headers and footers:")
        parts.extend(layer.header_footer)
    if layer.deleted_text:
        parts.append("Struck-through text:")
        parts.extend(d.text for d in layer.deleted_text)
    return "\n".join(parts)


def _header_keys(item: "VisualPageInput") -> tuple[set[str], set[str]]:
    """Intestazioni note, già nel contratto: testi reali (prova e testo nativo, confronto con
    `_norm`) e chiavi delle righe ripetute del profilo (`line_key` di pdf.py: cifre come #)."""
    texts = []
    for layer in (item.proof, item.native_text):
        if layer is not None:
            texts.extend(layer.header_footer)
    return {k for k in (_norm(t) for t in texts) if k}, set(item.profile.repeated_lines)


def _headers_in_lines(item: "VisualPageInput", text: PageText, known: Sequence[Finding]
                      ) -> list[Finding]:
    """Regola 2: una riga di `lines` uguale a un'intestazione è un Finding anche se unica,
    perché il controllo di I03 conta le occorrenze e non il campo. Se I03 ha già un Finding su un
    dato della stessa riga (intestazione in `lines` e in `header_footer`), non si raddoppia.
    Un Finding copre la riga solo se è della stessa pagina e il suo valore è la riga intera o un
    token intero lungo (almeno 4 caratteri) della riga, normalizzati con `_norm`: valori brevi o
    comuni ("5" in "Page 5 of 7") e sottostringhe di parola non scartano il rilievo."""
    real, keys = _header_keys(item)

    def covers(f: Finding, line: str) -> bool:
        if not f.value or f.page_number != item.page_number:
            return False
        value, norm_line = _norm(f.value), _norm(line)
        return value == norm_line or (len(value) >= 4 and value in norm_line.split())

    return [Finding(kind=FindingKind.header_out_of_place, page_number=item.page_number,
                    value=ln.text, field_path=None, location=None)
            for ln in text.lines
            if (_norm(ln.text) in real or line_key(ln.text) in keys)
            and not any(covers(f, ln.text) for f in known)]


# --- Lettore ------------------------------------------------------------------------------------


class VisualReader:
    """Lettore che interpreta le pagine come immagini usando un modello."""

    def __init__(self, client, settings: VisualReadSettings, *,
                 render: Callable[[int], bytes], cross: CrossReader | None = None) -> None:
        self._client = client
        self._settings = settings
        self._render = render
        self._cross = cross  # D-115: seconda lettura delle pagine senza prova nativa

    def read_page(self, item: VisualPageInput) -> PageResult:
        """Legge una pagina; riceve la pagina, restituisce il risultato."""
        return self.read_page_report(item).result

    def read_pages(self, items: Sequence[VisualPageInput]) -> list[PageResult]:
        """Legge più pagine in ordine; restituisce la lista dei risultati."""
        return [self.read_page(i) for i in items]

    def read_page_report(self, item: VisualPageInput) -> VisualPageReport:
        """Legge una pagina; restituisce il risultato con i dati di controllo."""
        n = item.page_number
        self._check_input(item)
        request = self._request(item)
        sent = {} if item.native_text is None else {"native_text_chars": str(
            sum(len(b.text) for b in request.messages[0].blocks if isinstance(b, ModelText)))}
        try:
            with call_context(page=n):
                called = self._client.call_json(request, self._settings.output_schema)
        except ModelTemporaryError as exc:
            return self._failed(n, ReasonCode.model_unavailable, exc.kind, exc.calls, sent)
        except ModelPermanentError as exc:
            code = (ReasonCode.model_refused if exc.kind == "refusal"
                    else ReasonCode.model_request_rejected)
            return self._failed(n, code, exc.kind, exc.calls, sent)
        except ModelSchemaError as exc:
            return self._failed(n, ReasonCode.schema_invalid, "schema", exc.calls, sent)

        text = build_page_text(n, called.value, self._settings)
        dropped = len(called.value.lines) - len(text.lines)
        return self._judge(item, text, called.usage, dropped, sent)

    # --- interni ---

    @staticmethod
    def _check_input(item: VisualPageInput) -> None:
        n = item.page_number
        pages = [item.profile.page_number]
        for t in (item.proof, item.native_text):
            if t is not None:
                pages.append(t.page_number)
        if any(p != n for p in pages) or (
                item.proof is not None and item.proof.source != PageSource.native) or (
                item.native_text is not None and item.native_text.source != PageSource.native):
            raise ValueError(f"page {n}")  # solo il numero di pagina nel messaggio

    def _request(self, item: VisualPageInput) -> ModelRequest:
        blocks: list[ModelImage | ModelText] = [
            ModelImage(format="png", data=self._render(item.page_number))]
        if item.native_text is not None:
            blocks.append(ModelText(text=_layer_text(item.native_text)))
        return ModelRequest(system=self._settings.system_prompt, purpose=PURPOSE,
                            messages=[ModelMessage(role="user", blocks=blocks)])

    def _judge(self, item: VisualPageInput, text: PageText, usage: ModelUsage,
               dedup_dropped: int, sent: dict[str, str]) -> VisualPageReport:
        n = item.page_number
        proof = item.proof
        detail: dict[str, str] = dict(sent)
        verdict: PageVerdict | None = None
        findings: list[Finding] = []
        if dedup_dropped:
            detail["dedup_dropped"] = str(dedup_dropped)  # regola 4: righe uguali a celle
        model_empty = not (text.lines or text.cells or text.header_footer or text.deleted_text)
        if model_empty:
            detail["model_text"] = "empty"  # il controllo non vede ciò che manca del tutto
        cross_proven = False
        if proof is None or (not proof.lines and not proof.cells):
            # Mai `visual` pulita senza prova (RK-07): la seconda lettura concorde è la prova.
            cross = (self._cross.check(n, reading_of_page_text(text))
                     if self._cross is not None and not model_empty else None)
            cross_proven = cross is not None and cross.agree
            detail["proof"] = "cross_read" if cross_proven else "unavailable"
            if cross is not None:
                detail.update(cross.detail())
            reviewed = not cross_proven
        else:
            verdict = verify_evidence(
                n, proof, text, item.claims, model_saw_text=item.native_text is not None,
                layer_disagreement=item.layer_disagreement)
            findings = list(verdict.findings)
            reviewed = bool(findings) or model_empty
        misplaced = _headers_in_lines(item, text, findings)
        if misplaced:
            findings.extend(misplaced)
            detail["header_in_lines"] = str(len(misplaced))
            reviewed = True
        for kind, count in Counter(f.kind.value for f in findings).items():
            detail[f"finding.{kind}"] = str(count)
        if reviewed:
            result = PageResult(page_number=n, outcome=PageOutcome.needs_review,
                                reasons=[ReasonCode.fidelity_check_failed], text=text)
        else:
            result = PageResult(page_number=n,
                                outcome=PageOutcome.cross_checked if cross_proven
                                else PageOutcome.visual, reasons=[], text=text)
        self._log(n, result, detail, usage.calls, usage.input_tokens, usage.output_tokens)
        return VisualPageReport(result=result, findings=findings, verdict=verdict,
                                detail=detail, usage=usage)

    def _failed(self, n: int, code: ReasonCode, kind: str, calls: int,
                sent: dict[str, str]) -> VisualPageReport:
        result = PageResult(page_number=n, outcome=PageOutcome.failed, reasons=[code], text=None)
        detail = {"kind": kind, **sent}
        self._log(n, result, detail, calls, 0, 0)
        return VisualPageReport(
            result=result, detail=detail,
            usage=ModelUsage(input_tokens=0, output_tokens=0, calls=calls))

    @staticmethod
    def _log(n: int, result: PageResult, detail: dict[str, str], calls: int, tin: int,
             tout: int) -> None:
        logger.info("visual_page page=%d outcome=%s reasons=%s detail=%s calls=%d tokens=%d/%d",
                    n, result.outcome.value, ",".join(r.value for r in result.reasons),
                    sorted(detail.items()), calls, tin, tout)


def is_incomplete(results: Sequence[PageResult]) -> bool:
    """Il documento è incompleto se almeno una pagina è `failed` (03 §4.1 C)."""
    return any(r.outcome == PageOutcome.failed for r in results)


__all__ = [
    "PROMPT_VERSION", "TABLE_PROMPT_VERSION", "TABLE_ROWS_PROMPT_VERSION", "VisualPageInput",
    "VisualPageOutput", "VisualPageReport", "VisualReadSettings", "VisualReader", "VisualTable",
    "VisualTablePageOutput", "build_page_text", "is_incomplete",
]
