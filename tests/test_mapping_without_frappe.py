"""The mapping imports nothing of Frappe or ERPNext (ADR-002), nor does the reading of received
files and its child process (ADR-004), checked where they are importable, as in a bench:
stand-ins on the import path that leave a mark when imported."""

import os
import subprocess
import sys
from pathlib import Path

# Imports every module of the mapping, and the reading's, in a fresh interpreter.
USE = """
import importlib, pkgutil, sys
import haflinger_saddle.mapping as mapping
for module in pkgutil.walk_packages(mapping.__path__, "haflinger_saddle.mapping."):
    importlib.import_module(module.name)
importlib.import_module("haflinger_saddle.reading")
importlib.import_module("haflinger_saddle.reading_child")
print(sorted({name.split(".")[0] for name in sys.modules} & {"frappe", "erpnext"}))
"""


def test_the_mapping_loads_no_frappe(tmp_path: Path) -> None:
    marks = tmp_path / "marks"
    marks.mkdir()
    for name in ("frappe", "erpnext"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "__init__.py").write_text(
            f"from pathlib import Path\nPath({str(marks / name)!r}).touch()\n", encoding="utf-8"
        )
    path = os.pathsep.join(filter(None, [str(tmp_path), os.environ.get("PYTHONPATH")]))
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", USE],
        env=os.environ | {"PYTHONPATH": path},
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "[]"
    assert not list(marks.iterdir())


def test_the_stand_ins_would_be_found(tmp_path: Path) -> None:
    """The check above would see an import: a stand-in is what `import frappe` finds."""
    (tmp_path / "frappe").mkdir()
    (tmp_path / "frappe" / "__init__.py").write_text("", encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-c", "import frappe; print(frappe.__file__)"],
        env=os.environ | {"PYTHONPATH": str(tmp_path)},
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    assert result.stdout.strip() == str(tmp_path / "frappe" / "__init__.py")
