#!/usr/bin/env python3
"""Write the logo's variants: the eclipse (Binary Star), castor and pollux, each with no background
in colour (for light and for dark backgrounds), black and white, and on a rounded tile in the six
colourings of the chat page's home-screen icons (gateway/open-webui/brand/home-icons). The shapes
are the ones in this folder: castor-on-*.svg, pollux-on-*.svg and mark-on-*.svg.

    python3 assets/logo/make_variants.py            # SVGs into assets/logo/variants/

Each SVG gets a PNG beside it (512 px; the eclipse with no background 600 px wide), rendered with
headless Chromium, which keeps the background clear. With the playwright image on pollux:

    docker run --rm -v "$PWD/assets/logo/variants:/w" --entrypoint sh binarystar/playwright -c \\
      'for f in /w/*.svg; do s=$(sed -n "s/^<svg[^>]* width=\\"\\([0-9]*\\)\\" height=\\"\\([0-9]*\\)\\".*/\\1,\\2/p" "$f");
       /ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell --no-sandbox --hide-scrollbars \\
       --default-background-color=00000000 --window-size=$s --screenshot="${f%.svg}.png" "file://$f"; done'
"""
import pathlib

OUT = pathlib.Path(__file__).resolve().parent / "variants"

CASTOR = ("72 11 100", "M73 60a49 49 0 1 0 98 0a49 49 0 1 0 -98 0ZM83 60a39 39 0 1 0 78 0a39 39 0 1 0 -78 0Z"
          "M110.91 27.86A46 46 0 0 1 110.91 92.14A34 34 0 0 1 110.91 27.86Z")
POLLUX = ("30 12 96", "M94.49 17.06A46 46 0 1 0 94.49 102.94A51 51 0 0 1 94.49 17.06Z"
          "M108.49 25.56A46 46 0 0 1 108.49 94.44A37 37 0 0 1 108.49 25.56Z")

# name: (background or None, pollux's colour, castor's colour)
COLOURS = {
    "colour-light": (None, "#E08A1E", "#2B7BD0"),   # as *-on-light.svg
    "colour-dark": (None, "#F5A742", "#8CCBFF"),    # as *-on-dark.svg
    "black": (None, "#000000", "#000000"),
    "white": (None, "#FFFFFF", "#FFFFFF"),
    "tile-night": ("#0B0D12", "#F5A742", "#8CCBFF"),
    "tile-paper": ("#F2F1EC", "#D9821A", "#2E74C2"),
    "tile-carbon": ("#111110", "#F2F1EC", "#F2F1EC"),
    "tile-print": ("#F2F1EC", "#111110", "#111110"),
    "tile-amber": ("#F5A742", "#111110", "#111110"),
    "tile-blueprint": ("#0B2340", "#D4E3F1", "#8CCBFF"),
}


def eclipse(pollux, castor):
    return ('<mask id="m" maskUnits="userSpaceOnUse" x="26" y="4" width="150" height="112">'
            '<rect x="26" y="4" width="150" height="112" fill="#fff"/>'
            '<circle cx="122" cy="60" r="44" fill="none" stroke="#000" stroke-width="14"/></mask>'
            f'<circle cx="78" cy="60" r="46" fill="{pollux}" mask="url(#m)"/>'
            f'<circle cx="122" cy="60" r="44" fill="none" stroke="{castor}" stroke-width="6"/>')


def svg(mark, name):
    bg, pollux, castor = COLOURS[name]
    if mark == "eclipse":
        x, y, w, h, body = 26, 4, 150, 112, eclipse(pollux, castor)
    else:
        vb, d = CASTOR if mark == "castor" else POLLUX
        x, y, w = map(float, vb.split())
        h = w
        body = f'<path fill="{castor if mark == "castor" else pollux}" fill-rule="evenodd" d="{d}"/>'
    label = "Binary Star" if mark == "eclipse" else mark
    if bg:
        # a square tile, rounded as an app icon, the mark centred: 58 % of its width, the wider
        # eclipse 72 %, so the two look the same size
        side = w / (0.72 if mark == "eclipse" else 0.58)
        vx, vy = x - (side - w) / 2, y - (side - h) / 2
        view, size = f"{vx:g} {vy:g} {side:g} {side:g}", (512, 512)
        body = f'<rect x="{vx:g}" y="{vy:g}" width="{side:g}" height="{side:g}" rx="{side * 0.22:g}" fill="{bg}"/>' + body
    else:
        pad = w * 0.04
        view = f"{x - pad:g} {y - pad:g} {w + 2 * pad:g} {h + 2 * pad:g}"
        size = (512, 512) if mark != "eclipse" else (600, round(600 * (h + 2 * pad) / (w + 2 * pad)))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{size[0]}" height="{size[1]}" viewBox="{view}" '
            f'role="img" aria-label="{label}"><title>{label}</title>{body}</svg>\n')


def main():
    OUT.mkdir(exist_ok=True)
    for mark in ("eclipse", "castor", "pollux"):
        for name in COLOURS:
            (OUT / f"{mark}-{name}.svg").write_text(svg(mark, name))
    print(f"{len(list(OUT.glob('*.svg')))} SVGs in {OUT}")


if __name__ == "__main__":
    main()
