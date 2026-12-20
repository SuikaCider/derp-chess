#!/usr/bin/env python3
"""Render the card templates as plain web pages, to look at (or screenshot) without Anki.

    python3 tests/card_harness.py OUT_DIR

Writes, per prototype note, `<w|b>-front.html` and `<w|b>-back.html` into OUT_DIR (and per term note in
tests/fixtures/term_notes.json, `term<N>-front.html` / `term<N>-back.html`), plus the card script
and piece images under their Anki media names. The page imitates Anki's reviewer: the card is 390 px
wide (an iPhone), the body has Anki's `card nightMode` classes, and a hostile button style (rounded,
padded, grey) stands in for Anki's own CSS, so a card style that loses to Anki shows up here.

The URL hash scripts taps, 300 ms apart:  w-front.html#d2,d4   (tap d2, then d4)
  btn:hint / btn:line / btn:reset   press a button
  w                                 wait one step
  carry:right|missed|shown          (back pages) what the front reported

Screenshot with headless Chrome (it will not go narrower than 500 px; the card stays 390 px):
  chrome --headless=new --window-size=390,780 --virtual-time-budget=2000 --screenshot=out.png "file://OUT_DIR/w-front.html#d2,d4"
--virtual-time-budget is how long the page runs before the shot, in ms (taps start at 500).
Headless shots catch pieces mid-slide (the page is right, the picture is not: check with --dump-dom), so
for stills add `<style>.dc-piece,.dc-ply{transition:none!important}</style>` before </head> of a copy.
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

CARD = Path(__file__).resolve().parents[1] / "card"
NOTES = Path(__file__).resolve().parent / "fixtures" / "prototype_notes.json"

HOSTILE = ("button{border-radius:9px;margin:3px;padding:6px 12px;background:#555;min-width:60px}"
           "body.nightMode{background:#2c2c2c}")

DRIVER = """<script>
function clickSq(sq){document.querySelector('[data-sq='+sq+']').click();}
const steps=(location.hash.slice(1)||'').split(',').filter(Boolean);
const cm=steps.find(s=>s.startsWith('carry:'));
if(cm)window.__dcCarry={key:document.querySelector('[data-f=Key]').textContent.trim(),outcome:decodeURIComponent(cm.slice(6))};
const acts=steps.filter(s=>!s.startsWith('carry:'));
setTimeout(()=>acts.forEach((a,i)=>setTimeout(()=>{
  if(a==='w')return;
  if(a.startsWith('btn:'))document.querySelector('[data-act='+a.slice(4)+']').click();else clickSq(a);
},300*i)),500);
</script>"""


def render(template: str, fields: dict, deck: str, tags: list[str]) -> str:
    f = dict(fields, Deck=deck, Tags=" ".join(tags))
    if "Punishments" in f and not isinstance(f["Punishments"], str):
        f["Punishments"] = json.dumps(f["Punishments"], ensure_ascii=False)
    template = re.sub(r"\{\{#(\w+)\}\}(.*?)\{\{/\1\}\}",
                      lambda m: m.group(2) if f.get(m.group(1)) else "", template, flags=re.S)
    template = re.sub(r"\{\{\^(\w+)\}\}(.*?)\{\{/\1\}\}",
                      lambda m: "" if f.get(m.group(1)) else m.group(2), template, flags=re.S)
    return re.sub(r"\{\{(\w+)\}\}", lambda m: f.get(m.group(1), ""), template)   # a field newer than the sample notes renders empty


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 1
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=True)
    for js in CARD.glob("_derp_chess_v*.js"):
        shutil.copy(js, out / js.name)
    for svg in (CARD / "pieces" / "cburnett").glob("*.svg"):
        shutil.copy(svg, out / f"_dc_cburnett_{svg.name}")
    css = (CARD / "style.css").read_text(encoding="utf-8")
    data = json.loads(NOTES.read_text(encoding="utf-8"))
    for note in data["notes"]:
        side = note["fields"]["Side"]
        for face in ("front", "back"):
            body = render((CARD / f"{face}.html").read_text(encoding="utf-8"), note["fields"], data["deck"], note["tags"])
            page = (f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
                    f"<style>{HOSTILE}</style><style>{css}</style></head>"
                    f'<body class="card nightMode" style="width:390px">{body}{DRIVER}</body></html>')
            (out / f"{side}-{face}.html").write_text(page, encoding="utf-8")
            print(f"  💾 {out / f'{side}-{face}.html'}")
    terms = json.loads((Path(__file__).resolve().parent / "fixtures" / "term_notes.json").read_text(encoding="utf-8"))
    for i, note in enumerate(terms["notes"], 1):
        for face in ("front", "back"):
            body = render((CARD / f"term_{face}.html").read_text(encoding="utf-8"), note["fields"], terms["deck"], note["tags"])
            page = (f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
                    f"<style>{HOSTILE}</style><style>{css}</style></head>"
                    f'<body class="card nightMode" style="width:390px">{body}{DRIVER}</body></html>')
            (out / f"term{i}-{face}.html").write_text(page, encoding="utf-8")
            print(f"  💾 {out / f'term{i}-{face}.html'}  ({note['fields']['Name']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
