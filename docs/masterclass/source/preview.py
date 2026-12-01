"""Render PDF pages to PNG for visual inspection: python preview.py FILE.pdf OUTDIR [pages] [dpi] [clip:x0,y0,x1,y1]."""
import sys
from pathlib import Path
import pymupdf
pdf, out = sys.argv[1], Path(sys.argv[2])
pages = sys.argv[3] if len(sys.argv) > 3 else "all"
dpi = int(sys.argv[4]) if len(sys.argv) > 4 else 70
clip = None
if len(sys.argv) > 5:
    clip = pymupdf.Rect(*map(float, sys.argv[5].split(",")))
d = pymupdf.open(pdf)
idx = range(d.page_count) if pages == "all" else [int(p) - 1 for p in pages.split(",")]
out.mkdir(parents=True, exist_ok=True)
for i in idx:
    d[i].get_pixmap(dpi=dpi, clip=clip).save(str(out / f"{Path(pdf).stem[:6]}-{i + 1:03d}.png"))
print("ok", len(list(idx)))
