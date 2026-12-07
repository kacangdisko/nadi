"""Check the notebooks in notebooks/: valid notebook files whose code parses.

    python scripts/check_notebooks.py

Run in CI. Outputs, Colab metadata and edits made in Colab are all fine; what fails is a
broken file or a code cell with a syntax error. Lines that Jupyter itself handles
(``!shell`` commands and ``%magics``) are skipped.
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import nbformat as nbf

NOTEBOOKS = Path(__file__).resolve().parents[1] / "notebooks"


def _python_only(source: str) -> str:
    return "\n".join("" if line.lstrip().startswith(("!", "%")) else line for line in source.splitlines())


def check(path: Path) -> list[str]:
    try:
        nb = nbf.read(path, as_version=4)
        nbf.validate(nb)
    except Exception as err:  # noqa: BLE001 - unreadable or invalid notebook
        return [f"{path.name}: not a valid notebook ({err})"]
    errors = []
    for i, cell in enumerate(nb.cells):
        if cell.cell_type != "code":
            continue
        try:
            ast.parse(_python_only(cell.source))
        except SyntaxError as err:
            errors.append(f"{path.name}, cell {i}, line {err.lineno}: {err.msg}")
    return errors


def main() -> int:
    paths = sorted(NOTEBOOKS.glob("*.ipynb"))
    if not paths:
        print("::error::no notebooks found")
        return 1
    errors = [e for p in paths for e in check(p)]
    for e in errors:
        print(f"::error::{e}")
    print(f"{len(paths)} notebooks checked, {len(errors)} problem(s)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
