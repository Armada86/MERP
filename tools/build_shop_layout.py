"""Builds the shop layout assets from the original drawing (assets/source/shop_station_layout_rev_A.pdf, needs `pdftocairo`).

  python tools/build_shop_layout.py

Writes  assets/shop_layout_bg.svg     the part of the drawing that is not edited (walls, doors, paving, text of rooms ...), cropped
        assets/shop_layout_shapes.json the machines / storage areas as shapes (x, y, w, h in drawing points, label, rotated text)
The sheet frame with its ruler, the title block, the revisions table and the compass are left out on purpose, and so is everything outside the building (see BUILDING). The labels of the machines are
typed in LABELS below: the PDF has no text, only outlines of letters (which are removed from the background where a shape has its label)."""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PDF = ROOT / "assets" / "source" / "shop_station_layout_rev_A.pdf"
PX = 1.296                                    # drawing points per pixel of the 2000 px preview the positions below were read from
M = (-0.176687, -0.176687, 2592, 1728)        # the stroke paths of pdftocairo share this rotation matrix

# (x, y) of the top-left corner in preview pixels  ->  label, text turned 90 degrees
LABELS = {
    (540, 341): "PAINT BOOTH", (638, 341): "ROLLING MACHINE", (700, 341): "HAND SANDING MACHINE", (781, 341): "SANDING MACHINE",
    (835, 341): "WELDING / FITTING / ASSEMBLY STATION", (1126, 341): "DRILL", (1171, 350): "PAINT ENCLOSURE", (1348, 350): "ROLLING MACHINE",
    (540, 452): "ADDITIONAL STORAGE", (914, 476): "HORIZ. SAW MACHINE", (734, 508): ("CNC BRAKE PRESS", True), (833, 508): ("BRAKE PRESS", True),
    (931, 508): "LATHE MACHINE", (1056, 508): "CNC ROUTER MACHINE", (699, 540): "SAW", (780, 540): "SHEAR MACHINE",
    (878, 540): "MILLING MACHINE", (931, 540): "MILLING MACHINE", (1003, 540): "MILLING MACHINE", (1361, 535): "ROLLING MACHINE",
    (282, 615): "WATERJET MACHINE", (368, 615): "BEAMLINE MACHINE", (638, 615): "DRILL", (682, 615): "DRILL", (718, 615): "SAND BELT MACHINE",
    (815, 615): "WELDING / FITTING / ASSEMBLY STATIONS", (1224, 615): "WELDING / FITTING / ASSEMBLY STATIONS", (1373, 615): "SAW MACHINE",
    (638, 647): "IRON WORK", (282, 781): "STOCK RACKS", (342, 781): "SHEAR MACHINE", (411, 781): "STOCK RACKS", (471, 781): "LASER MACHINE",
    (638, 781): "STOCK RACKS", (698, 781): "BEAM STORAGE", (809, 781): "BENDING MACHINE", (870, 781): "WELDING / FITTING / ASSEMBLY STATION",
    (958, 781): "WELDING / FITTING / ASSEMBLY STATIONS", (1160, 809): "ELECTRODE STORAGE", (1398, 809): "WELDING CONSUM.",
    (1242, 508): "TEMPORARY STORAGE", (1250, 773): "TEMPORARY STORAGE", (368, 680): "SAW MACHINE", (463, 680): "SAW MACHINE",
}
# parts of the old drawing that are left out: (x1, y1, x2, y2) in preview pixels; what lies inside is removed
CUT = [(1580, 1080, 2000, 1330), (1690, 30, 2000, 90), (115, 135, 330, 222)]
# the building: only what lies inside these rectangles (preview pixels) is kept, so the parking lot, the offices, the paving, the road and all the
# writing outside the walls are left out. The two rectangles are the upper part and the main part of the shop, to the east wall at x = 1525.
BUILDING = [(514, 316, 1532, 572), (255, 572, 1532, 866)]


def to_page(x, y):
    return M[0] * y + M[2], M[1] * x + M[3]


def bbox(pts):
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def main():
    out = subprocess.run(["pdftocairo", "-svg", str(PDF), "-"], capture_output=True, text=True, check=True).stdout
    strokes, glyphs = [], []
    for tag in re.findall(r"<path [^>]*/>", out):
        d = re.search(r' d="([^"]+)"', tag).group(1)
        nums = [float(n) for n in re.findall(r"-?\d+\.?\d*", d)]
        pts = list(zip(nums[0::2], nums[1::2]))
        if "transform=" in tag:
            strokes.append({"cmds": "".join(re.findall(r"[MLCZ]", d)), "pts": [to_page(*p) for p in pts], "thick": "4.075" in tag,
                            "fill": 'fill="rgb' in tag, "raw": pts})
        else:
            glyphs.append({"pts": pts, "d": d, "bb": bbox(pts)})

    def in_cut(b, cut):
        return all(cut[0] * PX <= v <= cut[2] * PX for v in (b[0], b[2])) and all(cut[1] * PX <= v <= cut[3] * PX for v in (b[1], b[3]))

    def center_in(b, r):
        cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
        return r[0] <= cx <= r[2] and r[1] <= cy <= r[3]

    shapes, shape_boxes, used = [], [], set()

    def add_shape(b, label, rot, polygon=None):
        shapes.append({"x": round(b[0], 1), "y": round(b[1], 1), "w": round(b[2] - b[0], 1), "h": round(b[3] - b[1], 1), "label": label, "rot": rot})
        if polygon:
            shapes[-1]["box"] = [0, 0, 0.62, 1]            # the text goes in the main body, not under the notch of the L
            w, h = b[2] - b[0], b[3] - b[1]
            shapes[-1]["pts"] = [[round((x - b[0]) / w, 4), round((y - b[1]) / h, 4)] for x, y in polygon]
        shape_boxes.append(b)

    for i, s in enumerate(strokes):
        b = bbox(s["pts"])
        closed_rect = s["cmds"] == "MLLLL" and len(s["pts"]) == 5
        l_shape = s["cmds"] == "MLLLLLL" and len(s["pts"]) == 7 and 430 < b[1] < 1100
        if not (closed_rect or l_shape) or not (300 <= b[0] and b[2] <= 1900 and 430 <= b[1] and b[3] <= 1100):
            continue
        key = next((k for k in LABELS if abs(k[0] * PX - b[0]) < 5 and abs(k[1] * PX - b[1]) < 5), None)
        if key is None:
            print("shape without label:", [round(v / PX) for v in b], file=sys.stderr)
            continue
        lab = LABELS[key]
        add_shape(b, lab[0] if isinstance(lab, tuple) else lab, bool(isinstance(lab, tuple) and lab[1]), s["pts"][:-1] if l_shape else None)
        used.add(i)
    # the two saws under the beamline are drawn with four separate lines: replace them by rectangles
    for key in [(368, 680), (463, 680)]:
        r = [key[0] * PX - 3, key[1] * PX - 3, (key[0] + 87) * PX + 3, (key[1] + 17) * PX + 3]
        inside = [i for i, s in enumerate(strokes) if s["cmds"] == "ML" and all(r[0] <= p[0] <= r[2] and r[1] <= p[1] <= r[3] for p in s["pts"])]
        pts = [p for i in inside for p in strokes[i]["pts"]]
        used.update(inside)
        add_shape(bbox(pts), LABELS[key], False)
    missing = set(LABELS) - {k for k in LABELS if any(abs(k[0] * PX - s["x"]) < 5 and abs(k[1] * PX - s["y"]) < 5 for s in shapes)}
    assert not missing, missing
    for n, s in enumerate(sorted(shapes, key=lambda s: (round(s["y"] / 40), s["x"])), 1):
        s["id"] = f"m{n}"
    shapes.sort(key=lambda s: s["id"][1:].zfill(3))

    def in_building(b, mx=0, my=0):
        """Is the middle of this box inside the building? mx / my let it stick out a little (the swing of a door goes past the wall line,
        a letter of BAY DOOR can lie on it)."""
        cx, cy = (b[0] + b[2]) / 2 / PX, (b[1] + b[3]) / 2 / PX
        return any(r[0] - mx <= cx <= r[2] + mx and r[1] - my <= cy <= r[3] + my for r in BUILDING)

    keep_strokes = []
    for i, s in enumerate(strokes):
        b = bbox(s["pts"])
        if i in used or any(in_cut(b, c) for c in CUT) or not in_building(b, 0, 26):
            continue
        if b[2] < 44 * PX or b[3] < 44 * PX or b[0] > 1965 * PX or b[1] > 1298 * PX:       # the sheet frame with its ruler
            continue
        if b[2] - b[0] > 1800 * PX / 1.4 and b[3] - b[1] > 1100 * PX / 1.4:                # the inner frame of the sheet
            continue
        keep_strokes.append(s)
    keep_glyphs = []
    for g in glyphs:
        if any(center_in(g["bb"], sb) for sb in shape_boxes):                              # the old label of a shape
            continue
        if any(in_cut(g["bb"], c) for c in CUT):
            continue
        if g["bb"][2] < 44 * PX or g["bb"][3] < 44 * PX or not in_building(g["bb"], 14, 14) or (g["bb"][0] + g["bb"][2]) / 2 / PX > BUILDING[0][2]:
            continue
        keep_glyphs.append(g)

    def rnd(m):
        v = round(float(m.group()), 1)
        return str(int(v)) if v == int(v) else str(v)

    def comp(d):
        return re.sub(r"-?\d+\.\d+", rnd, d).replace(" L ", "L").replace("M ", "M").replace(" Z", "Z").strip()

    # the strokes keep their original path data (curves too): re-read it from the source in the same order
    body_s, body_g = [], []
    tags = [t for t in re.findall(r"<path [^>]*/>", out) if "transform=" in t]
    keep_ids = {id(s) for s in keep_strokes}
    for s, tag in zip(strokes, tags):
        if id(s) in keep_ids:
            cls = ("t" if s["thick"] else "n") + ("f" if s["fill"] else "")
            body_s.append(f'<path class="{cls}" d="{comp(re.search(" d=\"([^\"]+)\"", tag).group(1))}"/>')
    for g in keep_glyphs:
        body_g.append(f'<path d="{comp(g["d"])}"/>')
    # crop to what is left
    allb = [bbox(s["pts"]) for s in keep_strokes] + [g["bb"] for g in keep_glyphs]
    x0, y0 = min(b[0] for b in allb) - 20, min(b[1] for b in allb) - 20
    x1, y1 = max(b[2] for b in allb) + 20, max(b[3] for b in allb) + 20
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{x0:.0f} {y0:.0f} {x1 - x0:.0f} {y1 - y0:.0f}"><style>'
           '.s path{stroke:#000;stroke-linecap:square;stroke-linejoin:bevel;fill:none}.s .t,.s .tf{stroke-width:4.075}.s .n,.s .nf{stroke-width:.679}'
           '.s .tf,.s .nf{fill:#000}.g path{fill:#000;fill-rule:evenodd;stroke:none}</style>'
           '<g class="s" transform="matrix(0,-.176687,-.176687,0,2592,1728)">' + "".join(body_s) + '</g><g class="g">' + "".join(body_g) + "</g></svg>")
    (ROOT / "assets" / "shop_layout_bg.svg").write_text(svg)
    meta = {"view": [round(x0), round(y0), round(x1 - x0), round(y1 - y0)], "ft_per_pt": 16 / 72, "shapes": shapes}
    (ROOT / "assets" / "shop_layout_shapes.json").write_text(json.dumps(meta, indent=1))
    print(len(shapes), "shapes;", len(body_s), "strokes,", len(body_g), "letters;", len(svg) // 1000, "KB; view", meta["view"])


if __name__ == "__main__":
    main()
