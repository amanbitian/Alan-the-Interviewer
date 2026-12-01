"""A small vector-diagram toolkit. Every figure in the masterclass is drawn with it,
so all diagrams share one visual language and stay sharp when zoomed.

Coordinates are SVG user units (1 unit ~ 1 CSS px at 100 % width).
"""
from __future__ import annotations

import html
import math
from dataclasses import dataclass

FONT = "'Segoe UI', 'Helvetica Neue', Arial, sans-serif"
MONO = "Consolas, 'Cascadia Mono', monospace"

# Restrained palette: (fill, stroke, text)
KINDS = {
    "default": ("#f8fafc", "#475569", "#0f172a"),
    "browser": ("#eff6ff", "#2563eb", "#1e3a8a"),
    "api": ("#ecfeff", "#0e7490", "#164e63"),
    "service": ("#f0fdf4", "#15803d", "#14532d"),
    "model": ("#faf5ff", "#7c3aed", "#4c1d95"),
    "store": ("#fffbeb", "#b45309", "#78350f"),
    "risk": ("#fef2f2", "#b91c1c", "#7f1d1d"),
    "ext": ("#f1f5f9", "#64748b", "#334155"),
    "note": ("#fefce8", "#ca8a04", "#713f12"),
    "dark": ("#1e293b", "#0f172a", "#f8fafc"),
    "accent": ("#2563eb", "#1d4ed8", "#ffffff"),
    "ok": ("#dcfce7", "#16a34a", "#14532d"),
    "warn": ("#ffedd5", "#ea580c", "#7c2d12"),
    "muted": ("#ffffff", "#cbd5e1", "#475569"),
}
INK = "#334155"


def esc(s: str) -> str:
    return html.escape(str(s), quote=True)


@dataclass
class Box:
    x: float
    y: float
    w: float
    h: float

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2

    @property
    def n(self):
        return (self.cx, self.y)

    @property
    def s(self):
        return (self.cx, self.y + self.h)

    @property
    def e(self):
        return (self.x + self.w, self.cy)

    @property
    def w_(self):
        return (self.x, self.cy)

    def toward(self, px: float, py: float):
        """Where the segment from this box's centre to (px, py) leaves the box."""
        dx, dy = px - self.cx, py - self.cy
        if dx == 0 and dy == 0:
            return (self.cx, self.cy)
        tx = (self.w / 2) / abs(dx) if dx else float("inf")
        ty = (self.h / 2) / abs(dy) if dy else float("inf")
        t = min(tx, ty)
        return (self.cx + dx * t, self.cy + dy * t)

    def at(self, side: str, frac: float = 0.5):
        """Point on a side: side in n/s/e/w, frac along it (0..1)."""
        if side == "n":
            return (self.x + self.w * frac, self.y)
        if side == "s":
            return (self.x + self.w * frac, self.y + self.h)
        if side == "e":
            return (self.x + self.w, self.y + self.h * frac)
        return (self.x, self.y + self.h * frac)


class D:
    """One diagram. Call methods, then `.svg()`."""

    def __init__(self, w: int, h: int, title: str | None = None):
        self.w, self.h = w, h
        self.parts: list[str] = []
        self.title = title
        self._markers: set[str] = set()

    # ── primitives ─────────────────────────────────────────────────────────
    def _marker(self, color: str) -> str:
        mid = "m" + color.strip("#")
        if mid not in self._markers:
            self._markers.add(mid)
            self.parts.insert(0, (
                f'<defs><marker id="{mid}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{color}"/></marker></defs>'))
        return mid

    def text(self, x, y, s, size=11, anchor="middle", weight="normal", color=INK, mono=False, italic=False):
        lines = str(s).split("\n")
        fam = MONO if mono else FONT
        style = ' font-style="italic"' if italic else ""
        dy0 = -(len(lines) - 1) * size * 0.6
        for i, line in enumerate(lines):
            self.parts.append(
                f'<text x="{x:.1f}" y="{y + dy0 + i * size * 1.2:.1f}" font-family="{fam}" font-size="{size}" '
                f'font-weight="{weight}" fill="{color}" text-anchor="{anchor}" dominant-baseline="middle"{style}>{esc(line)}</text>')

    def box(self, x, y, w, h, label="", kind="default", sub=None, size=11.5, rx=7, mono=False, bold=True, dashed=False) -> Box:
        fill, stroke, tc = KINDS.get(kind, KINDS["default"])
        dash = ' stroke-dasharray="5 4"' if dashed else ""
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="1.4"{dash}/>')
        if label:
            if sub:
                self.text(x + w / 2, y + h / 2 - size * 0.55 * (1 + sub.count("\n")), label, size, weight="600" if bold else "normal", color=tc, mono=mono)
                self.text(x + w / 2, y + h / 2 + size * 0.75 * (1 + label.count("\n")) * 0.9, sub, size - 2, color=tc, mono=mono)
            else:
                self.text(x + w / 2, y + h / 2, label, size, weight="600" if bold else "normal", color=tc, mono=mono)
        return Box(x, y, w, h)

    def pill(self, x, y, label, kind="accent", size=10, pad=8) -> Box:
        w = len(label) * size * 0.58 + 2 * pad
        return self.box(x - w / 2, y - size, w, size * 2, label, kind, size=size, rx=size)

    def region(self, x, y, w, h, title="", kind="muted", title_side="left"):
        fill, stroke, tc = KINDS.get(kind, KINDS["muted"])
        self.parts.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="{fill}" fill-opacity="0.55" '
                          f'stroke="{stroke}" stroke-width="1.2" stroke-dasharray="6 4"/>')
        if title:
            tx = x + 10 if title_side == "left" else x + w - 10
            self.text(tx, y + 13, title, 10.5, anchor="start" if title_side == "left" else "end", weight="700", color=tc)

    def line(self, pts, color=INK, width=1.4, dashed=False, arrow=True, both=False):
        mid = self._marker(color)
        d = "M" + " L".join(f"{px:.1f},{py:.1f}" for px, py in pts)
        dash = ' stroke-dasharray="5 4"' if dashed else ""
        end = f' marker-end="url(#{mid})"' if arrow else ""
        start = f' marker-start="url(#{mid})"' if both else ""
        self.parts.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}"{dash}{end}{start}/>')

    def arrow(self, a, b, label=None, color=INK, dashed=False, both=False, lpos=0.5, loff=(0, -8), size=10, via=None, curve=0.0, at=None):
        """Arrow from point a to point b. `via` = list of corner points; `curve` bends a straight arrow."""
        if curve:
            mid = self._marker(color)
            mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
            dx, dy = b[0] - a[0], b[1] - a[1]
            L = math.hypot(dx, dy) or 1
            cx, cy = mx - dy / L * curve, my + dx / L * curve
            dash = ' stroke-dasharray="5 4"' if dashed else ""
            self.parts.append(f'<path d="M{a[0]:.1f},{a[1]:.1f} Q{cx:.1f},{cy:.1f} {b[0]:.1f},{b[1]:.1f}" fill="none" stroke="{color}" '
                              f'stroke-width="1.4"{dash} marker-end="url(#{mid})"/>')
            if label:
                self.label(cx * 0.5 + mx * 0.5 + loff[0], cy * 0.5 + my * 0.5 + loff[1], label, size, color)
            return
        pts = [a, *(via or []), b]
        self.line(pts, color=color, dashed=dashed, both=both)
        if label and at:
            self.label(at[0], at[1], label, size, color)
        elif label:
            # Label on the longest segment.
            segs = list(zip(pts, pts[1:]))
            (p, q) = max(segs, key=lambda s: math.hypot(s[1][0] - s[0][0], s[1][1] - s[0][1]))
            lx, ly = p[0] + (q[0] - p[0]) * lpos, p[1] + (q[1] - p[1]) * lpos
            self.label(lx + loff[0], ly + loff[1], label, size, color)

    def label(self, x, y, s, size=10, color=INK, bg="#ffffff"):
        lines = str(s).split("\n")
        wmax = max(len(l) for l in lines) * size * 0.56 + 6
        hh = len(lines) * size * 1.2 + 2
        self.parts.append(f'<rect x="{x - wmax / 2:.1f}" y="{y - hh / 2:.1f}" width="{wmax:.1f}" height="{hh:.1f}" rx="3" fill="{bg}" fill-opacity="0.92"/>')
        self.text(x, y, s, size, color=color)

    def raw(self, s: str):
        self.parts.append(s)

    def svg(self) -> str:
        body = "\n".join(self.parts)
        return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" width="100%" '
                f'style="max-width:{self.w}px" role="img">{body}</svg>')


# ── higher-level generators ───────────────────────────────────────────────

def sequence(participants: list[tuple[str, str]], messages: list[tuple], width: int = 760, row: int = 30,
             top: int = 20, notes_w: int = 0) -> str:
    """Sequence diagram.

    participants: [(label, kind)]
    messages: (from_idx, to_idx, label[, style]) with style in {"", "dash", "self"};
              ("note", idx_from, idx_to, text) draws a note across lifelines;
              ("group", text) starts a labelled band until ("end",).
    """
    n = len(participants)
    gap = (width - 40) / n
    xs = [20 + gap * (i + 0.5) for i in range(n)]
    steps = sum(1 for m in messages if m[0] not in ("end",))
    height = top + 50 + steps * row + 30
    d = D(width, height)
    bw = min(gap - 12, 150)
    for (label, kind), x in zip(participants, xs):
        d.box(x - bw / 2, top, bw, 38, label, kind, size=11)
        d.line([(x, top + 38), (x, height - 10)], color="#94a3b8", width=1, dashed=True, arrow=False)
    y = top + 62
    group_start = None
    for m in messages:
        if m[0] == "group":
            group_start = (y - row / 2 + 4, m[1])
            continue
        if m[0] == "end":
            if group_start:
                y0, t = group_start
                d.parts.insert(0, f'<rect x="12" y="{y0:.1f}" width="{width - 24}" height="{y - y0 - row / 2 + 2:.1f}" rx="6" '
                                  f'fill="#f1f5f9" stroke="#94a3b8" stroke-dasharray="4 3"/>'
                                  f'<text x="18" y="{y0 + 10:.1f}" font-family="{FONT}" font-size="9.5" font-weight="700" fill="#475569">{esc(t)}</text>')
                group_start = None
            continue
        if m[0] == "note":
            _, i, j, text = m
            x0, x1 = min(xs[i], xs[j]) - bw / 2 + 10, max(xs[i], xs[j]) + bw / 2 - 10
            need = len(text) * 5.4 + 16
            if x1 - x0 < need:
                cx = (x0 + x1) / 2
                x0, x1 = cx - need / 2, cx + need / 2
            if x0 < 12:
                x1, x0 = x1 + (12 - x0), 12
            if x1 > width - 12:
                x0, x1 = x0 - (x1 - width + 12), width - 12
            d.box(x0, y - row / 2 + 3, x1 - x0, row - 6, text, "note", size=9.5, bold=False)
            y += row
            continue
        i, j, label = m[0], m[1], m[2]
        style = m[3] if len(m) > 3 else ""
        if i == j or style == "self":
            x = xs[i]
            d.line([(x, y - 8), (x + 34, y - 8), (x + 34, y + 6), (x + 4, y + 6)], color=INK)
            d.text(x + 40, y - 1, label, 9.5, anchor="start")
        else:
            d.arrow((xs[i], y), (xs[j] + (-4 if j > i else 4), y), color="#1e3a8a" if style != "dash" else "#64748b",
                    dashed=style == "dash")
            d.label((xs[i] + xs[j]) / 2, y - 9, label, 9.5)
        y += row
    return d.svg()


def timeline(lanes: list[str], bars: list[tuple], t_max: float, width: int = 760, unit: str = "s", lane_h: int = 34,
             ticks: float | None = None, marks: list[tuple] | None = None, label_w: int = 150) -> str:
    """Gantt-style timeline. bars: (lane_idx, start, end, label, kind). marks: (t, text)."""
    top = 46 if marks else 28
    height = top + lane_h * len(lanes) + 46
    d = D(width, height)
    x0, x1 = label_w, width - 20
    sx = lambda t: x0 + (x1 - x0) * t / t_max
    for i, lane in enumerate(lanes):
        y = top + i * lane_h
        d.raw(f'<rect x="{x0}" y="{y}" width="{x1 - x0}" height="{lane_h}" fill="{"#f8fafc" if i % 2 else "#ffffff"}"/>')
        d.text(x0 - 8, y + lane_h / 2, lane, 10.5, anchor="end", weight="600")
    for lane, s, e, label, kind in bars:
        y = top + lane * lane_h + 5
        bw = max(2, sx(e) - sx(s))
        fits = len(label) * 5.4 <= bw - 6
        d.box(sx(s), y, bw, lane_h - 10, label if fits else "", kind, size=9.5, rx=4, bold=False)
        if label and not fits:
            d.text(sx(e) + 3, y + (lane_h - 10) / 2, label, 8.8, anchor="start", color="#334155")
    step = ticks or (t_max / 10)
    t = 0.0
    yb = top + lane_h * len(lanes)
    while t <= t_max + 1e-9:
        d.line([(sx(t), yb), (sx(t), yb + 5)], color="#64748b", arrow=False)
        d.text(sx(t), yb + 14, f"{t:g}", 9.5, color="#475569")
        t += step
    d.text((x0 + x1) / 2, yb + 32, f"time ({unit})", 10, color="#475569")
    for i, (t, text) in enumerate(marks or []):
        d.line([(sx(t), top - 6), (sx(t), yb)], color="#b91c1c", dashed=True, arrow=False)
        d.text(sx(t), top - 12 - (i % 2) * 14, text, 9.5, color="#b91c1c", weight="600")
    return d.svg()


def table_grid(rows: list[list[str]], col_w: list[int], row_h: int = 26, header_kind: str = "dark", highlight=None,
               size=10.5) -> str:
    """A small matrix drawn as a figure (e.g. attention or confusion matrices)."""
    W = sum(col_w) + 2
    H = row_h * len(rows) + 2
    d = D(W, H)
    y = 1
    for r, row in enumerate(rows):
        x = 1
        for c, cell in enumerate(row):
            kind = header_kind if r == 0 or c == 0 else "muted"
            if highlight and (r, c) in highlight:
                kind = highlight[(r, c)]
            d.box(x, y, col_w[c], row_h, cell, kind, size=size, rx=0, bold=(r == 0 or c == 0))
            x += col_w[c]
        y += row_h
    return d.svg()
