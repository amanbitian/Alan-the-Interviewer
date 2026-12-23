"""The Coding practice walkthroughs: every solution runs, and the generated files are current."""
from __future__ import annotations

import importlib.util
from pathlib import Path

BUILD = Path(__file__).resolve().parents[2] / "tools" / "practice_guides" / "build.py"


def _load():
    spec = importlib.util.spec_from_file_location("practice_guides_build", BUILD)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_walkthroughs_are_complete_and_current():
    b = _load()
    files, index = b.build()  # runs every solution and its tests
    in_75 = [flag for _, flag in index["guides"].values()]
    assert (len(in_75), sum(in_75)) == (150, 75)
    # Question ids depend on row order in the data files, so a moved row shows up here too.
    generated = {p.name: p.read_text(encoding="utf-8") for p in b.OUT.glob("*.json")}
    assert generated == b.render(files, index), "run: python tools/practice_guides/build.py"
