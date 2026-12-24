"""Writes and reads one PMTiles file (version 3). Standard library only, so that it runs everywhere the packs are made."""
import bisect, gzip, json, struct
TYPES = {'own': 0, 'mvt': 1, 'png': 2, 'jpg': 3, 'webp': 4}
def tid(z, x, y):
    """The number of a piece: all the pieces of the zooms before it, then its place on the Hilbert line."""
    n = 1 << z; d = 0; s = n >> 1
    while s:
        rx = 1 if x & s else 0; ry = 1 if y & s else 0; d += s * s * ((3 * rx) ^ ry)
        if not ry:
            if rx: x = n - 1 - x; y = n - 1 - y
            x, y = y, x
        s >>= 1
    return (4 ** z - 1) // 3 + d
def zxy(i):
    z = 0
    while i >= 4 ** z: i -= 4 ** z; z += 1
    x = y = 0; s = 1
    while s < 1 << z:
        rx = 1 & (i // 2); ry = 1 & (i ^ rx)
        if not ry:
            if rx: x = s - 1 - x; y = s - 1 - y
            x, y = y, x
        x += s * rx; y += s * ry; i //= 4; s *= 2
    return z, x, y
def _var(o, v):
    while v > 127: o.append(v & 127 | 128); v >>= 7
    o.append(v)
def _dir(e):
    o = bytearray(); _var(o, len(e)); last = 0
    for t in e: _var(o, t[0] - last); last = t[0]
    for t in e: _var(o, t[3])
    for t in e: _var(o, t[2])
    for i, t in enumerate(e): _var(o, 0 if i and t[1] == e[i - 1][1] + e[i - 1][2] else t[1] + 1)
    return gzip.compress(bytes(o), 9, mtime=0)
def write(path, tiles, kind='webp', meta={}, box=(-180, -85, 180, 85), packed=False):
    """tiles: {(z, x, y): bytes}. Equal pieces are kept once. [packed]: the pieces themselves are gzip."""
    ids = sorted((tid(*k), k) for k in tiles); e = []; data = bytearray(); seen = {}
    for i, k in ids:
        b = tiles[k]; at = seen.get(b)
        if at is None: at = seen[b] = len(data); data += b
        if e and e[-1][0] + e[-1][3] == i and e[-1][1] == at: e[-1][3] += 1
        else: e.append([i, at, len(b), 1])
    root = _dir(e); leaves = b''; step = 4096
    while len(root) > 16384 - 127:
        parts = [e[a:a + step] for a in range(0, len(e), step)]; leaves = bytearray(); r = []
        for p in parts: q = _dir(p); r.append([p[0][0], len(leaves), len(q), 0]); leaves += q
        root = _dir(r); step *= 2
    m = gzip.compress(json.dumps(meta, sort_keys=True).encode(), 9, mtime=0); a = 127; b = a + len(root); c = b + len(m); d = c + len(leaves); zs = [k[0] for k in tiles]; f = lambda v: int(round(v * 1e7))
    h = b'PMTiles\x03' + struct.pack('<11Q', a, len(root), b, len(m), c, len(leaves), d, len(data), len(ids), len(e), len(seen)) + bytes([1, 2, 2 if packed else 1, TYPES[kind], min(zs), max(zs)]) + struct.pack('<4i', *map(f, box)) + bytes([min(zs)]) + struct.pack('<2i', f((box[0] + box[2]) / 2), f((box[1] + box[3]) / 2))
    assert len(h) == 127
    with open(path, 'wb') as o: o.write(h); o.write(root); o.write(m); o.write(leaves); o.write(data)
    return len(ids), d + len(data)
def _list(raw, packed=2):
    r = gzip.decompress(raw) if packed == 2 else raw; p = 0
    def v():
        nonlocal p; s = x = 0
        while True:
            c = r[p]; p += 1; x |= (c & 127) << s; s += 7
            if c < 128: return x
    n = v(); i = 0; ids = [(i := i + v()) for _ in range(n)]; run = [v() for _ in range(n)]; ln = [v() for _ in range(n)]; at = []
    for k in range(n): o = v(); at.append(at[-1] + ln[k - 1] if not o else o - 1)
    return list(zip(ids, run, ln, at))
def far(get):
    """A pack that lies somewhere else and is read in parts: get(at, size) -> bytes. Gives its words and a function (z, x, y) -> bytes or None."""
    h = get(0, 127); assert h[:8] == b'PMTiles\x03', h[:16]; a, al, m, ml, l, _, d, *_ = struct.unpack('<11Q', h[8:96]); lists = {}
    def under(at, n):
        if at not in lists: e = _list(get(at, n), h[97]); lists[at] = ([q[0] for q in e], e)
        return lists[at]
    def piece(z, x, y):
        i = tid(z, x, y); at, n = a, al
        for _ in range(4):
            ids, e = under(at, n); k = bisect.bisect_right(ids, i) - 1
            if k < 0: return None
            t, run, n, o = e[k]
            if run: return get(d + o, n) if i < t + run else None
            at = l + o
        return None
    return {'min': h[100], 'max': h[101], **json.loads(gzip.decompress(get(m, ml)) if h[97] == 2 else get(m, ml))}, piece
def read(path):
    """Everything in it, for checks: {(z, x, y): bytes} and the words that go with it."""
    b = open(path, 'rb').read(); a, al, m, ml, l, _, d, *_ = struct.unpack('<11Q', b[8:96]); out = {}
    def walk(raw):
        for t, run, n, o in _list(raw):
            if not run: walk(b[l + o:l + o + n])
            for q in range(run): out[zxy(t + q)] = b[d + o:d + o + n]
    walk(b[a:a + al]); return out, json.loads(gzip.decompress(b[m:m + ml]))
