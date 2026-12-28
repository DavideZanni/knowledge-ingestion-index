"""Test della prova di fedeltà (spec I03 §5). Solo dati sintetici."""

import logging

import pytest
from builders import cell, line, model_page, proof_page

from ingestion.models import (
    BBox,
    CellRef,
    CheckLevel,
    Evidence,
    EvidenceSource,
    EvidenceStatus,
    EvidenceSubject,
    Independence,
)
from ingestion.verify import evidence as ev
from ingestion.verify.evidence import (
    Claim,
    Finding,
    FindingKind,
    ModelRow,
    PageVerdict,
    verify_evidence,
)

V, U = EvidenceStatus.verified, EvidenceStatus.unverified
K = FindingKind


def run(proof, model, claims=(), saw=False, **kw):
    return verify_evidence(1, proof, model, list(claims), model_saw_text=saw, **kw)


def claim(value, label=None, path="f", subject=EvidenceSubject.field):
    return Claim(subject=subject, value=value, field_path=path, label=label)


def kinds(v):
    return [f.kind for f in v.findings]


def statuses(v):
    return [e.status for e in v.evidence]


def code(r):
    return f"72-00-{r:02d}"


def table(n_rows, table_index=0):
    return [c for r in range(n_rows)
            for c in (cell(table_index, r, 0, code(r)), cell(table_index, r, 1, f"desc {r}"))]


# --- Task 1 -------------------------------------------------------------------------------------


def test_tipi_costruibili():
    f = Finding(kind=K.row_missing, page_number=1, value="x", field_path=None, location=None)
    PageVerdict(page_number=1, evidence=[], findings=[f], rows_expected=0, rows_found=0,
                level=CheckLevel.ok)
    Claim(subject=EvidenceSubject.token, value="1", field_path=None, label=None)
    ModelRow(table_index=None, cells=["a"])
    with pytest.raises(ValueError):
        Finding(kind=K.row_missing, page_number=1, value="x", field_path=None, location=None,
                extra=1)
    with pytest.raises(ValueError):
        ModelRow(table_index=None, cells=[], extra=1)


def test_originale_conservato():
    v = run(proof_page(1, [line("72-00-00", 5000)]),
            model_page(1, [line("72‐00‐00", 5000)]))
    [e] = v.evidence
    assert e.status == V
    assert e.value_original == "72‐00‐00"
    assert e.value_normalized == "72-00-00"


def test_trattini_e_spazi_uguali():
    # `S/N 12 345` non contiene token per extract_tokens: lo spazio non separabile si prova
    # accanto a un codice, che è ciò che il livello testo produce davvero.
    p_txt, m_txt = "72‐00‐00-200‑801 S/N WS11", "72-00-00-200-801 S/N WS11"
    for proof_text, model_text in [(p_txt, m_txt), (m_txt, p_txt)]:
        v = run(proof_page(1, [line(proof_text, 5000)]), model_page(1, [line(model_text, 5000)]))
        assert statuses(v) == [V, V]
        assert v.level == CheckLevel.ok
        assert v.evidence[0].value_normalized == "72-00-00-200-801"


def test_raccolta_token_della_prova():
    proof = proof_page(1, [line("WS11 0,25", 5000)], [cell(0, 0, 1, "72-00-00")])
    occ = ev._collect_proof_tokens(proof)
    assert sorted(o.key for o in occ) == ["0,25", "72-00-00", "WS11"]
    c = next(o for o in occ if o.key == "72-00-00")
    assert c.cell == CellRef(table_index=0, row=0, col=1) and c.bbox == proof.cells[0].bbox
    ln = next(o for o in occ if o.key == "WS11")
    assert ln.cell is None and ln.bbox == proof.lines[0].bbox


def test_pagina_o_sorgente_sbagliati():
    ok_p, ok_m = proof_page(3), model_page(3)
    for args in [(3, ok_m, ok_m), (3, ok_p, ok_p), (4, ok_p, ok_m)]:
        with pytest.raises(ValueError) as exc:
            verify_evidence(args[0], args[1], args[2], [], model_saw_text=False)
        assert str(exc.value) == f"page {args[0]}"


# --- Task 2 -------------------------------------------------------------------------------------


def test_tutto_uguale():
    lines = [line("WS11 0,25", 5000), line("72-00-01", 5020)]
    v = run(proof_page(1, lines), model_page(1, lines))
    assert statuses(v) == [V, V, V] and v.findings == [] and v.level == CheckLevel.ok
    assert v.rows_found == v.rows_expected == 0


def test_numero_modificato():
    v = run(proof_page(1, [line("0,25", 5000)]), model_page(1, [line("0,52", 5000)]),
            [claim("0,52")])
    assert statuses(v) == [U] and v.level == CheckLevel.needs_review
    [f] = v.findings
    assert (f.kind, f.value, f.field_path, f.location) == (K.token_not_in_proof, "0,52", "f", None)


def test_multiinsieme():
    v = run(proof_page(1, [line("0,25", 5000)]),
            model_page(1, [line("0,25", 5000), line("0,25", 5020)]))
    assert statuses(v) == [V, U] and kinds(v) == [K.token_not_in_proof]


def test_cella_e_riga_stessa_occorrenza():
    c = cell(0, 0, 0, "0,25")
    proof = proof_page(1, [line("0,25", 0, bbox=c.bbox)], [c])
    v = run(proof, model_page(1, [line("0,25", 5000), line("0,25", 5020)]))
    tokens = [e.status for e in v.evidence if e.subject == EvidenceSubject.token]
    assert tokens == [V, U]


def test_token_in_piu_nella_prova():
    v = run(proof_page(1, [line("0,25 0,75 WS11", 5000)]), model_page(1, [line("0,25", 5000)]))
    assert statuses(v) == [V] and v.findings == []


@pytest.mark.parametrize("proof_text,model_text", [
    ("0,25", "0.25"), ("AB1C0", "AB1CO"), ("WS11", "WSI1"),
    ("72-00-00-200-801", "72-00-00-200-80"), ("ABC123", "ABC12"), ("ABC123", "ABC1"),
])
def test_varianti_non_equivalenti(proof_text, model_text):
    v = run(proof_page(1, [line(proof_text, 5000)]), model_page(1, [line(model_text, 5000)]))
    assert ev.extract_tokens(model_text), "il caso deve restare un token per extract_tokens"
    assert statuses(v) == [U] and kinds(v) == [K.token_not_in_proof]


def test_evidence_validata():
    v = run(proof_page(1, [line("0,25", 5000)], table(1)),
            model_page(1, [line("0,25", 5000)], table(1)), [claim("0,25", "x")])
    assert v.evidence
    for e in v.evidence:
        assert Evidence.model_validate(e.model_dump()) == e
        assert e.location.page_number == 1


# --- Task 3 -------------------------------------------------------------------------------------


def test_etichetta_e_valore_stessa_riga():
    proof = proof_page(1, [line("Condition: 0,25", 5000), line("Other 0,75", 5020)])
    v = run(proof, model_page(1), [claim("0,25", "Condition")])
    [e] = v.evidence
    assert e.status == V and e.subject == EvidenceSubject.field
    assert e.location.bbox == proof.lines[0].bbox and e.location.field_path == "f"
    assert v.findings == []


def test_etichetta_e_valore_stessa_riga_di_tabella():
    cells = [cell(0, 0, 0, "Condition"), cell(0, 0, 1, "0,25"), cell(0, 1, 0, "X"),
             cell(0, 1, 1, "0,75")]
    v = run(proof_page(1, cells=cells), model_page(1, cells=cells), [claim("0,25", "Condition")])
    e = v.evidence[0]
    assert e.status == V and e.location.cell == CellRef(table_index=0, row=0, col=1)
    assert e.location.bbox == cells[1].bbox


def test_numero_nella_riga_sbagliata():
    proof = proof_page(1, [line("A: 0,25", 5000), line("B: 0,75", 5020)])
    v = run(proof, model_page(1), [claim("0,75", "A")])
    assert statuses(v) == [U] and kinds(v) == [K.field_misplaced]
    assert v.findings[0].location.bbox == proof.lines[1].bbox
    cells = [cell(0, 0, 0, "A"), cell(0, 0, 1, "0,25"), cell(0, 1, 0, "B"), cell(0, 1, 1, "0,75")]
    v = run(proof_page(1, cells=cells), model_page(1, cells=cells), [claim("0,75", "A")])
    [f] = [f for f in v.findings if f.kind == K.field_misplaced]
    assert v.evidence[0].status == U
    assert f.location.cell == CellRef(table_index=0, row=1, col=1)
    assert K.token_not_in_proof not in kinds(v)


def test_campi_scambiati():
    proof = proof_page(1, [line("A: 0,25", 5000), line("B: 0,75", 5020)])
    v = run(proof, model_page(1), [claim("0,75", "A", "a"), claim("0,25", "B", "b")])
    assert statuses(v) == [U, U]
    assert [(f.kind, f.field_path) for f in v.findings] == [(K.field_misplaced, "a"),
                                                             (K.field_misplaced, "b")]


def test_etichetta_assente():
    v = run(proof_page(1, [line("A: 0,25", 5000)]), model_page(1), [claim("0,25", "Zeta")])
    assert statuses(v) == [U]
    [f] = v.findings
    assert f.kind == K.field_misplaced and f.location is None and v.level == CheckLevel.needs_review


def test_claim_senza_etichetta():
    v = run(proof_page(1, [line("A: 0,25", 5000)]), model_page(1), [claim("0,25")])
    assert statuses(v) == [V] and v.findings == []


def test_etichetta_ripetuta():
    # Limite noto DI03-5: con la stessa etichetta due volte non si distingue quale sia la
    # giusta; basta una unità che contenga etichetta e valore.
    proof = proof_page(1, [line("Condition 1,10", 5000), line("Condition 2,20", 5020)])
    v = run(proof, model_page(1), [claim("1,10", "Condition"), claim("2,20", "Condition")])
    assert statuses(v) == [V, V] and v.findings == []


def test_etichetta_senza_maiuscole_e_con_spazi():
    v = run(proof_page(1, [line("Part  Number: WS11", 5000)]), model_page(1),
            [claim("WS11", "  PART number  ")])
    assert statuses(v) == [V]


def test_etichetta_non_e_sottostringa_di_parola():
    v = run(proof_page(1, [line("Material 0,25", 5000)]), model_page(1), [claim("0,25", "A")])
    assert statuses(v) == [U] and kinds(v) == [K.field_misplaced]


def test_claim_occorrenza_non_riusata():
    v = run(proof_page(1, [line("A: 0,25", 5000)]), model_page(1),
            [claim("0,25", "A", "a"), claim("0,25", "A", "b")])
    assert statuses(v) == [V, U] and kinds(v) == [K.token_not_in_proof]


# --- Task 4 -------------------------------------------------------------------------------------


def test_riga_saltata():
    v = run(proof_page(1, cells=table(4)), model_page(1, cells=table(3)))
    assert (v.rows_expected, v.rows_found) == (4, 3)
    [f] = v.findings
    assert f.kind == K.row_missing and f.value == code(3) and v.level == CheckLevel.needs_review
    rows = [e for e in v.evidence if e.subject == EvidenceSubject.table_row]
    assert [e.status for e in rows] == [V, V, V, U]


def test_riga_con_piu_token_saltata():
    proof = [cell(0, 0, 0, "WS11"), cell(0, 0, 1, "0,25"), cell(0, 1, 0, "72-00-01")]
    v = run(proof_page(1, cells=proof), model_page(1, cells=proof[2:]))
    [f] = v.findings
    assert f.kind == K.row_missing and f.value == "WS11 | 0,25"
    assert f.location.cell == CellRef(table_index=0, row=0, col=0)


def test_token_spostati_non_riga_saltata():
    proof = [cell(0, 0, 0, "72-00-01"), cell(0, 0, 1, "0,25")]
    model = [cell(0, 0, 0, "72-00-01"), cell(0, 1, 0, "0,25")]
    v = run(proof_page(1, cells=proof), model_page(1, cells=model))
    assert K.row_missing not in kinds(v)
    assert kinds(v) == [K.field_misplaced] and v.rows_found == 0 and v.rows_expected == 1


def test_righe_identiche_uno_a_uno():
    proof = [cell(0, 0, 0, "72-00-01"), cell(0, 1, 0, "72-00-01")]
    v = run(proof_page(1, cells=proof), model_page(1, cells=proof[:1]))
    rows = [e.status for e in v.evidence if e.subject == EvidenceSubject.table_row]
    assert sorted(rows) == [U, V] and (v.rows_expected, v.rows_found) == (2, 1)
    assert kinds(v) == [K.row_missing]


def test_riga_con_celle_in_piu():
    model = [cell(0, 0, 0, code(0)), cell(0, 0, 1, "desc 0"), cell(0, 0, 2, "altro testo")]
    v = run(proof_page(1, cells=table(1)), model_page(1, cells=model))
    assert v.findings == [] and v.rows_found == 1


def test_cella_del_codice_vuota():
    model = [cell(0, 0, 0, ""), cell(0, 0, 1, "desc 0")]
    v = run(proof_page(1, cells=table(1)), model_page(1, cells=model))
    assert kinds(v) == [K.row_missing] and v.rows_found == 0


def test_tabella_senza_token():
    cells = [cell(0, 0, 0, "solo testo"), cell(0, 0, 1, "altro")]
    v = run(proof_page(1, cells=cells), model_page(1))
    assert v.rows_expected == 0 and v.findings == [] and v.level == CheckLevel.ok


def test_due_tabelle():
    proof = table(2, 0) + table(2, 1)
    model = table(2, 0) + table(1, 1)
    v = run(proof_page(1, cells=proof), model_page(1, cells=model))
    [f] = v.findings
    assert f.kind == K.row_missing and f.location.cell.table_index == 1
    assert (v.rows_expected, v.rows_found) == (4, 3)


def test_ordine_righe_modello_diverso():
    cells = table(3)
    reordered = [cell(0, 2 - c.row, c.col, c.text) for c in cells]
    v = run(proof_page(1, cells=cells), model_page(1, cells=reordered))
    assert v.findings == [] and v.rows_found == 3


def test_model_rows_opzionali():
    v = run(proof_page(1, cells=table(2)), model_page(1),
            model_rows=[ModelRow(table_index=None, cells=[code(0), "x"]),
                        ModelRow(table_index=0, cells=[code(1)])])
    assert v.findings == [] and v.rows_found == 2


def test_abbinamento_uno_a_uno_ottimo():
    # La riga 0 (un token) non deve rubare la riga del modello che serve alla riga 1.
    proof = [cell(0, 0, 0, "72-00-01"), cell(0, 1, 0, "72-00-01"), cell(0, 1, 1, "0,25")]
    model = [cell(0, 0, 0, "72-00-01"), cell(0, 0, 1, "0,25"), cell(0, 1, 0, "72-00-01")]
    v = run(proof_page(1, cells=proof), model_page(1, cells=model))
    assert v.rows_found == 2 and v.findings == []


# --- Task 5 -------------------------------------------------------------------------------------


def test_prova_vuota_mai_verificata():
    v = run(proof_page(1), model_page(1, [line("0,25", 5000)], table(1)), [claim("WS11", "A")])
    assert V not in statuses(v) and v.evidence
    assert kinds(v) == [K.proof_unavailable] and v.level == CheckLevel.needs_review
    assert (v.rows_found, v.rows_expected) == (0, 0)


def test_disaccordo_tra_estrattori():
    lines = [line("9.75 mm", 5000)]
    v = run(proof_page(1, lines), model_page(1, lines), layer_disagreement=["9.75"])
    assert statuses(v) == [V]
    [f] = v.findings
    assert (f.kind, f.value) == (K.layer_disagreement, "9.75")
    assert v.level == CheckLevel.needs_review


def test_independence_gradi():
    lines = [line("0,25", 5000)]
    for saw, grade in [(False, Independence.independent), (True, Independence.partial)]:
        [e] = run(proof_page(1, lines), model_page(1, lines), saw=saw).evidence
        assert e.status == V and e.independence == grade
        assert e.evidence_source == EvidenceSource.text_layer_pdfium
    cells = [cell(0, 0, 0, "0,25")]
    e = run(proof_page(1, cells=cells), model_page(1, [line("0,25", 5000)]), saw=True).evidence[0]
    assert (e.evidence_source, e.independence, e.status) == (
        EvidenceSource.text_layer_pdfplumber, Independence.same_source, V)


def test_cella_confermata_dalla_riga_conta_pdfium():
    c = cell(0, 0, 0, "0,25")
    proof = proof_page(1, [line("0,25", 0, bbox=c.bbox)], [c])
    [e] = [x for x in run(proof, model_page(1, [line("0,25", 5000)])).evidence
           if x.subject == EvidenceSubject.token]
    assert e.evidence_source == EvidenceSource.text_layer_pdfium
    assert e.location.cell == CellRef(table_index=0, row=0, col=0)


def test_nessun_testo_nei_messaggi(caplog):
    s = "SENTINEL-I03 WS11 0,25"
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(ValueError) as exc:
            verify_evidence(2, proof_page(1, [line(s, 5000)]), model_page(1, [line(s, 5000)]), [],
                            model_saw_text=False)
        run(proof_page(1, [line(s, 5000)]), model_page(1, [line("WS12 " + s, 5000)]),
            [claim("WS99", "SENTINEL-I03")])
        run(proof_page(1), model_page(1, [line(s, 5000)]))
    assert "SENTINEL" not in str(exc.value) and "WS11" not in str(exc.value)
    assert "SENTINEL" not in caplog.text and caplog.records == []


def test_determinismo():
    proof = proof_page(1, [line("A: 0,25 WS11", 5000)], table(3))
    model = model_page(1, [line("0,25 WS12", 5000)], table(2))
    cl = [claim("0,25", "A"), claim("WS99")]
    assert run(proof, model, cl, saw=True) == run(proof, model, cl, saw=True)


def test_modello_senza_dati():
    v = run(proof_page(1, [line("0,25", 5000)]), model_page(1))
    assert v.evidence == [] and v.level == CheckLevel.ok
    v = run(proof_page(1), model_page(1))
    assert v.evidence == [] and v.level == CheckLevel.ok


def test_claim_subject_table_row_rifiutato():
    with pytest.raises(ValueError) as exc:
        run(proof_page(1), model_page(1), [claim("0,25", subject=EvidenceSubject.table_row)])
    assert str(exc.value) == "page 1"


# --- Revisione 2 (spec I03 §11, D-40/D-41): valori non token -------------------------------------

NBSP = " "
FULL = "72-00-01-200-801"


def tokens_of(v):
    return [e.status for e in v.evidence if e.subject != EvidenceSubject.table_row]


@pytest.mark.parametrize("word", [
    "72-00-01-200-8011", "72-00-01-200801", "720001200801", "WS1l234", "72-OO-01-200-801",
    "72-10-00AB100", "CF6-80C2", "0,25Nm", "12/03/2026", "2026",
])
def test_candidati_riconosciuti(word):
    assert ev.extract_candidates(f"Part {word}.") == [word]


@pytest.mark.parametrize("text", [
    "Torque 0,25 Nm", f"Part {FULL}", "Serial WS11234", "Qty 12", "Nota libera senza codici",
    f"S/N 12{NBSP}345", "1) elenco", "descrizione", "(72-10-00) e AB100",
])
def test_nessun_candidato_non_token_in_testo_valido(text):
    cands = ev.extract_candidates(text)
    assert [c for c in cands if not ev.extract_tokens(c)] == []


def test_candidati_claim_accetta_ogni_cifra():
    assert ev.extract_candidates("Qty 12", claim=True) == ["12"]
    assert ev.extract_candidates("Qty 12") == []
    assert ev.extract_candidates("Condition", claim=True) == []


def test_candidato_con_token_dentro_usa_il_token():
    assert ev.extract_candidates("(WS11234),") == ["WS11234"]


# M1+ / M3+ / M3++ ---------------------------------------------------------------------------

M1_MUTATIONS = ["72-00-01-200-8011", "72-00-01-200801", "720001200801", "72-00-01-20-0801"]
M3_MUTATIONS = ["WS1l234", "WSl1234", "72-OO-01-200-801", "72-00-0l-200-801"]


@pytest.mark.parametrize("mut", M1_MUTATIONS + M3_MUTATIONS)
def test_M1_M3_testo_libero(mut):
    proof_text = "WS11234" if mut.startswith("WS") else FULL
    v = run(proof_page(1, [line(f"Part {proof_text}", 5000)]),
            model_page(1, [line(f"Part {mut}", 5000)]))
    assert statuses(v) == [U] and kinds(v) == [K.token_not_in_proof]
    assert v.level == CheckLevel.needs_review


@pytest.mark.parametrize("mut", M1_MUTATIONS + M3_MUTATIONS)
def test_M1_M3_claim_con_etichetta(mut):
    proof_text = "WS11234" if mut.startswith("WS") else FULL
    v = run(proof_page(1, [line(f"Part: {proof_text}", 5000)]), model_page(1),
            [claim(mut, "Part")])
    assert statuses(v) == [U]
    assert [(f.kind, f.field_path) for f in v.findings] == [(K.token_not_in_proof, "f")]


def test_M3_dentro_una_cella():
    proof = [cell(0, 0, 0, FULL), cell(0, 0, 1, "descr")]
    model = [cell(0, 0, 0, "72-OO-01-200-801"), cell(0, 0, 1, "descr")]
    v = run(proof_page(1, cells=proof), model_page(1, cells=model))
    assert K.token_not_in_proof in kinds(v)


def test_M3pp_codice_con_trattino_interno():
    v = run(proof_page(1, [line("Engine CF6-80C2", 5000)]),
            model_page(1, [line("Engine CF6-80C3", 5000)]))
    assert statuses(v) == [U] and kinds(v) == [K.token_not_in_proof]


# M12 ------------------------------------------------------------------------------------------


def test_M12a_claim_numerico_assente():
    v = run(proof_page(1, [line("Torque 5678", 5000)]), model_page(1), [claim("1234", "Torque")])
    assert statuses(v) == [U] and kinds(v) == [K.token_not_in_proof]
    assert v.findings[0].value == "1234" and v.findings[0].field_path == "f"


@pytest.mark.parametrize("value", ["", "-", "—", "  "])
def test_M12b_claim_senza_lettere_ne_cifre(value):
    v = run(proof_page(1, [line("Torque 0,25 72-00-01", 5000)]), model_page(1),
            [claim(value, "Torque")])
    assert len(v.evidence) == 1
    [e] = v.evidence
    assert e.status == U and e.subject == EvidenceSubject.field
    assert [(f.kind, f.field_path) for f in v.findings] == [(K.unverifiable_value, "f")]
    assert v.level == CheckLevel.needs_review


def test_M12c_testo_diverso_dalla_prova():
    v = run(proof_page(1, [line("Condition: Overhauled", 5000)]), model_page(1),
            [claim("Serviceable", "Condition")])
    assert statuses(v) == [U] and kinds(v) == [K.value_not_in_proof]
    assert v.findings[0].value == "Serviceable"


def test_M12d_testo_sotto_altra_etichetta():
    proof = proof_page(1, [line("Condition: Overhauled", 5000), line("Status: Serviceable", 5020)])
    v = run(proof, model_page(1), [claim("Serviceable", "Condition")])
    assert statuses(v) == [U] and kinds(v) == [K.field_misplaced]
    assert v.findings[0].location.bbox == proof.lines[1].bbox


def test_M12d_testo_etichetta_assente():
    v = run(proof_page(1, [line("Status: Serviceable", 5000)]), model_page(1),
            [claim("Serviceable", "Zeta")])
    assert kinds(v) == [K.field_misplaced]


def test_M12e_testo_con_prova_vuota():
    v = run(proof_page(1), model_page(1), [claim("Serviceable", "Condition")])
    assert statuses(v) == [U] and kinds(v) == [K.proof_unavailable]


def test_testo_verificato_con_maiuscole_diverse_nessun_finding():
    proof = proof_page(1, [line("Condition:  OVERHAULED", 5000)])
    v = run(proof, model_page(1), [claim("Overhauled", "Condition")])
    [e] = v.evidence
    assert e.status == V and e.subject == EvidenceSubject.field and e.location.bbox
    assert e.value_normalized == "overhauled" and v.findings == [] and v.level == CheckLevel.ok


def test_testo_verificato_in_cella_stessa_riga():
    cells = [cell(0, 0, 0, "Condition"), cell(0, 0, 1, "Overhauled"), cell(0, 1, 0, "Other"),
             cell(0, 1, 1, "Serviceable")]
    v = run(proof_page(1, cells=cells), model_page(1), [claim("Overhauled", "Condition")])
    [e] = v.evidence
    assert e.status == V and e.location.cell == CellRef(table_index=0, row=0, col=1)
    assert e.independence == Independence.same_source
    v = run(proof_page(1, cells=cells), model_page(1), [claim("Serviceable", "Condition")])
    assert kinds(v) == [K.field_misplaced]


def test_testo_senza_etichetta_ovunque_nella_prova():
    v = run(proof_page(1, [line("Overhauled by shop", 5000)]), model_page(1),
            [claim("overhauled")])
    assert statuses(v) == [V] and v.findings == []


def test_testo_a_confini_di_parola():
    v = run(proof_page(1, [line("Condition: Unserviceable", 5000)]), model_page(1),
            [claim("Serviceable", "Condition")])
    assert kinds(v) == [K.value_not_in_proof]


def test_testo_dash_unicode_e_spazi_non_separabili():
    v = run(proof_page(1, [line(f"Note: non{NBSP}re‐usable", 5000)]), model_page(1),
            [claim("non re-usable", "Note")])
    assert statuses(v) == [V] and v.findings == []


def test_testo_non_consumato():
    v = run(proof_page(1, [line("Condition: Overhauled", 5000)]), model_page(1),
            [claim("Overhauled", "Condition", "a"), claim("Overhauled", "Condition", "b")])
    assert statuses(v) == [V, V] and v.findings == []


def test_claim_numerico_stessa_riga_nessun_finding():
    v = run(proof_page(1, [line("Torque 1234", 5000)]), model_page(1), [claim("1234", "Torque")])
    assert statuses(v) == [V] and v.findings == []


def test_claim_intero_breve_si_verifica():
    ok = run(proof_page(1, [line("Qty: 12", 5000)]), model_page(1), [claim("12", "Qty")])
    assert statuses(ok) == [V] and ok.findings == []
    bad = run(proof_page(1, [line("Qty: 12", 5000)]), model_page(1), [claim("21", "Qty")])
    assert kinds(bad) == [K.token_not_in_proof]


def test_claim_con_unita_non_confronta_l_unita():
    v = run(proof_page(1, [line("Torque 0,25 Nm", 5000)]), model_page(1),
            [claim("0,25 N·m", "Torque")])
    assert statuses(v) == [V] and v.findings == []


# Negativi sui candidati -----------------------------------------------------------------------


def test_candidato_non_token_presente_in_prova():
    v = run(proof_page(1, [line("Engine CF6-80C2 on 12/03/2026", 5000)]),
            model_page(1, [line("Engine CF6‐80C2 on 12/03/2026", 5000)]))
    assert statuses(v) == [V, V] and v.findings == []


def test_interi_brevi_diversi_senza_allarme():
    # Limite dichiarato §11.8: `Qty 12` letto `Qty 21` nel testo libero non è protetto.
    v = run(proof_page(1, [line("Qty 12 item 3", 5000)]),
            model_page(1, [line("Qty 21 item 4", 5000)]))
    assert v.evidence == [] and v.findings == []


def test_numero_con_spazio_non_separabile_su_entrambi_i_lati():
    text = f"S/N 12{NBSP}345"
    v = run(proof_page(1, [line(text, 5000)]), model_page(1, [line(text, 5000)]))
    assert v.evidence == [] and v.findings == []


def test_parola_senza_cifre_corrotta_non_protetta():
    v = run(proof_page(1, [line("Condition ok", 5000)]),
            model_page(1, [line("Candition ok", 5000)]))
    assert v.findings == []


# M7+ / M10+ e DI03-15 ------------------------------------------------------------------------


def test_M7p_valore_nella_riga_accanto():
    proof = [cell(0, 0, 0, "72-10-00"), cell(0, 0, 1, "AB100"),
             cell(0, 1, 0, "72-10-01"), cell(0, 1, 1, "AB101")]
    model = [cell(0, 0, 0, "72-10-00"), cell(0, 0, 1, "AB100"), cell(0, 0, 2, "AB101"),
             cell(0, 1, 0, "72-10-01")]
    v = run(proof_page(1, cells=proof), model_page(1, cells=model))
    assert kinds(v) == [K.field_misplaced]
    assert K.row_missing not in kinds(v) and (v.rows_expected, v.rows_found) == (2, 1)


def test_pool_uno_a_uno_dopo_lo_spostamento():
    # Due righe della prova non abbinate con lo stesso token: nel pool ce n'è uno solo.
    proof = [cell(0, 0, 0, "72-10-00"), cell(0, 0, 1, "AB100"),
             cell(0, 1, 0, "72-10-01"), cell(0, 1, 1, "AB100"),
             cell(0, 2, 0, "72-10-02"), cell(0, 2, 1, "AB100")]
    model = [cell(0, 0, 0, "72-10-00"), cell(0, 0, 1, "AB100"), cell(0, 0, 2, "AB100"),
             cell(0, 1, 0, "72-10-01"), cell(0, 2, 0, "72-10-02")]
    v = run(proof_page(1, cells=proof), model_page(1, cells=model))
    assert sorted(kinds(v)) == sorted([K.field_misplaced, K.row_missing])


def test_M10p_celle_fuse_senza_spazio():
    proof = [cell(0, 0, 0, "72-10-00"), cell(0, 0, 1, "AB100")]
    model = [cell(0, 0, 0, "72-10-00AB100")]
    v = run(proof_page(1, cells=proof), model_page(1, cells=model))
    assert K.token_not_in_proof in kinds(v) and K.row_missing in kinds(v)


def test_M10_celle_fuse_con_spazio_negativo():
    proof = [cell(0, 0, 0, "72-10-00"), cell(0, 0, 1, "AB100")]
    model = [cell(0, 0, 0, "72-10-00 AB100")]
    v = run(proof_page(1, cells=proof), model_page(1, cells=model))
    assert v.findings == [] and v.rows_found == 1


# DI03-17 / DI03-18 ----------------------------------------------------------------------------


def test_model_rows_verificate_per_presenza():
    v = run(proof_page(1, cells=table(1)), model_page(1),
            model_rows=[ModelRow(table_index=0, cells=["72-00-0l", "desc 0"])])
    assert K.token_not_in_proof in kinds(v)
    ok = run(proof_page(1, cells=table(1)), model_page(1),
             model_rows=[ModelRow(table_index=0, cells=[code(0), "desc 0"])])
    assert ok.findings == [] and tokens_of(ok) == [V]


def test_model_rows_token_assente_dalla_prova():
    v = run(proof_page(1, [line("0,25", 5000)]), model_page(1),
            model_rows=[ModelRow(table_index=None, cells=["0,52"])])
    assert kinds(v) == [K.token_not_in_proof]


def test_deduplica_cella_in_bbox_riga_diversa():
    c = cell(0, 0, 0, "0,25")  # bbox 0,0 - 90,15
    proof = proof_page(1, [line("0,25", 0, bbox=BBox(x0=0, top=0, x1=400, bottom=30))], [c])
    assert len(ev._collect_proof_tokens(proof)) == 1
    v = run(proof, model_page(1, [line("0,25", 5000), line("0,25", 5020)]))
    assert tokens_of(v) == [V, U]


# --- Riparazione 2 (spec I03 rev. 3): prova completa, forma senza spazi, deduplica per riga ------


def with_extras(page, header_footer=(), deleted=()):
    from ingestion.models import TextSpan
    return page.model_copy(update={
        "header_footer": list(header_footer),
        "deleted_text": [TextSpan(text=t, page_number=page.page_number, bbox=None)
                         for t in deleted]})


def test_intestazione_e_piede_sono_prova():
    proof = with_extras(proof_page(1, [line("corpo", 5000)]),
                        header_footer=["Doc 72-00-99 rev AB123"])
    v = run(proof, model_page(1, [line("Doc 72-00-99 rev AB123", 10)]))
    assert v.findings == [] and set(statuses(v)) == {V}
    assert all(e.evidence_source == EvidenceSource.text_layer_pdfium for e in v.evidence)


def test_testo_barrato_e_prova():
    proof = with_extras(proof_page(1, [line("corpo", 5000)]), deleted=["vecchio 0,25"])
    v = run(proof, model_page(1, [line("vecchio 0,25", 5020)]))
    assert v.findings == [] and statuses(v) == [V]


def test_intestazione_non_copre_numero_diverso():
    proof = with_extras(proof_page(1, [line("corpo", 5000)]), header_footer=["Doc 72-00-99"])
    v = run(proof, model_page(1, [line("Doc 72-00-98", 10)]))
    assert kinds(v) == [K.token_not_in_proof]


def test_intestazione_del_modello_si_verifica():
    proof = proof_page(1, [line("corpo", 5000)])
    model = with_extras(model_page(1), header_footer=["Doc 72-00-99"])
    v = run(proof, model)
    assert kinds(v) == [K.token_not_in_proof] and v.findings[0].value == "72-00-99"


def test_intestazione_multiinsieme():
    proof = with_extras(proof_page(1, [line("x 72-00-99", 5000)]), header_footer=["Doc 72-00-99"])
    v = run(proof, model_page(1, [line("72-00-99", 5020), line("72-00-99", 5040),
                                  line("72-00-99", 5060)]))
    assert statuses(v) == [V, V, U]


def test_solo_intestazione_senza_corpo_resta_proof_unavailable():
    proof = with_extras(proof_page(1), header_footer=["Doc 72-00-99"])
    v = run(proof, model_page(1, [line("0,25", 10)]))
    assert kinds(v) == [K.proof_unavailable] and set(statuses(v)) == {U}


@pytest.mark.parametrize("proof_text,model_text", [
    ("0.38 mm", "0.38mm"),
    ("Torque: 12.5", "Torque:12.5"),
    ("0.38mm", "0.38 mm"),
    ("Torque:12.5", "Torque: 12.5"),
    ("(0.38 mm)", "0.38mm"),
])
def test_forma_senza_spazi_nessun_falso_allarme(proof_text, model_text):
    v = run(proof_page(1, [line(proof_text, 5000)]), model_page(1, [line(model_text, 5000)]))
    assert v.findings == [] and set(statuses(v)) == {V}


def test_forma_senza_spazi_conserva_originale():
    v = run(proof_page(1, [line("0.38 mm", 5000)]), model_page(1, [line("0.38mm", 5000)]))
    [e] = v.evidence
    assert e.value_original == "0.38mm"


@pytest.mark.parametrize("proof_text,model_text,bad", [
    ("0.38 mm", "0.83mm", "0.83mm"),
    ("0.38mm", "0.83 mm", "0.83"),
    ("Torque: 12.5", "Torque:12.6", "12.6"),
    ("12 34", "1234", "1234"),                      # due numeri fusi: non è unità né etichetta
    ("0.38 mm", "0.38cm", "0.38cm"),
])
def test_forma_senza_spazi_non_nasconde_mutazioni(proof_text, model_text, bad):
    v = run(proof_page(1, [line(proof_text, 5000)]), model_page(1, [line(model_text, 5000)]))
    assert [f.value for f in v.findings] == [bad] and kinds(v) == [K.token_not_in_proof]


def test_forma_senza_spazi_multiinsieme():
    v = run(proof_page(1, [line("0.38 mm", 5000)]),
            model_page(1, [line("0.38mm", 5000), line("0.38mm", 5020)]))
    assert statuses(v) == [V, U] and kinds(v) == [K.token_not_in_proof]


def test_forma_senza_spazi_non_attraversa_le_unita():
    proof = proof_page(1, [line("0.38", 5000), line("mm", 5020)])
    v = run(proof, model_page(1, [line("0.38mm", 5000)]))
    assert kinds(v) == [K.token_not_in_proof]


def test_forma_senza_spazi_rispetta_associazione():
    proof = proof_page(1, [line("Alfa 0.38 mm", 5000), line("Beta 9.9", 5020)])
    ok = run(proof, model_page(1), [claim("0.38mm", label="Alfa")])
    assert ok.findings == []
    bad = run(proof, model_page(1), [claim("0.38mm", label="Beta")])
    assert kinds(bad) == [K.field_misplaced]


def test_deduplica_per_riga_cella_e_riga_non_allineate():
    # la riga PDFium copre altre colonne: il centro della cella sta fuori dalla bbox della riga
    c = cell(0, 0, 0, "0,25")
    ln = line("0,25", 0, bbox=BBox(x0=200, top=0, x1=400, bottom=15))
    proof = proof_page(1, [ln], [c])
    assert len(ev._collect_proof_tokens(proof)) == 1
    v = run(proof, model_page(1, [line("0,25", 5000), line("0,25", 5020)]))
    assert tokens_of(v) == [V, U]


def test_ripetizione_inventata_in_tabella_rilevata():
    cells = [cell(0, 0, 0, "AB100"), cell(0, 0, 1, "desc"), cell(0, 1, 0, "AB200")]
    lines = [line("AB100 desc", 0, bbox=BBox(x0=200, top=0, x1=500, bottom=15)),
             line("AB200", 20, bbox=BBox(x0=200, top=20, x1=500, bottom=35))]
    proof = proof_page(1, lines, cells)
    mc = [cell(0, 0, 0, "AB100"), cell(0, 0, 1, "desc"), cell(0, 1, 0, "AB200"),
          cell(0, 2, 0, "AB100")]
    v = run(proof, model_page(1, cells=mc))
    bad = [f for f in v.findings if f.kind == K.token_not_in_proof]
    assert [f.value for f in bad] == ["AB100"]


def test_celle_ripetute_su_righe_diverse_non_gonfiano_ne_perdono():
    cells = [cell(0, r, 0, "0,25") for r in range(3)]
    lines = [line("0,25", r * 20, bbox=BBox(x0=200, top=r * 20, x1=500, bottom=r * 20 + 15))
             for r in range(3)]
    proof = proof_page(1, lines, cells)
    assert len(ev._collect_proof_tokens(proof)) == 3
    four = model_page(1, cells=cells + [cell(0, 3, 0, "0,25")])
    v = run(proof, four)
    assert statuses(v)[:3] == [V, V, V] and sum(s == U for s in statuses(v)) == 1


def test_cella_e_riga_su_bande_diverse_non_si_fondono():
    c = cell(0, 0, 0, "0,25")
    ln = line("0,25", 5000, bbox=BBox(x0=0, top=5000, x1=400, bottom=5015))
    assert len(ev._collect_proof_tokens(proof_page(1, [ln], [c]))) == 2


def test_header_out_of_place_kind_is_distinct_and_stable():
    assert K.header_out_of_place == "header_out_of_place"
    assert K.header_out_of_place is not K.field_misplaced
    assert K("header_out_of_place") is K.header_out_of_place
