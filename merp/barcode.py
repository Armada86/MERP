"""Code 128 barcodes as inline SVG (python-barcode makes the bars; this only draws them). Code 128 is read by every barcode scanner."""
import barcode


def code128_svg(text: str, height: str = "100%") -> str:
    """The barcode of `text` as an <svg> that is as wide as its box and `height` tall; with a quiet zone at both ends (scanners need it)."""
    bits = barcode.get("code128", text).build()[0]
    quiet = 10
    runs, i = [], 0
    while i < len(bits):
        j = i
        while j < len(bits) and bits[j] == bits[i]:
            j += 1
        if bits[i] == "1":
            runs.append(f'<rect x="{quiet + i}" width="{j - i}" height="1"/>')
        i = j
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {len(bits) + 2 * quiet} 1" preserveAspectRatio="none" '
            f'width="100%" height="{height}" shape-rendering="crispEdges"><rect width="100%" height="1" fill="#fff"/>'
            f'<g fill="#000">{"".join(runs)}</g></svg>')
