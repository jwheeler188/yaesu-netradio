"""A label strip for a weather fax chart: a few lines of text drawn above the chart, in a small built-in font (no
imaging library needed). label(rows, lines) -> the rows with the strip on top."""

# 5 x 7 capitals, digits and punctuation: one string per glyph, 7 rows of 5 one after another ("#" = ink)
_G = {
    'A': ' ### #   ##   #######   ##   ##   #',
    'B': '#### #   ##   ##### #   ##   ##### ',
    'C': ' ### #   ##    #    #    #   # ### ',
    'D': '#### #   ##   ##   ##   ##   ##### ',
    'E': '######    #    #### #    #    #####',
    'F': '######    #    #### #    #    #    ',
    'G': ' ### #   ##    # ####   ##   # ####',
    'H': '#   ##   ##   #######   ##   ##   #',
    'I': ' ###   #    #    #    #    #   ### ',
    'J': '  ###   #    #    #    # #  #  ##  ',
    'K': '#   ##  # # #  ##   # #  #  # #   #',
    'L': '#    #    #    #    #    #    #####',
    'M': '#   ### ### # ## # ##   ##   ##   #',
    'N': '#   ##   ###  ## # ##  ###   ##   #',
    'O': ' ### #   ##   ##   ##   ##   # ### ',
    'P': '#### #   ##   ##### #    #    #    ',
    'Q': ' ### #   ##   ##   ## # ##  #  ## #',
    'R': '#### #   ##   ##### # #  #  # #   #',
    'S': ' #####    #     ###     #    ##### ',
    'T': '#####  #    #    #    #    #    #  ',
    'U': '#   ##   ##   ##   ##   ##   # ### ',
    'V': '#   ##   ##   ##   ##   # # #   #  ',
    'W': '#   ##   ##   ## # ## # ## # # # # ',
    'X': '#   ##   # # #   #   # # #   ##   #',
    'Y': '#   ##   # # #   #    #    #    #  ',
    'Z': '#####    #   #   #   #   #    #####',
    '0': ' ### #   ##  ### # ###  ##   # ### ',
    '1': '  #   ##    #    #    #    #   ### ',
    '2': ' ### #   #    #   #   #   #   #####',
    '3': '#####   #   #     #     ##   # ### ',
    '4': '   #   ##  # # #  # #####   #    # ',
    '5': '######    ####     #    ##   # ### ',
    '6': '  ##  #   #    #### #   ##   # ### ',
    '7': '#####    #   #   #   #    #    #   ',
    '8': ' ### #   ##   # ### #   ##   # ### ',
    '9': ' ### #   ##   # ####    #   #  ##  ',
    ' ': '                                   ',
    '.': '                          ##   ##  ',
    ',': '                     ##   ##    #  ',
    ':': '      ##   ##        ##   ##       ',
    '-': '               #####               ',
    '/': '    #    #   #   #   #   #    #    ',
    '(': '   #   #   #    #    #     #     # ',
    ')': ' #     #     #    #    #   #   #   ',
    '+': '       #    #  #####  #    #       ',
    '%': '##   ##  #   #   #   #   #  ##   ##',
    "'": '  #    #   #                       ',
    '&': ' ##  #  # # #   #   # # ##  #  ## #',
    '=': '          #####     #####          ',
    '?': ' ### #   #    #   #   #         #  ',
    '_': '                              #####',
    '#': ' # #  # # ##### # # ##### # #  # # ',
    '*': '       #  # # # ### # # #  #       ',
    '°': ' ##  #  # #  #  ##                 ',
}
_G = {k: v.ljust(35)[:35] for k, v in _G.items()}

def text_w(s, k): return len(s) * 6 * k
def wrap(s, n):
    """s cut at spaces into lines of at most n characters."""
    out, cur = [], ""
    for w in s.split(" "):
        while len(w) > n: out.append(w[:n]); w = w[n:]
        if cur and len(cur) + 1 + len(w) > n: out.append(cur); cur = w
        else: cur = f"{cur} {w}" if cur else w
    if cur: out.append(cur)
    return out

def label(rows, lines, w, k=None):
    """rows (bytes, w long) with a black strip on top holding lines (white text, k x the 5 x 7 font, wrapped to fit)."""
    k = k or (3 if w >= 1300 else 2); n = max(10, (w - 16 * k) // (6 * k)); txt = []
    for i, s in enumerate(lines):
        txt += [(t, i == 0) for t in wrap(str(s).upper(), n)]
    lh = 10 * k; top = 4 * k; h = top * 2 + lh * len(txt)
    strip = [bytearray(w) for _ in range(h)]                      # black
    for li, (t, first) in enumerate(txt):
        y0 = top + li * lh; x0 = 8 * k
        for ci, ch in enumerate(t):
            g = _G.get(ch, _G["?"] if ch.strip() else _G[" "])
            for gy in range(7):
                for gx in range(5):
                    if g[gy * 5 + gx] == "#":
                        for yy in range(k):
                            r = strip[y0 + gy * k + yy]; x = x0 + (ci * 6 + gx) * k
                            r[x:x + k] = b"\xff" * k if x + k <= w else r[x:x + k]
    edge = [bytearray(b"\x80" * w)] * k                           # a grey rule under the strip
    return [bytes(r) for r in strip] + [bytes(r) for r in edge] + [bytes(r[:w]).ljust(w, b"\x80") for r in rows]
