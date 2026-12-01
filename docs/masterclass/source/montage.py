"""Contact sheets for visual review: python montage.py FILE.pdf OUTDIR [cols] [rows] [first-last] [zoom]."""
import sys
from pathlib import Path

import pymupdf

pdf, out = sys.argv[1], Path(sys.argv[2])
cols = int(sys.argv[3]) if len(sys.argv) > 3 else 2
rows = int(sys.argv[4]) if len(sys.argv) > 4 else 2
src = pymupdf.open(pdf)
first, last = (1, src.page_count)
if len(sys.argv) > 5:
    first, last = (int(x) for x in sys.argv[5].split("-"))
zoom = float(sys.argv[6]) if len(sys.argv) > 6 else 0.9
out.mkdir(parents=True, exist_ok=True)
w, h = src[0].rect.width, src[0].rect.height
per = cols * rows
sheet = 0
for start in range(first - 1, last, per):
    doc = pymupdf.open()
    page = doc.new_page(width=w * cols, height=h * rows)
    for i in range(per):
        n = start + i
        if n >= last:
            break
        r = pymupdf.Rect((i % cols) * w, (i // cols) * h, (i % cols + 1) * w, (i // cols + 1) * h)
        page.show_pdf_page(r, src, n)
        page.insert_text((r.x0 + 8, r.y0 + 14), f"p{n + 1}", fontsize=12, color=(1, 0, 0))
    sheet += 1
    page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom)).save(str(out / f"{Path(pdf).stem}-{sheet:02d}.png"))
print("sheets", sheet)
