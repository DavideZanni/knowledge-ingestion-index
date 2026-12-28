"""Prova di fedeltà: ciò che il modello ha letto contro il livello testo del PDF (spec I03).

Funzione pura, senza I/O, senza stato e senza log: i messaggi d'errore contengono solo il numero di
pagina. Tre controlli: presenza (multiinsieme), associazione al campo (D-27) e righe di tabella.
Il risultato è informativo (DI03-2): non cambia l'esito della pagina.
"""

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from ingestion.models import (
    BBox,
    CellRef,
    CheckLevel,
    Contract,
    Evidence,
    EvidenceSource,
    EvidenceStatus,
    EvidenceSubject,
    Independence,
    Location,
    PageSource,
    PageText,
    TableCell,
)
from ingestion.readers.cross_check import extract_tokens, normalize_token

ROW_SEPARATOR = " | "

# --- Tipi ---------------------------------------------------------------------------------------


class Claim(Contract):
    """Un dato critico dichiarato dal modello. `label=None`: solo presenza."""

    subject: EvidenceSubject
    value: str
    field_path: str | None = None
    label: str | None = None


class ModelRow(Contract):
    """Riga di tabella letta dal modello: indice della tabella e celle."""
    table_index: int | None = None
    cells: list[str]


class FindingKind(StrEnum):
    """Tipi di anomalia che la verifica può trovare."""
    token_not_in_proof = "token_not_in_proof"
    field_misplaced = "field_misplaced"
    row_missing = "row_missing"
    layer_disagreement = "layer_disagreement"
    proof_unavailable = "proof_unavailable"
    value_not_in_proof = "value_not_in_proof"
    unverifiable_value = "unverifiable_value"
    header_out_of_place = "header_out_of_place"


class Finding(Contract):
    """Anomalia trovata in una pagina: tipo, pagina e valore coinvolto."""
    kind: FindingKind
    page_number: int
    value: str
    field_path: str | None = None
    location: Location | None = None


class PageVerdict(Contract):
    """Verdetto su una pagina: evidenze e anomalie."""
    page_number: int
    evidence: list[Evidence]
    findings: list[Finding]
    rows_expected: int
    rows_found: int
    level: CheckLevel


# --- Valori candidati (spec I03 §11.2) ----------------------------------------------------------

_EDGE_PUNCT = ".,;:()[]{}\"'!?"
_DIGIT_RE = re.compile(r"[0-9]")
_PURE_INT_RE = re.compile(r"[0-9]{4,}")
_DASH_CANON_RE = re.compile("[‐-―−]")


def extract_candidates(text: str, *, claim: bool = False) -> list[str]:
    """Dati da provare in un testo, parola per parola: i token di `extract_tokens` se la parola ne
    contiene, altrimenti la parola stessa quando ha una cifra e (una lettera o uno di `- . , /`, o
    almeno 4 cifre pure; per i claim qualunque cifra)."""
    out: list[str] = []
    for raw in re.split(r"\s+", text or ""):
        word = raw.strip(_EDGE_PUNCT)
        if not word:
            continue
        tokens = extract_tokens(word)
        if tokens:
            out.extend(tokens)
            continue
        if not _DIGIT_RE.search(word):
            continue
        if (claim or any(ch.isalpha() for ch in word) or any(ch in "-.,/" for ch in word)
                or _PURE_INT_RE.fullmatch(word)):
            out.append(word)
    return out


# --- Raccolta dei dati della prova --------------------------------------------------------------


@dataclass
class ProofToken:
    """Elemento di testo della prova: testo grezzo, forma canonica e posizione."""
    raw: str
    key: str                          # forma canonica (normalize_token; per i testi, _canon_full)
    bbox: BBox | None
    cell: CellRef | None
    row_unit: tuple[str, int, int] | None = None
    line_unit: tuple[str, int] | None = None
    pdfium: bool = False              # confermato dal livello PDFium (riga), non solo dalle celle

    def in_units(self, wanted: frozenset) -> bool:
        """Dice se la riga o il blocco del token è tra le unità richieste."""
        return any(u in wanted for u in (self.row_unit, self.line_unit) if u is not None)


def _center_inside(inner: BBox | None, outer: BBox | None) -> bool:
    if inner is None or outer is None:
        return False
    cx, cy = (inner.x0 + inner.x1) / 2, (inner.top + inner.bottom) / 2
    return outer.x0 <= cx <= outer.x1 and outer.top <= cy <= outer.bottom


def _cell_line_unit(proof: PageText, c: TableCell) -> tuple[str, int] | None:
    return next((("line", i) for i, ln in enumerate(proof.lines)
                 if _center_inside(c.bbox, ln.bbox)), None)


def _vertical_gap(a: BBox | None, b: BBox | None) -> float | None:
    """Distanza tra i centri verticali se le due fasce si sovrappongono, altrimenti None."""
    if a is None or b is None:
        return float("inf")
    if min(a.bottom, b.bottom) <= max(a.top, b.top):
        return None
    return abs((a.top + a.bottom) / 2 - (b.top + b.bottom) / 2)


@dataclass
class _LineSlot:
    index: int
    raw: str
    taken: bool = False


def _collect_proof_tokens(proof: PageText) -> list[ProofToken]:
    """Un elemento per occorrenza (token e candidati, `claim=True`: è solo un insieme di ricerca).
    Sono prova le righe PDFium, le celle, intestazioni e piè di pagina e il testo barrato.
    Un dato in una cella e nella riga PDFium della stessa fascia verticale è una sola occorrenza
    (DI03-4, DI03-20): ogni occorrenza di cella si fonde con la riga più vicina, non ancora usata,
    che contiene lo stesso dato; resta quella della cella, marcata `pdfium`. La fusione è
    uno-a-uno: una ripetizione che la prova non ha non trova un'occorrenza da consumare."""
    occs: list[ProofToken] = []
    slots: dict[str, list[_LineSlot]] = {}
    for i, ln in enumerate(proof.lines):
        for tok in extract_candidates(ln.text, claim=True):
            slots.setdefault(normalize_token(tok), []).append(_LineSlot(i, tok))
    for c in proof.cells:
        line_unit = _cell_line_unit(proof, c)
        for tok in extract_candidates(c.text, claim=True):
            key = normalize_token(tok)
            best: tuple[float, int, _LineSlot] | None = None
            for slot in slots.get(key, []):
                if slot.taken:
                    continue
                gap = _vertical_gap(c.bbox, proof.lines[slot.index].bbox)
                if gap is not None and (best is None or (gap, slot.index) < best[:2]):
                    best = (gap, slot.index, slot)
            if best is not None:
                best[2].taken = True
            occs.append(ProofToken(
                raw=tok, key=key, bbox=c.bbox,
                cell=CellRef(table_index=c.table_index, row=c.row, col=c.col),
                row_unit=("row", c.table_index, c.row),
                line_unit=line_unit if line_unit is not None
                else (("line", best[1]) if best is not None else None),
                pdfium=best is not None))
    for key, group in slots.items():
        for slot in group:
            if not slot.taken:
                occs.append(ProofToken(raw=slot.raw, key=key, bbox=proof.lines[slot.index].bbox,
                                       cell=None, line_unit=("line", slot.index), pdfium=True))
    for i, text in enumerate(proof.header_footer):
        for tok in extract_candidates(text, claim=True):
            occs.append(ProofToken(raw=tok, key=normalize_token(tok), bbox=None, cell=None,
                                   line_unit=("hf", i), pdfium=True))
    for i, span in enumerate(proof.deleted_text):
        for tok in extract_candidates(span.text, claim=True):
            occs.append(ProofToken(raw=tok, key=normalize_token(tok), bbox=span.bbox, cell=None,
                                   line_unit=("del", i), pdfium=True))
    return occs


_UNIT_SPLIT_RE = re.compile(r"(?<=[0-9])(?=[^\W\d_]|[%°µ])")
_NUMERIC_WORD_RE = re.compile(r"[0-9.,/-]+")


def _alt_forms(words: list[str]) -> list[str]:
    """Forme alternative di un testo senza cambiare i confini delle parole (DI03-21): parole
    consecutive incollate (`0.38`, `mm` → `0.38mm`; `Torque:`, `12.5` → `Torque:12.5`) e parole
    spezzate a `:` o tra numero e unità (`0.38mm` → `0.38`). Mai sottostringhe libere: l'incollo
    parte e finisce sui confini di parola e non fonde due parole solo numeriche (`12`, `34`)."""
    out: list[str] = []
    for i, w in enumerate(words):
        for n in (2, 3):
            window = words[i:i + n]
            if len(window) < n or all(_NUMERIC_WORD_RE.fullmatch(x) for x in window):
                continue
            glued = "".join(window).strip(_EDGE_PUNCT)
            if _DIGIT_RE.search(glued):
                out.append(glued)
        core = w.strip(_EDGE_PUNCT)
        pieces = [p for part in core.split(":") for p in _UNIT_SPLIT_RE.split(part)]
        if len(pieces) > 1:
            out.extend(p.strip(_EDGE_PUNCT) for p in pieces if _DIGIT_RE.search(p))
    return out


def _split_at_hyphen(texts: Sequence[str]) -> list[tuple[int, str]]:
    """Codici che continuano sulla riga dopo: (indice della prima riga, codice intero). Solo se la
    riga finisce con un trattino, che dice che il codice continua: «72-00-» + «01-200-801»."""
    rows = [t.split() for t in texts]
    out: list[tuple[int, str]] = []
    for i, words in enumerate(rows):
        code, k = words[-1] if words else "", i + 1
        while len(code) > 1 and _DASH_CANON_RE.sub("-", code[-1]) == "-" and k < len(rows):
            if not rows[k]:
                break
            code += rows[k][0]
            if len(rows[k]) > 1:
                k = len(rows)
            k += 1
        glued = code.strip(_EDGE_PUNCT)
        if words and code != words[-1] and _DIGIT_RE.search(glued):
            out.append((i, glued))
    return out


def _collect_alt_tokens(proof: PageText) -> list[ProofToken]:
    """Occorrenze in forma senza spazi, in un insieme separato dalle normali: si consumano una
    volta sola ciascuna e si usano solo se il dato non c'è in forma normale."""
    occs: list[ProofToken] = []
    units: list[tuple] = []
    for i, ln in enumerate(proof.lines):
        units.append((ln.text, ln.bbox, None, None, ("line", i), True))
    for c in proof.cells:
        units.append((c.text, c.bbox, CellRef(table_index=c.table_index, row=c.row, col=c.col),
                      ("row", c.table_index, c.row), _cell_line_unit(proof, c), False))
    for i, text in enumerate(proof.header_footer):
        units.append((text, None, None, None, ("hf", i), True))
    for i, span in enumerate(proof.deleted_text):
        units.append((span.text, span.bbox, None, None, ("del", i), True))
    for text, bbox, cell_ref, row_unit, line_unit, pdfium in units:
        for form in _alt_forms(re.split(r"\s+", text or "")):
            occs.append(ProofToken(raw=form, key=normalize_token(form), bbox=bbox, cell=cell_ref,
                                   row_unit=row_unit, line_unit=line_unit, pdfium=pdfium))
    for i, code in _split_at_hyphen([ln.text for ln in proof.lines]):
        occs.append(ProofToken(raw=code, key=normalize_token(code), bbox=proof.lines[i].bbox,
                               cell=None, line_unit=("line", i), pdfium=True))
    for c in proof.cells:   # nelle celle le righe sono separate da un a capo
        for _, code in _split_at_hyphen(c.text.split("\n")):
            occs.append(ProofToken(
                raw=code, key=normalize_token(code), bbox=c.bbox,
                cell=CellRef(table_index=c.table_index, row=c.row, col=c.col),
                row_unit=("row", c.table_index, c.row), line_unit=_cell_line_unit(proof, c)))
    return occs


def _collect_text_units(proof: PageText) -> list[ProofToken]:
    """Testi di celle, righe, intestazioni e barrato della prova, in forma canonica (confronto dei
    valori testuali)."""
    units = [ProofToken(
        raw=c.text, key=_canon_full(c.text), bbox=c.bbox,
        cell=CellRef(table_index=c.table_index, row=c.row, col=c.col),
        row_unit=("row", c.table_index, c.row), line_unit=_cell_line_unit(proof, c))
        for c in proof.cells]
    units += [ProofToken(raw=ln.text, key=_canon_full(ln.text), bbox=ln.bbox, cell=None,
                         line_unit=("line", i), pdfium=True)
              for i, ln in enumerate(proof.lines)]
    units += [ProofToken(raw=t, key=_canon_full(t), bbox=None, cell=None,
                         line_unit=("hf", i), pdfium=True)
              for i, t in enumerate(proof.header_footer)]
    units += [ProofToken(raw=d.text, key=_canon_full(d.text), bbox=d.bbox, cell=None,
                         line_unit=("del", i), pdfium=True)
              for i, d in enumerate(proof.deleted_text)]
    return units


# --- Associazione: unità dell'etichetta ---------------------------------------------------------


def _canon_text(text: str) -> str:
    return " ".join(text.replace(" ", " ").replace(" ", " ").split()).casefold()


def _canon_full(text: str) -> str:
    """Forma canonica dei testi: spazi compressi, casefold, dash Unicode come trattino."""
    return _canon_text(_DASH_CANON_RE.sub("-", text))


def _label_units(proof: PageText, label: str) -> frozenset:
    """Riga di tabella se l'etichetta sta in una cella, altrimenti riga PDFium (D-27)."""
    pattern = re.compile(rf"(?<!\w){re.escape(label)}(?!\w)")
    rows = {("row", c.table_index, c.row) for c in proof.cells
            if pattern.search(_canon_text(c.text))}
    if rows:
        return frozenset(rows)
    return frozenset([("line", i) for i, ln in enumerate(proof.lines)
                      if pattern.search(_canon_text(ln.text))]
                     + [("hf", i) for i, t in enumerate(proof.header_footer)
                        if pattern.search(_canon_text(t))])


# --- Indipendenza (§3.5, DI03-9) ----------------------------------------------------------------


def _grade(occ: ProofToken | None, model_saw_text: bool) -> tuple[EvidenceSource, Independence]:
    if occ is not None and not occ.pdfium:
        return EvidenceSource.text_layer_pdfplumber, Independence.same_source
    return (EvidenceSource.text_layer_pdfium,
            Independence.partial if model_saw_text else Independence.independent)


# --- Righe di tabella ---------------------------------------------------------------------------


@dataclass
class _Row:
    raws: list[str]
    keys: Counter
    first: TableCell | None = None


def _rows_from_cells(cells: Sequence[TableCell]) -> list[_Row]:
    groups: dict[tuple[int, int], list[TableCell]] = {}
    for c in cells:
        groups.setdefault((c.table_index, c.row), []).append(c)
    rows = []
    for group in groups.values():
        raws = [t for c in group for t in extract_tokens(c.text)]
        if raws:
            rows.append(_Row(raws, Counter(normalize_token(t) for t in raws), group[0]))
    return rows


def _rows_from_model_rows(model_rows: Sequence[ModelRow]) -> list[_Row]:
    rows = []
    for r in model_rows:
        raws = [t for text in r.cells for t in extract_tokens(text)]
        if raws:
            rows.append(_Row(raws, Counter(normalize_token(t) for t in raws)))
    return rows


def _match_rows(proof_rows: list[_Row], model_rows: list[_Row]) -> dict[int, int]:
    """Abbinamento uno-a-uno massimo (cammini aumentanti, ordine deterministico): riga della prova
    → riga del modello che ne contiene tutti i token."""
    adj = [[j for j, m in enumerate(model_rows) if p.keys <= m.keys] for p in proof_rows]
    owner: dict[int, int] = {}

    def try_assign(i: int, visited: set[int]) -> bool:
        for j in adj[i]:
            if j in visited:
                continue
            visited.add(j)
            if j not in owner or try_assign(owner[j], visited):
                owner[j] = i
                return True
        return False

    for i in range(len(proof_rows)):
        try_assign(i, set())
    return {i: j for j, i in owner.items()}


# --- Funzione principale ------------------------------------------------------------------------


@dataclass
class _Item:
    raw: str
    key: str
    claim: Claim | None
    mode: str = "data"                # "data" (token o candidato), "text" o "empty"


def _claim_items(c: Claim) -> list[_Item]:
    """Dati da provare di un claim (§11.3): candidati, altrimenti testo, altrimenti «vuoto»."""
    value = c.value.strip()
    if not any(ch.isalnum() for ch in value):
        return [_Item(c.value, "", c, "empty")]
    cands = extract_candidates(value, claim=True)
    if cands:
        return [_Item(t, normalize_token(t), c) for t in cands]
    return [_Item(c.value, _canon_full(value), c, "text")]


def verify_evidence(
    page_number: int,
    proof: PageText,
    model_text: PageText,
    claims: Sequence[Claim],
    *,
    model_saw_text: bool,
    layer_disagreement: Sequence[str] = (),
    model_rows: Sequence[ModelRow] = (),
) -> PageVerdict:
    """`model_rows` (opzionale, DI03-17) si aggiunge alle righe ricavate da `model_text.cells`: i
    suoi dati si verificano per presenza e le sue righe entrano nel controllo delle righe."""
    if (proof.source != PageSource.native or model_text.source != PageSource.visual
            or proof.page_number != page_number or model_text.page_number != page_number
            or any(c.subject == EvidenceSubject.table_row for c in claims)):
        raise ValueError(f"page {page_number}")

    # Dati da provare: prima i claim, poi i dati del modello che nessun claim copre.
    items: list[_Item] = []
    claimed: Counter[str] = Counter()
    for c in claims:
        for it in _claim_items(c):
            items.append(it)
            if it.mode == "data":
                claimed[it.key] += 1
    model_tokens = [t for ln in model_text.lines for t in extract_candidates(ln.text)]
    model_tokens += [t for c in model_text.cells for t in extract_candidates(c.text)]
    model_tokens += [t for r in model_rows for text in r.cells for t in extract_candidates(text)]
    model_tokens += [t for text in model_text.header_footer for t in extract_candidates(text)]
    model_tokens += [t for d in model_text.deleted_text for t in extract_candidates(d.text)]
    for tok in model_tokens:
        key = normalize_token(tok)
        if claimed[key] > 0:
            claimed[key] -= 1
        else:
            items.append(_Item(tok, key, None))

    occs = _collect_proof_tokens(proof)
    alts = _collect_alt_tokens(proof)
    text_units = _collect_text_units(proof)
    proof_empty = not proof.lines and not proof.cells   # DI03-22: solo intestazioni = senza prova
    findings: list[Finding] = []
    evidence: list[Evidence] = []

    def loc(occ: ProofToken | None, path: str | None) -> Location:
        return Location(page_number=page_number, bbox=occ.bbox if occ else None,
                        cell=occ.cell if occ else None, field_path=path)

    def make(item: _Item, status: EvidenceStatus, occ: ProofToken | None) -> Evidence:
        source, indep = _grade(occ, model_saw_text)
        c = item.claim
        return Evidence(
            subject=c.subject if c else EvidenceSubject.token, value_original=item.raw,
            value_normalized=item.key, status=status, evidence_source=source, independence=indep,
            location=loc(occ, c.field_path if c else None))

    # Presenza e associazione. I claim con etichetta si risolvono per primi: hanno il vincolo di
    # unità e non devono perdere l'occorrenza giusta a favore dei dati senza etichetta.
    results: list[tuple[Evidence, Finding | None]] = [None] * len(items)  # type: ignore[list-item]
    used: set[int] = set()
    used_alt: set[int] = set()
    by_key: dict[str, list[int]] = {}
    for idx, o in enumerate(occs):
        by_key.setdefault(o.key, []).append(idx)
    alt_by_key: dict[str, list[int]] = {}
    for idx, o in enumerate(alts):
        alt_by_key.setdefault(o.key, []).append(idx)

    def lookup(item: _Item, units: frozenset | None, consume: bool = True) -> ProofToken | None:
        if item.mode == "text":  # i testi non si consumano (limite dichiarato §11.3)
            pattern = re.compile(rf"(?<!\w){re.escape(item.key)}(?!\w)")
            return next((t for t in text_units
                         if (units is None or t.in_units(units)) and pattern.search(t.key)), None)
        for idx in by_key.get(item.key, []):
            if idx not in used and (units is None or occs[idx].in_units(units)):
                if consume:
                    used.add(idx)
                return occs[idx]
        for idx in alt_by_key.get(item.key, []):   # forma senza spazi (DI03-21)
            if idx not in used_alt and (units is None or alts[idx].in_units(units)):
                if consume:
                    used_alt.add(idx)
                return alts[idx]
        return None

    def finding(kind: FindingKind, item: _Item, where: ProofToken | None) -> Finding:
        c = item.claim
        return Finding(kind=kind, page_number=page_number, value=item.raw,
                       field_path=c.field_path if c else None,
                       location=loc(where, c.field_path if c else None) if where else None)

    def labelled(i: _Item) -> bool:
        return bool(i.claim and i.claim.label and _canon_text(i.claim.label))

    def absent(item: _Item) -> FindingKind:
        return (FindingKind.value_not_in_proof if item.mode == "text"
                else FindingKind.token_not_in_proof)

    for n, item in enumerate(items):
        if item.mode == "empty":
            results[n] = (make(item, EvidenceStatus.unverified, None),
                          finding(FindingKind.unverifiable_value, item, None))

    for pass_labelled in (True, False):
        for n, item in enumerate(items):
            if item.mode == "empty" or labelled(item) != pass_labelled:
                continue
            units = (_label_units(proof, _canon_text(item.claim.label))  # type: ignore[union-attr,arg-type]  # noqa: E501
                     if pass_labelled else None)
            if pass_labelled and not units:
                hit = lookup(item, None, consume=False)
                kind = absent(item) if hit is None else FindingKind.field_misplaced
                results[n] = (make(item, EvidenceStatus.unverified, None),
                              finding(kind, item, None))
                continue
            hit = lookup(item, units)
            if hit is not None:
                results[n] = (make(item, EvidenceStatus.verified, hit), None)
                continue
            elsewhere = lookup(item, None, consume=False) if pass_labelled else None
            if elsewhere is not None:
                results[n] = (make(item, EvidenceStatus.unverified, elsewhere),
                              finding(FindingKind.field_misplaced, item, elsewhere))
            else:
                results[n] = (make(item, EvidenceStatus.unverified, None),
                              finding(absent(item), item, None))

    if proof_empty:
        # Nessuna prova: ogni dato è unverified e un solo Finding lo dice (mai verified).
        evidence = [e.model_copy(update={"status": EvidenceStatus.unverified}) for e, _ in results]
        if items:
            findings.append(Finding(kind=FindingKind.proof_unavailable, page_number=page_number,
                                    value="", field_path=None, location=None))
    else:
        for e, f in results:
            evidence.append(e)
            if f is not None:
                findings.append(f)

    # Righe di tabella (controllo 3).
    rows_expected = rows_found = 0
    if not proof_empty:
        proof_rows = _rows_from_cells(proof.cells)
        m_rows = _rows_from_cells(model_text.cells) + _rows_from_model_rows(model_rows)
        match = _match_rows(proof_rows, m_rows)
        pool: Counter[str] = Counter()          # DI03-15: tutti i dati del modello meno i consumati
        for m in m_rows:
            pool.update(m.keys)
        for i in match:
            pool.subtract(proof_rows[i].keys)
        rows_expected = len(proof_rows)
        rows_found = len(match)
        for i, p in enumerate(proof_rows):
            first = p.first
            where = Location(page_number=page_number, bbox=first.bbox if first else None,
                             cell=(CellRef(table_index=first.table_index, row=first.row,
                                           col=first.col) if first else None), field_path=None)
            keys_joined = ROW_SEPARATOR.join(normalize_token(t) for t in p.raws)
            if i in match:
                available: dict[str, list[str]] = {}
                for t in m_rows[match[i]].raws:
                    available.setdefault(normalize_token(t), []).append(t)
                original = ROW_SEPARATOR.join(available[normalize_token(t)].pop(0) for t in p.raws)
                status = EvidenceStatus.verified
            else:
                original = ROW_SEPARATOR.join(p.raws)
                status = EvidenceStatus.unverified
                moved = all(pool[k] >= n for k, n in p.keys.items())
                if moved:
                    pool.subtract(p.keys)
                findings.append(Finding(
                    kind=FindingKind.field_misplaced if moved else FindingKind.row_missing,
                    page_number=page_number, value=original, field_path=None, location=where))
            evidence.append(Evidence(
                subject=EvidenceSubject.table_row, value_original=original,
                value_normalized=keys_joined, status=status,
                evidence_source=EvidenceSource.text_layer_pdfplumber,
                independence=Independence.same_source, location=where))

    for tok in layer_disagreement:
        findings.append(Finding(kind=FindingKind.layer_disagreement, page_number=page_number,
                                value=tok, field_path=None, location=None))

    return PageVerdict(
        page_number=page_number, evidence=evidence, findings=findings,
        rows_expected=rows_expected, rows_found=rows_found,
        level=CheckLevel.needs_review if findings else CheckLevel.ok)


__all__ = ["Claim", "Finding", "FindingKind", "ModelRow", "PageVerdict", "verify_evidence"]
