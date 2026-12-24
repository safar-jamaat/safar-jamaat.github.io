"""How the streets and houses of the land are written down. Standard library only.

Two packs for each province:
  NAME-v.pmtiles  roads, fields and names as vector tiles (MVT), zoom 12 to 14
  NAME-h.pmtiles  houses and trees in a small form of our own, zoom 14, and at zoom 10 how closely built the land is

A piece of houses (zoom 14, about two kilometres) is cut into 5 by 5 fields. It is one byte 1, then for each field, line by line from
the top left: how many houses, the houses, how many trees, the trees. All numbers are varints, those that can be negative zigzag.
  a house: height in decimetres; its kind plus 16 times the number of its corners; its first corner; the way from corner to corner
  kind:    1 shops below, 2 masjid, 4 the outline was read from the satellite and not drawn by a person, 8 pitched roof
  a tree:  x, y, height in decimetres
Places are decimetres from the top left corner of the field, x to the east and y to the north; corners run against the clock.
How closely built (zoom 10) is 80 by 80 bytes, one for each field: the share of the ground under roofs, 255 for three quarters or more."""
import gzip, math, struct
N = 5; Z = 14; FAR = 10; SIDE = N << (Z - FAR); CIRC = 40075016.686; EXTENT = 4096
SHOP, MASJID, READ, PITCHED = 1, 2, 4, 8

def spot(lon, lat, z=Z):
    """Where a place lies in the grid of zoom z, with its fraction."""
    s = math.sin(math.radians(lat)); n = 1 << z; return (lon + 180) / 360 * n, (.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * n
def place(x, y, z=Z): n = 1 << z; return x / n * 360 - 180, math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))
def side(y, z=Z):
    """How many metres one piece in row y is wide."""
    return CIRC * math.cos(math.radians(place(0, y + .5, z)[1])) / (1 << z)

def var(o, v):
    while v > 127: o.append(v & 127 | 128); v >>= 7
    o.append(v)
def zig(o, v): var(o, v << 1 if v >= 0 else (-v << 1) - 1)
def pack(b): return gzip.compress(bytes(b), 9, mtime=0)

def ccw(r): return sum(r[i - 1][0] * r[i][1] - r[i][0] * r[i - 1][1] for i in range(len(r))) > 0
def area(r): return abs(sum(r[i - 1][0] * r[i][1] - r[i][0] * r[i - 1][1] for i in range(len(r)))) / 2

def houses(l, trees):
    """[l]: (x, y of its middle, corners, height, kind) and [trees]: (x, y, height), places in fractions of zoom 14, heights in metres.
    Gives the pieces of zoom 14 and those of zoom 10."""
    fields = {}; built = {}
    for x, y, r, h, k in l: fields.setdefault((int(x * N), int(y * N)), ([], []))[0].append((r, h, k))
    for x, y, h in trees: fields.setdefault((int(x * N), int(y * N)), ([], []))[1].append((x, y, h))
    out = {}
    for tx, ty in sorted({(a // N, b // N) for a, b in fields}):
        o = bytearray([1]); m = side(ty) * 10
        for j in range(N):
            for i in range(N):
                a, b = tx * N + i, ty * N + j; hs, ts = fields.get((a, b), ([], [])); ox, oy = a / N, b / N; q = bytearray(); n = 0; sq = 0.
                for r, h, k in hs:
                    c = [(round((x - ox) * m), round((oy - y) * m)) for x, y in r]; c = [p for i_, p in enumerate(c) if p != c[i_ - 1]]
                    if len(c) < 3 or area(c) < 400: continue
                    if not ccw(c): c.reverse()
                    n += 1; sq += area(c); var(q, max(10, round(h * 10))); var(q, k + 16 * len(c)); x0 = y0 = 0
                    for x, y in c: zig(q, x - x0); zig(q, y - y0); x0, y0 = x, y
                var(o, n); o += q; var(o, len(ts))
                for x, y, h in ts: zig(o, round((x - ox) * m)); zig(o, round((oy - y) * m)); var(o, round(h * 10))
                if n: built[a, b] = min(255, round(sq / (m / N) ** 2 / .75 * 255))
        out[Z, tx, ty] = pack(o)
    far = {}
    for (a, b), v in built.items(): far.setdefault((a // SIDE, b // SIDE), bytearray(SIDE * SIDE))[b % SIDE * SIDE + a % SIDE] = v
    for (x, y), b in far.items(): out[FAR, x, y] = pack(b)
    return out

def read_houses(b):
    """The other way round, for the tests: for each field its houses (height, kind, corners) and its trees."""
    r = gzip.decompress(b); p = 1; assert r[0] == 1
    def v():
        nonlocal p; s = x = 0
        while True:
            c = r[p]; p += 1; x |= (c & 127) << s; s += 7
            if c < 128: return x
    def z(): x = v(); return x >> 1 if not x & 1 else -(x + 1 >> 1)
    out = []
    for _ in range(N * N):
        hs = []
        for _ in range(v()):
            h = v(); k = v(); x = y = 0; c = []
            for _ in range(k >> 4): x += z(); y += z(); c.append((x, y))
            hs.append((h, k & 15, c))
        out.append((hs, [(z(), z(), v()) for _ in range(v())]))
    assert p == len(r); return out

# ---- vector tiles ----
def _field(o, n, b): var(o, n << 3 | 2); var(o, len(b)); o += b
def _value(v):
    o = bytearray()
    if isinstance(v, str): _field(o, 1, v.encode())
    elif isinstance(v, int): var(o, 5 << 3); var(o, v)
    else: var(o, 3 << 3 | 1); o += struct.pack('<d', v)
    return bytes(o)
def tile(layers):
    """[layers]: {name: [(kind, parts, {word: value})]}; kind 1 points, 2 lines, 3 areas (each part a ring, the outer ones with their
    holes behind them); places in whole points of EXTENT, y down. Nothing in it: None."""
    t = bytearray()
    for name, l in layers.items():
        keys = {}; vals = {}; f = bytearray()
        for kind, parts, props in l:
            g = bytearray(); x0 = y0 = 0; last = None; ps = []
            for i, p in enumerate(parts):
                hole = kind == 3 and isinstance(p, tuple) and p[0] == 'hole'; p = p[1] if hole else p
                p = [q for i_, q in enumerate(p) if not i_ or q != p[i_ - 1]]
                if kind == 3:
                    if p and p[0] == p[-1]: p = p[:-1]
                    if len(p) < 3 or area(p) < 1: continue
                    if ccw(p) == hole: p = p[::-1]
                elif kind == 2 and len(p) < 2: continue
                ps.append(p)
            if kind == 1:
                pts = [q for p in ps for q in p]; var(g, len(pts) << 3 | 1)
                for x, y in pts: zig(g, x - x0); zig(g, y - y0); x0, y0 = x, y
            else:
                for p in ps:
                    var(g, 1 << 3 | 1); zig(g, p[0][0] - x0); zig(g, p[0][1] - y0); x0, y0 = p[0]; var(g, len(p) - 1 << 3 | 2)
                    for x, y in p[1:]: zig(g, x - x0); zig(g, y - y0); x0, y0 = x, y
                    if kind == 3: var(g, 1 << 3 | 7)
            if not ps: continue
            tags = bytearray()
            for k, v in props.items(): var(tags, keys.setdefault(k, len(keys))); var(tags, vals.setdefault(_value(v), len(vals)))
            o = bytearray(); _field(o, 2, tags); var(o, 3 << 3); var(o, kind); _field(o, 4, g); _field(f, 2, o)
        if not f: continue
        o = bytearray(); _field(o, 1, name.encode()); o += f
        for k in keys: _field(o, 3, k.encode())
        for v in vals: _field(o, 4, v)
        var(o, 5 << 3); var(o, EXTENT); var(o, 15 << 3); var(o, 2); _field(t, 3, o)
    return pack(t) if t else None

# ---- cutting without any helper; the maker of whole provinces does it with shapely ----
def cut_line(l, a, b):
    """The parts of a line that lie in the square from a to b, both ways."""
    out = []; cur = []
    for (x0, y0), (x1, y1) in zip(l, l[1:]):
        t0, t1 = 0., 1.; dx, dy = x1 - x0, y1 - y0; ok = True
        for p, q in ((-dx, x0 - a[0]), (dx, b[0] - x0), (-dy, y0 - a[1]), (dy, b[1] - y0)):
            if p == 0:
                if q < 0: ok = False
            elif p < 0: t0 = max(t0, q / p)
            else: t1 = min(t1, q / p)
        if not ok or t0 > t1:
            if cur: out.append(cur); cur = []
            continue
        p, q = (x0 + t0 * dx, y0 + t0 * dy), (x0 + t1 * dx, y0 + t1 * dy)
        if not cur: cur = [p]
        elif t0 > 0: out.append(cur); cur = [p]
        cur.append(q)
        if t1 < 1: out.append(cur); cur = []
    if cur: out.append(cur)
    return out
def cut_ring(r, a, b):
    for ax, lim, keep in ((0, a[0], 1), (0, b[0], -1), (1, a[1], 1), (1, b[1], -1)):
        o = []
        for i in range(len(r)):
            p, q = r[i - 1], r[i]; ip, iq = (p[ax] - lim) * keep >= 0, (q[ax] - lim) * keep >= 0
            if ip != iq: t = (lim - p[ax]) / (q[ax] - p[ax]); c = [p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1])]; c[ax] = lim; o.append(tuple(c))
            if iq: o.append(q)
        r = o
        if not r: break
    return r
