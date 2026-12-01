# alan_design.docx sources

Rebuild the book:

```bash
cd "Alan/conversation/alan_design_src"
npm init -y >/dev/null && PUPPETEER_SKIP_DOWNLOAD=1 npm install docx@9.0.2 @mermaid-js/mermaid-cli@11.4.0
python3 make_diagrams.py   # writes diagrams/*.mmd (it writes to ./d — move or edit the path)
for f in diagrams/*.mmd; do npx mmdc -p puppeteer.json -c theme.json -i "$f" -o "${f%.mmd}.png" -s 2.5 -b white -w 1300; done
node build_book.js ../alan_design.docx
```

- `ch_a.js`, `ch_b.js`, `ch_c.js`: chapters 1–19 (blocks: p, b, n, h2, h3, tbl, img, box, code)
- `qa.js`: the 60 questions (chapter 20)
- `build_book.js`: typesetting (cover, parts, callout boxes, tables, figures, appendices). `FROM=<index> node build_book.js out.docx` builds a single-chapter preview.
- `theme.json`: diagram theme; colour classes are defined in `make_diagrams.py`.
