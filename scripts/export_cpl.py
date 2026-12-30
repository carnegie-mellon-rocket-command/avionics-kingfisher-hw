#!/usr/bin/env python3
"""Regenerate jlcpcb/CPL.csv from the board, using JLC (EasyEDA) reference footprints.

Run with KiCad's Python. Rotation and Mid X/Y come from fitting each board
footprint to JLC's footprint for the BOM's LCSC number. Parts that cannot be
fitted keep KiCad's values and are listed. JLC's preview is the final word.
"""
import csv, json, math, subprocess, sys, time
from pathlib import Path
import pcbnew
sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_cpl import ANODE_ON_PAD1, SWAP, ROOT, ALIASES, URL, center, fit, polarity_numbers, reference_pads

cache = Path.home() / ".cache/check_cpl"
cache.mkdir(parents=True, exist_ok=True)

def origin(lcsc):
    """JLC footprint origin relative to its pad-box center, mm, y up."""
    data = json.loads((cache / f"{lcsc}.json").read_text())["result"]["packageDetail"]["dataStr"]
    pads = reference_pads(lcsc, cache, True, 0)
    xs, ys = [p[1] for p in pads], [p[2] for p in pads]
    ox, oy = float(data["head"]["x"]) * 0.254, -float(data["head"]["y"]) * 0.254
    return ox - (min(xs) + max(xs)) / 2, oy - (min(ys) + max(ys)) / 2

with (ROOT / "jlcpcb/BOM.csv").open() as f:
    lcsc = {d: r["LCSC Part #"] for r in csv.DictReader(f) for d in r["Designator"].split(",")}
board = pcbnew.LoadBoard(str(ROOT / "kingfisher.kicad_pcb"))
rows, review = [], []
for fp in board.GetFootprints():
    ref = fp.GetReference()
    if ref not in lcsc or fp.IsDNP():
        continue
    bottom = fp.IsFlipped()
    mine = [(ALIASES.get(p.GetNumber(), p.GetNumber()), p.GetPosition().x / 1e6, -p.GetPosition().y / 1e6)
            for p in fp.Pads() if p.GetNumber()]
    if ref in ANODE_ON_PAD1:
        mine = [(SWAP[n], x, y) for n, x, y in mine]
    xs, ys = [p[1] for p in mine], [p[2] for p in mine]
    x, y = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    kicad = fp.GetOrientationDegrees() % 360
    pads = None
    try:
        pads = reference_pads(lcsc[ref], cache, False, 10)
    except Exception as e:
        print(ref, "no reference:", e, file=sys.stderr)
    if not pads:
        rows.append([ref, x, y, bottom, kicad])
        review.append(f"{ref} ({lcsc[ref]}): no JLC footprint, KiCad angle used")
        continue
    angle, errors, by_name = fit(pads, mine, bottom)
    best = min(errors.values())
    ties = [a for a, e in errors.items() if e - best < 0.15]
    if angle is None:
        # Symmetric parts: take the tied angle closest to KiCad's own.
        want = (kicad + 180) % 360 if bottom else kicad
        angle = min(ties, key=lambda a: min((a - want) % 360, (want - a) % 360))
        if not (len(pads) == 2 and ref[0] in "RCL" and ref[:2] != "LE"):
            review.append(f"{ref} ({lcsc[ref]}): angle not certain, errors mm "
                          + " ".join(f"{a}={e:.2f}" for a, e in errors.items()))
    elif not by_name:
        review.append(f"{ref} ({lcsc[ref]}): shape matches, pin names do not")
    if best > 0.6:
        review.append(f"{ref} ({lcsc[ref]}): pads differ from JLC footprint by {best:.2f} mm")
    dx, dy = origin(lcsc[ref])
    if bottom:
        dx = -dx
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    x, y = x + dx * c - dy * s, y + dx * s + dy * c
    # JLC measures bottom parts as seen from the bottom.
    rows.append([ref, x, y, bottom, (-angle if bottom else angle) % 360])

key = lambda r: (r[0].rstrip("0123456789"), int("".join(c for c in r[0] if c.isdigit())))
with (ROOT / "jlcpcb/CPL.csv").open("w", newline="") as f:
    out = csv.writer(f)
    out.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
    for ref, x, y, bottom, rot in sorted(rows, key=key):
        out.writerow([ref, round(x, 4), round(y, 4), "Bottom" if bottom else "Top", float(rot)])
print(len(rows), "placed;", len(review), "to check by eye")
print("\n".join(sorted(review)))
