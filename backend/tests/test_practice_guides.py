"""The practice walkthroughs and lessons: every example runs, and the generated files are current."""
from __future__ import annotations

import importlib.util
import re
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
    lessons, sql = b.build_extras()  # every lesson and SQL question, or it fails
    assert (len(lessons), sum(map(len, sql.values()))) == (29, 99)
    design, design_lessons = b.build_design()
    assert (len(design_lessons), sum(len(v) for k, v in design.items() if k != "index")) == (14, 157)
    lessons |= design_lessons
    generated = {p: p.read_text(encoding="utf-8") for folder in b.OUT.values() for p in folder.glob("*.json")}
    assert generated == b.render(files, index, lessons, sql, design), "run: python tools/practice_guides/build.py"


LIGHT = {
    "hi": "#3b5bdb",
    "alt": "#f59f00",
    "water": "#339af0",
    "soft": "rgba(127, 127, 127, 0.08)",
    "line": "#f0f0f0",
    "card": "#ffffff",
    "text": "rgba(0, 0, 0, 0.88)",
    "muted": "rgba(0, 0, 0, 0.45)",
}
DARK = {
    "line": "#2a2d33",
    "card": "#141414",
    "text": "rgba(255, 255, 255, 0.85)",
    "muted": "rgba(255, 255, 255, 0.45)",
}
# Every colour a diagram rule uses, in file order.
USES = """
line muted line soft alt 24% alt hi 26% hi text muted muted line soft muted muted muted 45%
hi alt water 45% water 28% soft muted 55% hi line muted muted muted text card soft line hi 26% card hi
""".split()


def test_diagram_colours_are_locked():
    """The owner approved these colours. Do not update this test to match a change they did not ask for."""
    practice = BUILD.parents[2] / "frontend" / "src" / "pages" / "practice"
    css = re.sub(r"/\*.*?\*/", "", (practice / "diagram.css").read_text(encoding="utf-8"), flags=re.S)
    light, dark, theme, rules = css.split("}", 3)
    assert light.split("{")[0].strip() == ".gd"
    assert dark.split("{")[0].strip() == ":root[data-theme='dark'] .gd"
    assert dict(re.findall(r"--gd-([a-z]+): ([^;]+);", light)) == LIGHT
    assert dict(re.findall(r"--gd-([a-z]+): ([^;]+);", dark)) == DARK
    assert "".join(theme.split()) == ".gd-theme{--pr-accent:#3b5bdb;"
    # The rules use only those colours, each in its approved place and strength.
    assert re.findall(r"var\(--gd-([a-z]+)\)|(?<=\) )(\d+%)", rules) == [
        ("", u) if u.endswith("%") else (u, "") for u in USES
    ]
    assert not re.search(r"--(pr|buddy)-|--gd-[a-z]+:|#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", rules)
    # Nothing outside diagram.css restyles a diagram.
    src = practice.parents[1]
    others = [p for p in src.rglob("*") if p.suffix in {".css", ".ts", ".tsx"} and p.name != "diagram.css"]
    assert [p.name for p in others if re.search(r"--gd-", p.read_text(encoding="utf-8"))] == []
    shared = (practice / "practice.css").read_text(encoding="utf-8")
    own = r"\.gd[\s,{]|\.gd-theme|\.gd-(row|flow|cell|ptr|index|arrow|step|grid|bar|water|box|interval|track|span|stack|svg|edge|node)"
    assert not re.search(own, shared)
