"""The barcode label of a skid: one HTML page (the label at its real size, ready for the browser's print dialog and a label printer)."""
import re
from html import escape

from .barcode import code128_svg

# name -> (width in, height in, base font px, barcode height in)
SIZES = {
    "4 × 6 in (portrait)": (4, 6, 17, 0.9),
    "6 × 4 in (landscape)": (6, 4, 15, 0.68),
    "4 × 3 in": (4, 3, 12, 0.46),
    "3 × 2 in": (3, 2, 9, 0.32),
}
DEFAULT_SIZE = "4 × 6 in (portrait)"
PARTS_EM = 1.35            # the part numbers are the main content of a skid label: set larger than the other lines (a long list is shrunk to fit)
PREVIEW_ZOOM = 0.8          # the label is shown smaller on the screen than it is on paper


_QTY = re.compile(r"\s[x×X]\s*(\d+)\s*$")


def split_parts(text: str) -> list[str]:
    """The lines of a label's part numbers box: one per line, or separated by commas."""
    return [p.strip() for p in str(text or "").replace(",", "\n").splitlines() if p.strip()]


def parts_summary(text: str) -> dict:
    """What the part numbers of a skid add up to: {"count": how many part numbers, "pieces": the total of the quantities ('P001-01-24-003 x6' is 6),
    or None when a line has no quantity (a total of only some of them would mislead)}."""
    parts = split_parts(text)
    qtys = [_QTY.search(p) for p in parts]
    return {"count": len(parts), "pieces": sum(int(m.group(1)) for m in qtys) if parts and all(qtys) else None}


def parse_parts(text: str) -> list[tuple[str, int | None]]:
    """[(code, pieces)] of a label's part numbers: 'P001-01-24-003 x6' is ('P001-01-24-003', 6); a line without a quantity has None."""
    out = []
    for p in split_parts(text):
        m = _QTY.search(p)
        out.append((p[:m.start()].strip(), int(m.group(1))) if m else (p, None))
    return out


def total_text(text: str) -> str:
    """'142 pcs · 11 part numbers' (or only the part numbers when the lines have no quantities); empty when there are none."""
    t = parts_summary(text)
    if not t["count"]:
        return ""
    names = f'{t["count"]} part number{"" if t["count"] == 1 else "s"}'
    return f'{t["pieces"]} pcs · {names}' if t["pieces"] is not None else names


def _row(name: str, value: str, small: bool = False) -> str:
    return f'<div class="r{" s" if small else ""}"><span>{escape(name)}</span><b>{escape(value or "")}</b></div>'


def label_html(code: str, f: dict, size: str = DEFAULT_SIZE, copies: int = 1) -> tuple[str, int]:
    """(the HTML of the page, a good height for the frame in pixels). f: job_number, project, step / step_name (the manufacturing step: a big letter on the label), scope (optional), task_code (the task's serial number, TK000123), task (its name), department, finished_by, date, parts."""
    bh = SIZES.get(size, SIZES[DEFAULT_SIZE])[3]
    parts = split_parts(f.get("parts"))
    void = '<div class="void">VOIDED · DO NOT USE</div>' if f.get("void") else ""            # a label of a task that was reopened and whose labels were voided
    step = str(f.get("step") or "").strip()[:2].upper()
    job = f'<div class="job"{chr(32) + "style=" + chr(34) + "border:0;padding:0" + chr(34) if step else ""}><span>JOB</span><b>{escape(f.get("job_number") or "")}</b></div>'
    big = ' style="font-size:2.5em"' if len(step) > 1 else ""                           # two letters are set smaller so that both fit the box
    job_line = (f'<div class="jobline">{job}<div class="stage" title="{escape(f.get("step_name") or "")}"><b{big}>{escape(step)}</b>'
                f'<small>{escape((f.get("step_name") or "").split(" (")[0])}</small></div></div>') if step else job            # the step the pieces came out of, big
    t = parts_summary(f.get("parts"))
    size_em = 1 if len(parts) <= 14 else .88 if len(parts) <= 24 else .76              # a long list is set smaller so the whole list fits above the total
    total = (f'<div class="total"><span>TOTAL</span><b>{t["pieces"]} pcs</b><span>{t["count"]} part number{"" if t["count"] == 1 else "s"}</span></div>'
             if t["pieces"] is not None else f'<div class="total"><span>TOTAL</span><b>{t["count"]} part number{"" if t["count"] == 1 else "s"}</b></div>') if parts else ""
    label = f"""<div class="label"><div class="top"><span>MARIANI METAL FABRICATORS</span><span>{escape(f.get("date") or "")}</span></div>{void}
<div class="bc" style="height:{bh}in">{code128_svg(code)}</div><div class="code">{escape(code)}</div>
{job_line}
{_row("PROJECT", f.get("project"), True)}{_row("SCOPE", f.get("scope"), True) if f.get("scope") else ""}{(_row("TASK", f.get("task_code")) + _row("TASK NAME", f.get("task"))) if f.get("task_code") else _row("TASK", f.get("task"))}{_row("DEPARTMENT", f.get("department"))}{_row("FINISHED BY", f.get("finished_by"))}
<div class="parts"><span>PART NUMBERS</span><div style="font-size:{size_em * PARTS_EM:.3f}em">{" ".join(f'<span class="pn">{escape(p)}{"" if i == len(parts) - 1 else " ·"}</span>' for i, p in enumerate(parts))}</div></div>{total}</div>"""
    return _page(label, size, copies)


def lot_label_html(code: str, f: dict, size: str = DEFAULT_SIZE, copies: int = 1) -> tuple[str, int]:
    """The label of a received lot (a delivery of raw material): barcode, material, size, quantity, supplier, reference, date.
    f: material, dims, qty (text with its unit), supplier, reference, note, date."""
    note = str(f.get("note") or "").strip()
    label = f"""<div class="label"><div class="top"><span>MARIANI METAL FABRICATORS</span><span>{escape(f.get("date") or "")}</span></div>
<div class="bc" style="height:{SIZES.get(size, SIZES[DEFAULT_SIZE])[3]}in">{code128_svg(code)}</div><div class="code">{escape(code)}</div>
<div class="job"><span>MATERIAL</span><b style="font-size:1.5em">{escape(f.get("material") or "")}</b></div>
{_row("SIZE", f.get("dims"))}<div class="job" style="border-top:0;padding-top:0"><span>QUANTITY</span><b>{escape(f.get("qty") or "")}</b></div>
{_row("SUPPLIER", f.get("supplier"))}{_row("REFERENCE", f.get("reference"))}{_row("RECEIVED BY", f.get("received_by"))}
<div class="parts"><span>NOTES</span><div>{escape(note)}</div></div></div>"""
    return _page(label, size, copies)


def _page(label: str, size: str, copies: int) -> tuple[str, int]:
    """Wrap one label into the printable page (the label at its real size, `copies` times, with the Print button)."""
    w, h, px, bh = SIZES.get(size, SIZES[DEFAULT_SIZE])
    page = f"""<!doctype html><html><head><meta charset="utf-8"><style>
@page{{size:{w}in {h}in;margin:0}}
*{{box-sizing:border-box}}
body{{margin:0;font-family:Arial,Helvetica,sans-serif;color:#000;background:#eceff3}}
.bar{{display:flex;gap:10px;align-items:center;padding:8px 4px}}
.bar button{{min-height:38px;padding:0 18px;border:0;border-radius:8px;background:#27567f;color:#fff;font:600 15px Arial;cursor:pointer}}
.bar small{{color:#5b6675;font:13px Arial}}
.sheet{{padding:4px}}
.copy{{width:{w}in;height:{h}in;background:#fff;box-shadow:0 1px 6px #0003;zoom:{PREVIEW_ZOOM};page-break-after:always;break-after:page;overflow:hidden}}
.copy:not(:first-child){{display:none}}
.label{{width:100%;height:100%;padding:.18in;font-size:{px}px;display:flex;flex-direction:column;gap:.35em}}
.top{{display:flex;justify-content:space-between;font-size:.62em;font-weight:700;letter-spacing:.05em}}
.bc svg{{display:block;width:100%;height:100%}}
.code{{text-align:center;font:700 1.3em "Courier New",monospace;letter-spacing:.18em;margin-top:-.15em}}
.job{{display:flex;align-items:baseline;gap:.5em;border-top:2px solid #000;padding-top:.25em}}
.job span{{font-size:.7em;font-weight:700}}.job b{{font-size:2.3em;line-height:1}}
.jobline{{display:flex;align-items:center;justify-content:space-between;gap:.6em;border-top:2px solid #000;padding-top:.3em}}
.stage{{flex:none;min-width:4.6em;height:4.6em;padding:0 .3em;background:#fff;color:#000;border:.14em solid #000;border-radius:.3em;display:flex;flex-direction:column;align-items:center;justify-content:center}}
.stage b{{font-size:3.4em;line-height:.95}}.stage small{{font-size:.5em;font-weight:700;letter-spacing:.08em;text-transform:uppercase;white-space:nowrap}}
.r{{display:grid;grid-template-columns:23% 1fr;gap:.4em;align-items:baseline}}
.r span,.parts>span{{font-size:.62em;font-weight:700;color:#444;letter-spacing:.04em}}.pn{{white-space:nowrap}}
.r.s b{{font-size:.85em}}
.r b{{font-size:1.05em;overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}}
.parts{{flex:1;min-height:0;border-top:1px solid #000;padding-top:.25em;overflow:hidden}}
.parts div{{font-size:1em;font-weight:700;margin-top:.15em;line-height:1.25}}
.void{{flex:none;background:#000;color:#fff;text-align:center;font-weight:800;letter-spacing:.14em;padding:.25em;font-size:1.05em}}
.total{{flex:none;display:flex;align-items:baseline;gap:.6em;border-top:2px solid #000;padding-top:.25em}}
.total span{{font-size:.62em;font-weight:700;color:#444;letter-spacing:.04em}}.total b{{font-size:1.5em;line-height:1}}
@media print{{body{{background:#fff}}.bar{{display:none}}.sheet{{padding:0}}.copy{{zoom:1;box-shadow:none;display:block!important}}}}
</style></head><body><div class="bar"><button onclick="window.print()">Print</button>
<small>Choose your label printer and the paper size {w} × {h} in in the print window.{f" {copies} copies." if copies > 1 else ""}</small></div>
<div class="sheet">{"".join(f'<div class="copy">{label}</div>' for _ in range(max(1, copies)))}</div>
<script>
/* a long list of part numbers: make its text smaller until all of it fits above the total (the same size on every copy) */
(function(){{var all=[].slice.call(document.querySelectorAll('.parts'));var first=all[0];if(!first)return;var d=first.querySelector('div');if(!d)return;
var fs=parseFloat(getComputedStyle(d).fontSize),n=0;
while(first.scrollHeight>first.clientHeight+1&&fs>6&&n<80){{fs-=.5;d.style.fontSize=fs+'px';n++;}}
all.forEach(function(b){{var x=b.querySelector('div');if(x)x.style.fontSize=fs+'px';}});}})();
</script></body></html>"""
    return page, int(h * 96 * PREVIEW_ZOOM + 90)
