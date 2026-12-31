"""Le sigle di un disegno valgono anche dove il modello scrive «Labels:» e non dice «figura»."""

import pytest
from extractors.test_righe_di_tabella_altrove import BAD, GOOD, judge


@pytest.mark.parametrize("last", ["A3", "A4"])      # A4 il modello l'ha saltata: è nel PDF
def test_le_sigle_del_pdf_sono_quelle_del_disegno(last: str) -> None:
    assert judge([["A1", "A2", last]], "> Labels: A1, A2, A3", ["A1 A2"]) is GOOD


@pytest.mark.parametrize("row", [["A4", "5 mm"], ["A4", "12,55"], ["A4", "no crack allowed"]])
def test_una_riga_con_una_misura_o_una_parola_resta_persa(row: list[str]) -> None:
    assert judge([row], "> Labels: A1, A2, A3", ["A1 A2"]) is BAD
