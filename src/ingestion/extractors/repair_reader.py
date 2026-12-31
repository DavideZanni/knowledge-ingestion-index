"""Lettore di pagina di RN e RI (spec I09 §2.1-2.3, DI09-1 C, DI09-2 A, DI09-3 A).

Una chiamata al modello per pagina (immagine più, se c'è, il livello testo), risposta a schema con
la trascrizione in `markdown`. Il giudizio di fedeltà è di `repair_verify`. I guasti del modello
diventano pagine `failed` con il loro `ReasonCode` (limiti di I04, nessuna eccezione locale: una
risposta fuori schema dopo la riprova di I04 è `schema_invalid`, mai recuperata in silenzio);
configurazione ed errori imprevisti si propagano. Nei log solo pagina, esito, codici, conteggi.
"""

import logging
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from ingestion.extractors.repair_doubts import CloserLook, Settled, left_over
from ingestion.extractors.repair_verify import (
    PageJudgement,
    ParsedMarkdown,
    judge_page,
    parse_markdown,
    text_is_no_proof,
    text_may_be_recognised,
    value_key,
)
from ingestion.llm import (
    MODEL_FAILURES,
    ModelImage,
    ModelMessage,
    ModelRequest,
    ModelSettings,
    ModelText,
    ModelUsage,
    call_context,
    failure_kind,
    failure_reason,
)
from ingestion.models import (
    Contract,
    GlyphHealth,
    PageOutcome,
    PageProfile,
    PageResult,
    PageText,
    ReasonCode,
    StepVersion,
)
from ingestion.pages import map_pages, together
from ingestion.readers.visual import check_layers, layer_parts, page_result
from ingestion.verify.cross_read import (
    CrossReader,
    CrossVerdict,
    Reading,
    every_value,
    majority,
)
from ingestion.verify.evidence import Finding
from ingestion.verify.page_numbers import numbers_in

logger = logging.getLogger(__name__)

STEP_NAME = "read_repair"
STEP_VERSION = "0.1.0"
PROMPT_VERSION = "repair_page.v1"
# Pagine con testo nativo sano e quasi senza immagini, quando si sceglie di non inviare l'immagine.
TEXT_PROMPT_VERSION = "repair_page_text.v1"
TEXT_ONLY_MAX_IMAGE_COVER = 0.1
PURPOSE = "repair_page"
_PROMPTS_DIR = Path(__file__).resolve().parents[3] / "prompts" / "repair"


def load_prompt(version: str = PROMPT_VERSION) -> str:
    """Testo di sistema della versione; versione sconosciuta → FileNotFoundError."""
    return (_PROMPTS_DIR / f"{version}.md").read_text(encoding="utf-8")


# --- Contratti ----------------------------------------------------------------------------------


class RepairPageOutput(BaseModel):
    """Risposta del modello (spec §2.2)."""

    page_role: Literal["cover", "content", "table", "figure", "issue_record", "distribution",
                       "other"]
    document_code: str | None
    document_type: Literal["RN", "EF", "OTHER"] | None
    issue: str | None
    title: str | None
    issuer: str | None
    part_numbers: list[str]
    handwriting_present: bool
    illegible_count: int = Field(ge=0)
    markdown: str


class RepairReadSettings(Contract):
    """Impostazioni di lettura delle pagine di riparazione: modello, dpi e versione prompt."""
    model: ModelSettings
    dpi: int = Field(gt=0)  # provvisorio come in I05; il renderer iniettato deve rispettarlo
    prompt_version: str = PROMPT_VERSION
    # False: le pagine `text_only_page` vanno al modello senza immagine (TEXT_PROMPT_VERSION).
    image_for_native_pages: bool = True


def text_only_page(item: "RepairPageInput") -> bool:
    """Pagina leggibile dal solo testo: livello testo presente e sano, quasi nessuna immagine
    (timbri, firme e figure sono immagini), testo non disegnato a vettori."""
    return text_layer_is_good(item) and item.profile.image_cover <= TEXT_ONLY_MAX_IMAGE_COVER


def text_layer_is_good(item: "RepairPageInput") -> bool:
    """Il testo del PDF c'è, i suoi caratteri sono sani e non è disegnato a vettori."""
    p = item.profile
    return (item.native_text is not None and p.has_text and p.glyph_health is GlyphHealth.ok
            and not p.vector_text)


class RepairPageInput(Contract):
    """Dati in ingresso per leggere una pagina: numero, profilo e testo di prova."""
    page_number: int = Field(ge=1)
    profile: PageProfile = Field(repr=False)
    proof: PageText | None = Field(default=None, repr=False)
    native_text: PageText | None = Field(default=None, repr=False)
    reason: ReasonCode | None = None
    frame: frozenset[str] = Field(default=frozenset(), repr=False)  # `page_frame` del documento
    stamped: list[str] = Field(default_factory=list, repr=False)  # testo sopra una scansione
    page_count: int | None = None


class RepairPageMeta(Contract):
    """Metadati di una pagina letta: ruolo, codice e tipo del documento."""
    page_role: str
    document_code: str | None
    document_type: str | None
    issue: str | None
    title: str | None = Field(repr=False)
    issuer: str | None = Field(repr=False)
    part_numbers: list[str]
    handwriting_present: bool
    illegible_count: int


class RepairPageReport(Contract):
    """Esito della lettura di una pagina: risultato, markdown e metadati."""
    result: PageResult = Field(repr=False)
    markdown: str | None = Field(default=None, repr=False)
    meta: RepairPageMeta | None = Field(default=None, repr=False)
    findings: list[Finding] = Field(default_factory=list, repr=False)
    omitted: list[str] = Field(default_factory=list, repr=False)  # valori: mai nei log
    detail: dict[str, str] = Field(default_factory=dict)          # kind, conteggi: mai contenuti
    usage: ModelUsage | None = None


FromPdf = Callable[[RepairPageInput], tuple[RepairPageReport | None, str]]
# Che cosa si sa della lettura, non del giudizio: resta anche se la pagina si giudica di nuovo.
_READING_DETAILS = frozenset({"native_text_chars", "image_sent", "read_again"})
_NO_USAGE = ModelUsage(input_tokens=0, output_tokens=0, calls=0)


def _layer_text(layer: PageText) -> str:
    return "\n".join(layer_parts(
        "Text layer of this page (reliable for characters, not for layout):", layer))


class RepairReader:
    """Legge le pagine dei documenti di riparazione con il modello e la doppia lettura. `again`:
    un lettore con un modello più bravo, che rilegge solo le pagine rimaste in dubbio. `from_pdf`:
    la pagina presa dal testo del PDF, oppure niente e il motivo per cui serve il modello.
    `closer`: il secondo sguardo sui singoli dati delle pagine che restano in dubbio."""
    def __init__(self, client, settings: RepairReadSettings, *,
                 render: Callable[[int], bytes], cross: CrossReader | None = None,
                 pages_at_once: int = 1, again: "RepairReader | None" = None,
                 from_pdf: "FromPdf | None" = None, closer: CloserLook | None = None) -> None:
        self._client = client
        self._pages_at_once = pages_at_once
        self._again = again
        self._from_pdf = from_pdf
        self._closer = closer
        self._settings = settings
        self._render = render
        self._cross = cross  # D-115: seconda lettura delle pagine senza prova nativa
        self._system = load_prompt(settings.prompt_version)
        self._text_system = (None if settings.image_for_native_pages
                             else load_prompt(TEXT_PROMPT_VERSION))
        self._step = StepVersion(name=STEP_NAME,
                                 version=f"{STEP_VERSION}+dpi{settings.dpi}")

    def read_page(self, item: RepairPageInput) -> PageResult:
        """Legge una pagina e restituisce solo il suo PageResult."""
        return self.read_page_report(item).result

    def read_pages(self, items: Sequence[RepairPageInput]) -> list[RepairPageReport]:
        """Legge più pagine e restituisce un report per ciascuna."""
        return map_pages(self.read_page_report, items, self._pages_at_once)

    def read_page_report(self, item: RepairPageInput) -> RepairPageReport:
        """Legge una pagina e restituisce il report completo (risultato, markdown, metadati)."""
        why = ""
        if self._from_pdf is not None:
            native, why = self._from_pdf(item)
            if native is not None:
                self._log(item.page_number, native.result, native.detail, _NO_USAGE)
                return native
            logger.info("repair_page page=%d needs the model why=%s", item.page_number, why)
        report, readings = self._read(item, ())
        if (self._closer is not None and self._again is not None and item.proof is not None
                and "proof" not in report.detail
                and report.result.outcome is PageOutcome.needs_review):
            # Chiedere solo i dati in dubbio costa meno che rileggere la pagina; se non basta, si
            # riparte dalla lettura di prima. Una scansione si rilegge sempre: lì solo un altro
            # modello vede quello che le prime due letture hanno sbagliato allo stesso modo.
            quick = self._look_closer(self._closer, item, report, readings, quick=True)
            if quick.result.outcome is not PageOutcome.needs_review:
                report = quick
        if self._again is not None and _in_doubt(report.result):
            second, more = self._again._read(item, readings)
            report, readings = _better(report, second), [*readings, *more]
        if self._closer is not None and (report.result.outcome is PageOutcome.needs_review
                                         or "read_again" in report.detail):
            report = self._look_closer(self._closer, item, report, readings)
            if (report.result.outcome is PageOutcome.needs_review and "proof" not in report.detail
                    and text_may_be_recognised(item.profile)
                    and len({reading.model for reading in readings}) > 1):
                # Quello che manca nemmeno il secondo sguardo l'ha trovato sul foglio: il testo
                # sotto una fotografia può essere sbagliato, e decidono le letture.
                as_scan = self._look_closer(self._closer, _as_scan(item), report, readings)
                if (as_scan.result.outcome is not PageOutcome.needs_review
                        or 0 < len(as_scan.result.in_doubt) < len(report.result.in_doubt)):
                    report = as_scan     # se resta in dubbio, almeno dice il motivo vero
        return report if not why else report.model_copy(
            update={"detail": {**report.detail, "why_model": why}})

    def corrected(self, item: RepairPageInput, report: RepairPageReport, markdown: str,
                  doubts: Sequence[str]) -> RepairPageReport:
        """La pagina, già buona, con i numeri corretti da due modelli (`repair_numbers`); da
        guardare se resta un dubbio. Se il testo del PDF dice il contrario, la pagina non cambia."""
        old = report.result.text
        if old is None or (markdown == report.markdown and not doubts):
            return report
        if "proof" in report.detail:
            item = _as_scan(item)
        new = numbers_in(markdown) - numbers_in(report.markdown or "")
        judged = judge_page(
            item.page_number, item.profile, item.proof, item.native_text, markdown,
            step=self._step, model=old.model or "", prompt_version=old.prompt_version or "",
            cross=CrossVerdict(agree=True) if item.proof is None else None, frame=item.frame,
            stamped=item.stamped, others=[markdown],
            confirmed={value_key(value) for value in new}, pages=item.page_count)
        result, written = judged.result, judged.markdown
        if result.outcome is PageOutcome.needs_review:
            if not doubts:
                return report
            result, written = report.result, report.markdown or ""
        if doubts:
            result = page_result(result.text or old, reviewed=True, cross_proven=False)
        return report.model_copy(update={
            "markdown": written, "detail": {
                **report.detail, "numbers": "in_doubt" if doubts else "corrected"},
            "result": result.model_copy(update={
                "in_doubt": list(doubts), "figures": report.result.figures,
                "figures_unread": report.result.figures_unread})})

    def _look_closer(self, closer: CloserLook, item: RepairPageInput, report: RepairPageReport,
                     readings: Sequence[Reading], *, quick: bool = False) -> RepairPageReport:
        """La pagina dopo il secondo sguardo sui dati in dubbio. `quick`: prima della rilettura,
        solo con pochi dubbi in pochi riquadri."""
        text = report.result.text
        if text is None or not (report.markdown or "").strip():
            return report
        n, writer = item.page_number, text.model or ""
        if "proof" in report.detail:  # provata con le letture, non con il testo del PDF
            item = _as_scan(item)
        others = [r for r in readings if r.model != writer]

        def judge(markdown: str, settled: Settled) -> PageJudgement:
            parsed = parse_markdown(n, markdown, step=self._step, model=writer,
                                    prompt_version=text.prompt_version or "")
            cross = (settled.apply(every_value(_reading(parsed, writer), others))
                     if item.proof is None and others else None)
            return judge_page(
                n, item.profile, item.proof, item.native_text, markdown, step=self._step,
                model=writer, prompt_version=text.prompt_version or "", cross=cross,
                frame=item.frame, stamped=item.stamped, others=[r.full for r in others],
                confirmed=settled.confirmed, pages=item.page_count)

        judged, missing = judge(report.markdown or "", Settled()), False
        if judged.result.outcome is PageOutcome.needs_review:
            judged, missing = closer.settle(n, judged, judge, writer=writer, others=others,
                                            proof=item.proof, quick=quick)
        elif report.result.outcome is not PageOutcome.needs_review:
            return report
        if (report.result.outcome is not PageOutcome.needs_review and not missing
                and judged.result.outcome is PageOutcome.needs_review):
            return report  # era già confermata, e niente dice il contrario
        left = "in_doubt" if judged.result.outcome is PageOutcome.needs_review else "settled"
        result = judged.result if left == "settled" else judged.result.model_copy(
            update={"in_doubt": left_over(judged)})
        return report.model_copy(update={
            "result": result, "markdown": judged.markdown, "findings": judged.findings,
            "omitted": judged.omitted, "detail": {
                **{k: v for k, v in report.detail.items() if k in _READING_DETAILS},
                **judged.detail, "closer_look": left}})

    def _read(self, item: RepairPageInput,
              before: Sequence[Reading]) -> tuple[RepairPageReport, list[Reading]]:
        """Il report della pagina e le letture fatte. `before`: le letture degli altri modelli, che
        possono confermare quello che il testo del PDF non dice."""
        n = item.page_number
        check_layers(n, item.profile, item.proof, item.native_text)
        request = self._request(item)
        sent = {} if item.native_text is None else {"native_text_chars": str(
            sum(len(b.text) for b in request.messages[0].blocks if isinstance(b, ModelText)))}
        scan = item.proof is None or not (item.proof.lines or item.proof.cells)
        cross_reader = self._cross
        second = (together(lambda: cross_reader.read(n))
                  if scan and cross_reader is not None and not before else None)
        try:
            with call_context(page=n):
                called = self._client.call_json(request, RepairPageOutput)
        except MODEL_FAILURES as exc:
            other = second() if second is not None else ""
            return (self._failed(n, failure_reason(exc), failure_kind(exc), exc.calls, sent),
                    [other] if isinstance(other, Reading) else [])

        value: RepairPageOutput = called.value
        prompt_version = (TEXT_PROMPT_VERSION if self._text_only(item)
                          else self._settings.prompt_version)
        parsed = parse_markdown(n, value.markdown, step=self._step,
                                model=self._settings.model.model_id,
                                prompt_version=prompt_version)
        mine, cross = _reading(parsed, self._settings.model.model_id), None
        readings = [mine]

        def judge(page: RepairPageInput, cross: CrossVerdict | None) -> PageJudgement:
            return judge_page(
                n, page.profile, page.proof, page.native_text, value.markdown, step=self._step,
                model=self._settings.model.model_id, prompt_version=prompt_version, cross=cross,
                frame=page.frame, stamped=page.stamped, others=[r.full for r in before],
                pages=page.page_count)

        proof, judged = item.proof, None
        if proof is not None and (proof.lines or proof.cells):
            judged = judge(item, None)
            if _in_doubt(judged.result) and text_is_no_proof(proof, item.profile, parsed.flat):
                logger.info("repair_page page=%d the PDF text is no proof", n)
                item, judged = _as_scan(item), None
        if judged is None:
            if value.markdown.strip():
                cross = self._second_opinion(n, mine, before, second)
                if cross is not None and cross.reading is not None:
                    readings.append(cross.reading)
            judged = judge(item, cross)
        detail = {**sent, **judged.detail}
        if self._text_only(item):
            detail["image_sent"] = "false"
        meta = RepairPageMeta(**value.model_dump(exclude={"markdown"}))
        usage = called.usage
        self._log(n, judged.result, detail, usage)
        return RepairPageReport(result=judged.result, markdown=judged.markdown, meta=meta,
                                findings=judged.findings, omitted=judged.omitted, detail=detail,
                                usage=usage), readings

    # --- interni ---

    def _second_opinion(self, n: int, mine: Reading, before: Sequence[Reading],
                        asked: Callable[[], Reading | str] | None) -> CrossVerdict | None:
        if before:
            # Un modello non può dare ragione a sé stesso: vale solo la lettura di uno diverso.
            others = [r for r in before if not r.model or r.model != mine.model]
            return majority(mine, others) if others else CrossVerdict(
                agree=False, failure="same_model")
        if self._cross is None:
            return None
        return self._cross.verdict(n, mine, self._cross.read(n) if asked is None else asked())

    def _text_only(self, item: RepairPageInput) -> bool:
        return self._text_system is not None and text_only_page(item)

    def _request(self, item: RepairPageInput) -> ModelRequest:
        if self._text_only(item):
            assert item.native_text is not None and self._text_system is not None
            return ModelRequest(system=self._text_system, purpose=PURPOSE, messages=[
                ModelMessage(role="user",
                             blocks=[ModelText(text=_layer_text(item.native_text))])])
        blocks: list[ModelImage | ModelText] = [
            ModelImage(format="png", data=self._render(item.page_number))]
        if item.native_text is not None:
            blocks.append(ModelText(text=_layer_text(item.native_text)))
        return ModelRequest(system=self._system, purpose=PURPOSE,
                            messages=[ModelMessage(role="user", blocks=blocks)])

    def _failed(self, n: int, code: ReasonCode, kind: str, calls: int,
                sent: dict[str, str]) -> RepairPageReport:
        result = PageResult(page_number=n, outcome=PageOutcome.failed, reasons=[code], text=None)
        detail = {"kind": kind, **sent}
        usage = ModelUsage(input_tokens=0, output_tokens=0, calls=calls)
        self._log(n, result, detail, usage)
        return RepairPageReport(result=result, detail=detail, usage=usage)

    @staticmethod
    def _log(n: int, result: PageResult, detail: dict[str, str], usage: ModelUsage) -> None:
        logger.info("repair_page page=%d outcome=%s reasons=%s detail=%s calls=%d tokens=%d/%d",
                    n, result.outcome.value, ",".join(r.value for r in result.reasons),
                    sorted(detail.items()), usage.calls, usage.input_tokens, usage.output_tokens)


def _as_scan(item: RepairPageInput) -> RepairPageInput:
    """La pagina come una scansione: il testo del PDF dice solo com'è la testata."""
    if item.proof is None:
        return item
    printed = [*item.proof.header_footer, *(line.text for line in item.proof.lines)]
    return item.model_copy(update={"proof": None, "native_text": None, "stamped": printed})


def _reading(parsed: ParsedMarkdown, model: str) -> Reading:
    """Corpo senza le righe di figura (mai provabili, DI09-6); tutto il testo con esse."""
    body = "\n".join([*parsed.body_lines, *(c.text for c in parsed.check.cells)])
    return Reading(body=body, full=parsed.flat, model=model, written=parsed.markdown)


def _in_doubt(result: PageResult) -> bool:
    """Pagina da guardare che un altro modello può leggere meglio: se il modello non risponde,
    chiederlo a un altro non serve."""
    return (result.outcome in {PageOutcome.needs_review, PageOutcome.failed}
            and ReasonCode.model_unavailable not in result.reasons)


def _better(first: RepairPageReport, second: RepairPageReport) -> RepairPageReport:
    """La rilettura vale se è confermata, o se ha meno errori della prima lettura. Su una scansione
    gli errori non si contano: si tiene quella del modello più bravo."""
    failed = PageOutcome.failed
    confirmed = not _in_doubt(second.result) and second.result.outcome is not failed
    fewer = second.result.outcome is not failed and (
        first.result.outcome is failed or len(second.findings) + len(second.omitted)
        < len(first.findings) + len(first.omitted)
        or second.detail.get("proof") == "unavailable")
    best = second if confirmed or fewer else first
    parts = [report.usage for report in (first, second) if report.usage is not None]
    return best.model_copy(update={
        "detail": {**best.detail, "read_again": "confirmed" if confirmed else "in_doubt"},
        "usage": ModelUsage(input_tokens=sum(u.input_tokens for u in parts),
                            output_tokens=sum(u.output_tokens for u in parts),
                            calls=sum(u.calls for u in parts))})


__all__ = [
    "PROMPT_VERSION", "RepairPageInput", "RepairPageMeta", "RepairPageOutput", "RepairPageReport",
    "RepairReadSettings", "RepairReader", "load_prompt",
]
