"""Toglie il giro di notte da `avvio_sagemaker.ipynb` e da `.gitignore` (lo lancia il blocco 2.1).

Nel notebook la notte sta tutta nelle ultime celle: se non è così non tocca niente e lo dice. Il
resto del file resta uguale. Rilanciarlo non fa danni.
"""

import json
import re
import sys
from pathlib import Path

NIGHT = re.compile(r"notte|guardian", re.I)
IGNORED = re.compile(r"# Night run files .*|notte/")


def read(path: Path) -> tuple[str, str]:
    """Il testo con gli a capo semplici, e gli a capo che il file usa davvero."""
    text = path.read_bytes().decode("utf-8")
    return text.replace("\r\n", "\n"), "\r\n" if "\r\n" in text else "\n"


def write(path: Path, text: str, newline: str) -> None:
    path.write_bytes(text.replace("\n", newline).encode("utf-8"))


def as_text(notebook: dict, like: str) -> str | None:
    """Il notebook scritto com'era il file; None se non si riesce a riscriverlo uguale."""
    original = json.loads(like)
    for ascii_only in (False, True):
        for indent in (1, 2, 4):
            for end in ("\n", ""):
                if json.dumps(original, indent=indent, ensure_ascii=ascii_only) + end == like:
                    return json.dumps(notebook, indent=indent, ensure_ascii=ascii_only) + end
    return None


def clean_notebook(path: Path) -> str:
    text, newline = read(path)
    notebook = json.loads(text)
    cells = notebook["cells"]
    night = [i for i, cell in enumerate(cells) if NIGHT.search("".join(cell["source"]))]
    if not night:
        return "nel notebook la notte non c'è"
    first = night[0]
    if night != list(range(first, len(cells))) or first == 0:
        return f"FERMO: nel notebook la notte è anche nelle celle {[i + 1 for i in night]}"
    notebook["cells"] = cells[:first]
    new = as_text(notebook, text)
    if new is None:
        return "FERMO: il notebook è scritto in un modo che non so rifare uguale"
    write(path, new, newline)
    return f"tolte {len(night)} celle dal notebook, ne restano {first}"


def clean_gitignore(path: Path) -> str:
    text, newline = read(path)
    lines = text.split("\n")
    kept = [line for line in lines if not IGNORED.fullmatch(line.strip())]
    if len(kept) < len(lines):
        write(path, "\n".join(kept), newline)
    return f"{len(lines) - len(kept)} righe da .gitignore"


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print("La notte:", clean_notebook(Path("avvio_sagemaker.ipynb")) + ",",
          clean_gitignore(Path(".gitignore")))
