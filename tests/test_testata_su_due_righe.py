"""La testata scritta in una riga o in due, e il nome del motore, non sono numeri diversi."""

from test_numeri_diversi import NEW, OLD, _record

from ingestion.trial_numbers import NumbersCount, compare


def test_la_testata_in_due_righe_e_la_stessa() -> None:
    old = _record(OLD, "Limit 0.35", "Bolt 12", "Gap 1.5")
    new = _record(NEW, "RN-1-77 - SHEET/Foglio 2/11\nLimit 0.35", "RN-1-77 -\nBolt 12",
                  "- RN-1-77\nGap 1.5")
    assert compare(old, new, NumbersCount()) == []


def test_il_nome_del_motore_da_solo_non_si_guarda() -> None:
    assert compare(_record(OLD, "Limit 0.35"), _record(NEW, "EJ200\nLimit 0.35"),
                   NumbersCount()) == []
    found = compare(_record(OLD, "Limit 0.35"), _record(NEW, "EJ200 fan 250\nLimit 0.35"),
                    NumbersCount())
    assert "250" in {d.now for d in found}
