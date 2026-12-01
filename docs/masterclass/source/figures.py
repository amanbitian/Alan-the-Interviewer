"""Figure registry. Diagram modules register figures with @fig; build.py reads them here."""
from __future__ import annotations

from typing import Callable

_REG: dict[str, dict] = {}


def fig(fid: str, title: str, caption: str, source: str = "", size: str = ""):
    """Register a figure. `source` = data provenance or the code it was drawn from."""
    def deco(fn: Callable[[], str]):
        if fid in _REG:
            raise ValueError(f"duplicate figure {fid}")
        _REG[fid] = {"fn": fn, "title": title, "caption": caption, "source": source, "size": size}
        return fn
    return deco


def all_figures() -> dict[str, dict]:
    import diagrams_core  # noqa: F401
    import diagrams_ai  # noqa: F401
    import diagrams_rt  # noqa: F401
    import charts  # noqa: F401
    import diagrams_speech  # noqa: F401
    import charts_speech  # noqa: F401
    import diagrams_prod  # noqa: F401
    out = {}
    for fid, f in _REG.items():
        out[fid] = {**f, "svg": f["fn"]()}
    return out
