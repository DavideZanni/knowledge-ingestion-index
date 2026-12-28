"""Controlla un file trascritto dalle foto con le impronte che il blocco 2.1 di docs/COPILOT.md mostra sul PC.

uso: python strumenti/controlla.py FILE IMPRONTA [CONTROLLI]

FILE: il file trascritto, con le parole nascoste (§…§) com'erano sullo schermo.
IMPRONTA: le 8 lettere della riga «=== numero percorso · righe … · impronta …».
CONTROLLI: un file di testo con i 3 caratteri di ogni riga, uno per riga; dice quali righe sono sbagliate.
"""

import hashlib
import sys
from pathlib import Path


def impronta(testo: str, lunga: int) -> str:
    return hashlib.sha256(testo.encode("utf-8")).hexdigest()[:lunga]


def righe(file: Path) -> list[str]:
    testo = file.read_bytes().decode("utf-8-sig").replace("\r\n", "\n")
    return testo.removesuffix("\n").split("\n")


def sbagliate(lette: list[str], controlli: list[str]) -> list[int]:
    """I numeri delle righe che non tornano, comprese quelle in più o in meno."""
    quante = max(len(lette), len(controlli))
    return [
        n + 1
        for n in range(quante)
        if n >= len(lette) or n >= len(controlli) or impronta(lette[n], 3) != controlli[n]
    ]


def main(argomenti: list[str]) -> int:
    if len(argomenti) not in (2, 3):
        print(__doc__)
        return 2
    lette = righe(Path(argomenti[0]))
    if len(argomenti) == 3:
        errori = sbagliate(lette, Path(argomenti[2]).read_text("utf-8").split())
        print("righe da ricontrollare:", ", ".join(map(str, errori)) or "nessuna")
    uguale = impronta("\n".join(lette), 8) == argomenti[1]
    print("UGUALE al PC" if uguale else "DIVERSO dal PC", f"({len(lette)} righe)")
    return 0 if uguale else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
