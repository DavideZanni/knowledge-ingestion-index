"""Lettore PDF con lettura visiva delle pagine che il livello testo non copre (I05 in pipeline).

Avvolge `PdfReader`: le pagine native si leggono come prima; per le altre la sessione espone
`read_visual`, che la pipeline chiama al posto di segnare la pagina `visual_reading_unavailable`.
Il testo nativo, se c'è, non va al modello: serve solo come prova indipendente (RK-07).
"""

import contextlib
import hashlib
import threading
from typing import Self

from ingestion.models import (
    GlyphHealth,
    PageOutcome,
    PageProfile,
    PageReadError,
    PageResult,
    PageText,
    ReasonCode,
)
from ingestion.readers import pdf
from ingestion.readers.visual import (
    STEP_VERSION,
    VisualPageInput,
    VisualReader,
    VisualReadSettings,
)
from ingestion.verify.cross_read import PROMPT_VERSION as CROSS_PROMPT_VERSION
from ingestion.verify.cross_read import CrossReader, CrossReadSettings, Reading

NAME = pdf.NAME
VERSION = f"{pdf.VERSION}+visual.{STEP_VERSION}"


def reader_version(settings: VisualReadSettings,
                   cross: CrossReadSettings | None = None) -> str:
    """Versione che entra nell'impronta del record: cambiando DPI, modello o prompt (scelte
    provvisorie, DI05-3) la pagina si rilegge invece di riusare il record vecchio. Con la
    seconda lettura (D-115) entra anche il suo modello."""
    prompt = hashlib.sha256(settings.system_prompt.encode()).hexdigest()[:8]
    second = f"+{CROSS_PROMPT_VERSION}.{cross.model.model_id}" if cross is not None else ""
    return (f"{VERSION}+dpi{settings.dpi}+{settings.model.model_id}"
            f"+{settings.prompt_version}.{prompt}{second}")


def _proof_layer_usable(profile: PageProfile) -> bool:
    """Spec I05 §2: con testo vettoriale o glifi non sani il livello testo non è una prova."""
    return (profile.has_text and profile.glyph_health is GlyphHealth.ok
            and not profile.vector_text)


class VisualPdfSession:
    """Sessione PDF che usa il testo nativo e, dove serve, la lettura visiva."""

    def __init__(self, inner: pdf.PdfSession, client, settings: VisualReadSettings,
                 cross_client=None, cross: CrossReadSettings | None = None,
                 busy: threading.Lock | None = None) -> None:
        self._inner, self._second = inner, (cross_client, cross)
        # Con più pagine insieme il PDF si usa una alla volta: insieme si aspetta solo il modello.
        self._busy = busy or threading.Lock()
        self.page_count = inner.page_count
        cross_reader = (CrossReader(cross_client, cross,
                                    render=lambda n: self._render(n, cross.dpi))
                        if cross is not None and cross_client is not None else None)
        self._cross_reader = cross_reader
        self._visual = VisualReader(
            client, settings, render=lambda n: self._render(n, settings.dpi),
            cross=cross_reader)

    def with_model(self, client, settings: VisualReadSettings) -> "VisualPdfSession":
        """Lo stesso PDF aperto, letto da un altro modello; si chiude con questa sessione. Se la
        seconda lettura è sua non vale: un modello non può dare ragione a sé stesso."""
        cross_client, cross = self._second
        if self.second_model == settings.model.model_id:
            cross_client = cross = None
        return VisualPdfSession(self._inner, client, settings, cross_client, cross, self._busy)

    @property
    def second_model(self) -> str | None:
        """Il modello della seconda lettura; None se non è accesa."""
        return None if self._cross_reader is None else self._cross_reader.model_id

    def second_reading(self, page_number: int) -> Reading | str | None:
        """La lettura del secondo modello da sola, o perché non c'è; None se non è acceso."""
        return None if self._cross_reader is None else self._cross_reader.read(page_number)

    def _render(self, page_number: int, dpi: int) -> bytes:
        with self._busy:
            return self._inner.render_png(page_number, dpi)

    def analyze_pages(self) -> list[PageProfile]:
        """Analizza le pagine del PDF; restituisce il profilo di ciascuna."""
        return self._inner.analyze_pages()

    def read_native(self, page_number: int) -> PageText:
        """Legge il testo nativo di una pagina; restituisce il testo."""
        with self._busy:
            return self._inner.read_native(page_number)

    def read_visual(self, page_number: int, profile: PageProfile) -> PageResult:
        """Legge una pagina in modo visivo; riceve numero e profilo, restituisce il risultato."""
        proof = None
        if _proof_layer_usable(profile):
            with contextlib.suppress(PageReadError):
                proof = self.read_native(page_number)
        item = VisualPageInput(page_number=page_number, profile=profile, reason=None,
                               native_text=None, proof=proof)
        try:
            return self._visual.read_page(item)
        except PageReadError:  # render fallito: nessun testo nel messaggio
            return PageResult(page_number=page_number, outcome=PageOutcome.failed,
                              reasons=[ReasonCode.visual_reading_unavailable], text=None)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self._inner.close()


class VisualPdfReader:
    """Lettore di PDF che combina testo nativo e lettura visiva."""

    name = NAME

    def __init__(self, client, settings: VisualReadSettings, *, cross_client=None,
                 cross: CrossReadSettings | None = None) -> None:
        self._client = client
        self._settings = settings
        self._cross_client = cross_client
        self._cross = cross if cross_client is not None else None
        self.version = reader_version(settings, self._cross)

    def open(self, data: bytes) -> VisualPdfSession:
        """Apre un PDF dai suoi byte; restituisce la sessione di lettura."""
        return VisualPdfSession(pdf.PdfReader().open(data), self._client, self._settings,
                                self._cross_client, self._cross)
