#!/usr/bin/env python3
"""Check the chat page's palettes (brand/look.js) for typical and colour-blind eyes.

For each palette and each side (light, dark) it checks, as WCAG measures contrast:
  - the ink on the paper, at least 7:1;
  - the muted grey (the ink mixed into the paper, custom.css's --bstar-mute), at least 4.5:1;
  - the fault colour (--bstar-red) on the paper, at least 4.5:1, and at least 0.2 apart from the ink
    in OKLab, for typical vision and under simulated protanopia, deuteranopia and tritanopia (Machado,
    Oliveira and Fernandes 2009, severity 1); with no colour vision at all (achromatopsia) only the
    contrast is checked, and the colour-blind aids give the fault a shape as well.
It also checks that custom.css's own colours equal look.js's Print, which it leaves to custom.css.

Run it after changing a palette:  python3 gateway/open-webui/check_palettes.py
Exit status 1 when any check fails."""
import json
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
SIM = {
    'protanopia': [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
    'deuteranopia': [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.011820, 0.042940, 0.968881]],
    'tritanopia': [[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602], [0.004733, 0.691367, 0.303900]],
}
EYES = ['typical', *SIM, 'achromatopsia']


def lin(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def rgb(h):
    h = h.lstrip('#')
    return [lin(int(h[i:i + 2], 16) / 255) for i in (0, 2, 4)]


def see(c, eye):
    if eye == 'typical':
        return c
    if eye == 'achromatopsia':
        y = luminance(c)
        return [y, y, y]
    m = SIM[eye]
    return [min(1, max(0, sum(m[i][j] * c[j] for j in range(3)))) for i in range(3)]


def luminance(c):
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def contrast(a, b):
    a, b = luminance(a), luminance(b)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def oklab(c):
    r, g, b = c
    l = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    return [0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
            1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
            0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s]


def from_oklab(o):
    L, a, b = o
    l = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3
    return [4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
            -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
            -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s]


def mix(fg, bg, share):          # CSS color-mix(in oklab, fg share, bg)
    a, b = oklab(fg), oklab(bg)
    return [min(1, max(0, c)) for c in from_oklab([a[i] * share + b[i] * (1 - share) for i in range(3)])]


def apart(a, b):
    a, b = oklab(a), oklab(b)
    return sum((a[i] - b[i]) ** 2 for i in range(3)) ** .5


def palettes():
    src = (HERE / 'brand' / 'look.js').read_text()
    block = re.search(r'const PALETTES = \{(.*?)\n  \};', src, re.S).group(1)
    out = {}
    for m in re.finditer(r"(\w+): \{ label: '([^']*)', mute: ([\d.]+), light: (\[[^\]]*\]), dark: (\[[^\]]*\]) \}", block):
        out[m[1]] = {'label': m[2], 'mute': float(m[3]),
                     'light': json.loads(m[4].replace("'", '"')), 'dark': json.loads(m[5].replace("'", '"'))}
    return out


def main():
    pal = palettes()
    if not pal:
        sys.exit('check_palettes: no PALETTES found in brand/look.js')
    fails = []
    css = (HERE / 'brand' / 'custom.css').read_text()
    for side, sel in (('light', 'html:not(.dark)'), ('dark', 'html.dark')):
        m = re.search(re.escape(sel) + r'\{--app-bg:(#\w+);--app-fg:(#\w+);--bstar-red:(#\w+)\}', css)
        if not m or [c.upper() for c in m.groups()] != [c.upper() for c in pal['print'][side]]:
            fails.append(f'custom.css {side} colours differ from look.js print {pal["print"][side]}')
    print(f'{"palette":13} {"side":5} {"paper":8} {"ink":>5} {"muted":>5}   fault colour on paper / apart from ink')
    for name, p in pal.items():
        for side in ('light', 'dark'):
            bg, fg, fault = (rgb(c) for c in p[side])
            ink, muted = contrast(fg, bg), contrast(mix(fg, bg, p['mute']), bg)
            row, bad = [], []
            if ink < 7:
                bad.append(f'ink {ink:.1f}:1')
            if muted < 4.5:
                bad.append(f'muted {muted:.1f}:1')
            for eye in EYES:
                c = contrast(see(fault, eye), see(bg, eye))
                d = apart(see(fault, eye), see(fg, eye))
                row.append(f'{eye[:5]} {c:4.1f}' + ('' if eye == 'achromatopsia' else f'/{d:.2f}'))
                if c < 4.5:
                    bad.append(f'{eye} fault {c:.1f}:1')
                if eye != 'achromatopsia' and d < .2:
                    bad.append(f'{eye} fault close to ink ({d:.2f})')
            print(f'{p["label"]:13} {side:5} {p[side][0]:8} {ink:5.1f} {muted:5.1f}   {"  ".join(row)}  {"FAIL: " + ", ".join(bad) if bad else "ok"}')
            fails += [f'{name} {side}: {b}' for b in bad]
    if fails:
        print('\n' + '\n'.join(fails))
        sys.exit(1)
    print(f'\nall {len(pal)} palettes pass')


if __name__ == '__main__':
    main()
