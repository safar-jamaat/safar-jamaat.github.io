"""The land seen from above and its heights, for whole countries, from the free stores to the packs of the app.

  python3 land.py small <pk|bd|za> <work>         pass 1: every season of the country small (zoom 8), each square with soft edges
  python3 land.py join <pk|bd|za> <work>          pass 2: the country as one: clouds filled, the haze and the shade of every place measured, painted small
  python3 land.py near <pk|bd|za> <work>         and base <earth> <work> <out>: the map inside the app, all three countries to zoom 9 over the whole earth
  python3 land.py full <province> <work> <out>  pass 3: every piece of a province in full, with what pass 2 measured  (or: full <name> <work> <out> west,south,east,north)

Needs numpy, opencv, rasterio, pyarrow, shapely.
Pictures: quarterly cloudless mosaics of Sentinel-2 (Copernicus), as copied by Taylor Geospatial Engine. Heights and shores: Copernicus DEM GLO-30. Their terms: ../licence.py."""
import json, math, multiprocessing, os, pickle, resource, sys, threading, time, urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
import numpy as np, cv2, rasterio
from rasterio.vrt import WarpedVRT
from rasterio.enums import Resampling
from rasterio.transform import from_origin
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path[:0] = [os.path.join(HERE, '..'), os.path.join(HERE, '..', 'streets')]
import pmtiles
os.environ.update(GDAL_DISABLE_READDIR_ON_OPEN='EMPTY_DIR', CPL_VSIL_CURL_ALLOWED_EXTENSIONS='.tif', GDAL_HTTP_MULTIRANGE='YES', GDAL_HTTP_MERGE_CONSECUTIVE_RANGES='YES', GDAL_HTTP_MAX_RETRY='6', GDAL_HTTP_RETRY_DELAY='1', GDAL_CACHEMAX='300')
STORE = 'https://s3.us-west-2.amazonaws.com/us-west-2.opendata.source.coop/tge-labs/sentinel-2-quarterly-cloudless-mosaics'
DEM = 'https://copernicus-dem-30m.s3.amazonaws.com'
# view: what is seen of a country, with its neighbours as sharp as itself: west, south, east, north. The season it is shown in, its middle day, and the seasons that fill its clouds.
# In South Africa the west has its green months at another time: [other] is the season there, and where.
LAND = {'pk': dict(view=(59.0, 21.5, 80.0, 38.5), season='2025.Q3', day=227, fill=('2024.Q3', '2025.Q4'), focus=(69.4, 30.4, 12.5, 9.8), other=dict(season='2025.Q4', day=319, fill=('2025.Q3', '2024.Q3'), where=[(71.5, 21.), (72.6, 24.2), (76., 26.), (80., 28.2), (82., 28.2), (82., 21.)])),
        'za': dict(view=(14.0, -36.2, 35.5, -20.5), season='2025.Q1', day=46, fill=('2024.Q1', '2025.Q4'), focus=(24.8, -28.6, 12.2, 9.4), other=dict(season='2025.Q4', day=319, fill=('2024.Q4', '2025.Q1'), where=[(17.0, -31.2), (18.4, -31.2), (20.2, -32.6), (22.6, -33.2), (24.0, -33.3), (24.0, -35.5), (17.0, -35.5)])),
        # Bangladesh after the rains, when it is green and the sky is clear. As far north as the snow that is seen from Rangpur.
        'bd': dict(view=(85.6, 18.6, 95.4, 28.8), season='2025.Q4', day=319, fill=('2024.Q4', '2025.Q1'), focus=(90.3, 24.0, 5.0, 5.4))}
CUT = {'pk': (60, 23, 78, 38), 'za': (16, -35.2, 33.4, -21), 'bd': (87.8, 20.3, 92.9, 26.9)}      # nothing of a country beyond this: islands far out in the sea
MIDDLE = 59.                                          # the middle brightness of the land of a country
HALF = 20037508.342789244; BANDS = ('B04', 'B03', 'B02', 'B08'); T = 512; CREDIT = 'Contains modified Copernicus Sentinel data 2024-2025'
DEMCREDIT = 'produced using Copernicus WorldDEM-30 © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved'
t0 = time.time(); say = lambda *a: print(f'{time.time() - t0:6.1f}s', *a, flush=True)
ss = lambda a, b, x: (lambda t: t * t * (3 - 2 * t))(np.clip((x - a) / (b - a), 0, 1))
def merc(lon, lat, z): w = T << z; return (lon + 180) / 360 * w, (.5 - np.log(np.tan(np.pi / 4 + np.radians(lat) / 2)) / (2 * np.pi)) * w
def deg(x, y, z): w = T << z; return x / w * 360 - 180, float(np.degrees(2 * np.arctan(np.exp(np.pi * (1 - 2 * y / w))) - np.pi / 2))
def frame(who, z=8):
    """The picture of a country: its corner and its size in points of zoom z, whole pieces."""
    w, s, e, n = LAND[who]['view']; xa, ya = merc(w, n, 8); xb, yb = merc(e, s, 8); x0, y0 = int(xa) // T * T, int(ya) // T * T; k = 1 << z - 8; return x0 * k, y0 * k, (-(-int(xb) // T) * T - x0) * k, (-(-int(yb) // T) * T - y0) * k

# ---- reading: any window of any zoom, as if the store were one picture ----
_items = {}
def squares(season, box, work):
    import pyarrow.parquet as pq
    if season not in _items:
        f = f'{work}/items-{season}.parquet'
        if not os.path.exists(f): urllib.request.urlretrieve(f'{STORE}/mosaics/quarter={season}/items.parquet', f'{f}.{os.getpid()}'); os.replace(f'{f}.{os.getpid()}', f)
        _items[season] = [(r['_subtile'], r['bbox'], (int(r['proj:code'].split(':')[-1]), r['proj:bbox'])) for r in pq.read_table(f, columns=['_subtile', 'bbox', 'proj:code', 'proj:bbox']).to_pylist() if r['bbox'][2] - r['bbox'][0] < 10]
    w, s, e, n = box; return [(i, b, g) for i, b, g in _items[season] if b[0] < e and b[2] > w and b[1] < n and b[3] > s]
def window(url, z, x, y, W, H, how, none=None, **o):
    px = 2 * HALF / (T << z)
    for turn in range(8):
        try: # a piece that came broken is remembered under its address, so every new try asks by another one
            with rasterio.open('/vsicurl/' + url + (f'?x-try={turn}.tif' if turn else ''), **o) as f, WarpedVRT(f, crs='EPSG:3857', transform=from_origin(x * px - HALF, HALF - y * px, px, px), width=W, height=H, resampling=how, **({} if none is None else dict(src_nodata=none, nodata=none))) as v: return v.read(1)
        except Exception as e:
            if '404' in repr(e) or 'does not exist' in repr(e) or 'not recognized' in repr(e): return None
            err = e; time.sleep(min(30, 1 + turn * turn * 2))
    raise IOError(f'{url}: {err!r}')
STRIP = 9650                                          # metres. Measured in 80 squares: it ends at 9620 in most and at 9680 in the others
def parts(g, z, x, y, w, h):
    """Along its west and its north side a square carries a strip of ten kilometres that was made from other days than the rest, and the step between them is plain to see. So a square is four pieces: 0 the most of it,
    1 the strip in the west, 2 in the north, 3 the corner. The lines are straight on the square's own map (UTM), not on ours."""
    from rasterio.warp import transform
    (code, (l, b, r, t)), o = g, np.zeros((h, w), np.uint8); k = np.linspace(0, 1, 33)
    def fill(x0, y0, x1, y1, v):
        X = np.concatenate([x0 + (x1 - x0) * k, np.full(33, x1), x1 + (x0 - x1) * k, np.full(33, x0)]); Y = np.concatenate([np.full(33, y0), y0 + (y1 - y0) * k, np.full(33, y1), y1 + (y0 - y1) * k]); lon, lat = transform(f'EPSG:{code}', 'EPSG:4326', X, Y); mx, my = merc(np.array(lon), np.array(lat), z); cv2.fillPoly(o, [np.round((np.column_stack([mx - x, my - y]) - .5) * 256).astype(np.int32)], v, shift=8)
    fill(l - 3e3, t - STRIP, l + STRIP, b - 3e3, 1); fill(l + STRIP, t + 3e3, r + 3e3, t - STRIP, 2); fill(l - 3e3, t + 3e3, l + STRIP, t - STRIP, 3); return o
def soft(t, ok, part, z):
    """Over the line between the pieces of a square, where a point may have taken the wrong side's change, lies what is beside it."""
    e = np.zeros(part.shape, np.uint8); e[:, 1:] |= part[:, 1:] != part[:, :-1]; e[1:] |= part[1:] != part[:-1]
    if not e.any(): return t
    r = 1 if z < 11 else z - 9; m = (cv2.dilate(e, np.ones((2 * r + 1, 2 * r + 1), np.uint8)) > 0) & ok
    if not m.any(): return t
    ys, xs = np.flatnonzero(m.any(1)), np.flatnonzero(m.any(0)); p = 6 * r; q = (slice(max(0, ys[0] - p), ys[-1] + p + 1), slice(max(0, xs[0] - p), xs[-1] + p + 1)); w = (ok & ~m)[q].astype(np.float32); f = lambda a: cv2.GaussianBlur(a, (0, 0), r + .6)
    k = f(w); t[q] = np.where((m[q] & (k > 1e-3))[..., None], f(np.where(w[..., None] > 0, t[q], 0)) / np.maximum(k, 1e-3)[..., None], t[q]); return t
def read(q, z, x, y, W, H, work, workers):
    """Every square of a season that reaches into this window: where it lies in it, its name, its four bands, and which of its four pieces each point belongs to."""
    w, n = deg(x, y, z); e, s = deg(x + W, y + H, z); yr, qn = q.split('.'); o = {'OVERVIEW_LEVEL': 11 - max(z, 8)} if z < 12 else {}      # the files carry themselves at 20, 40, 80 and 160 metres; nobody chooses for us
    def one(r):
        i, b, g = r; xa, ya = merc(b[0], b[3], z); xb, yb = merc(b[2], b[1], z); xa, ya, xb, yb = max(x, int(xa) - 2), max(y, int(ya) - 2), min(x + W, int(xb) + 3), min(y + H, int(yb) + 3)
        if xb - xa < 2 or yb - ya < 2: return None
        with ThreadPoolExecutor(4) as ex: l = list(ex.map(lambda k: window(f'{STORE}/{yr}/{qn}/{i}/{k}.tif', z, xa, ya, xb - xa, yb - ya, Resampling.average if z <= 8 else Resampling.bilinear, -32768, **o), BANDS))
        return None if any(v is None for v in l) or all((v == -32768).all() for v in l) else (xa - x, ya - y, i, np.stack(l, -1), parts(g, z, xa, ya, xb - xa, yb - ya))
    with ThreadPoolExecutor(workers) as ex: yield from (g for g in ex.map(one, squares(q, (w, s, e, n), work)) if g)
def ramp(v, a, b, W, H, ram):
    """How much a square counts at each of its points: nothing at its own edge, all from [ram] points inwards. A side that is only the end of this window is no edge."""
    ok = (v != -32768).all(-1); h, w = ok.shape; m = np.zeros((h + 2, w + 2), np.uint8); m[1:-1, 1:-1] = ok
    if a == 0: m[1:-1, 0] = ok[:, 0]
    if b == 0: m[0, 1:-1] = ok[0]
    if a + w == W: m[1:-1, -1] = ok[:, -1]
    if b + h == H: m[-1, 1:-1] = ok[-1]
    d = cv2.distanceTransform(m, cv2.DIST_L2, 5)[1:-1, 1:-1] if (m == 0).any() else np.full(ok.shape, ram, np.float32); return ok, d
EPS = .02                                             # light is compared as the logarithm of value + this, so that a dark forest does not shout
def season(q, z, x, y, W, H, work, workers=8, fix=None):
    """The four bands of one season, reflectance 0 to 1, NaN where no satellite saw the ground. [fix]: what every square has to change to agree with its neighbours, from agree()."""
    A = np.zeros((H, W, 4), np.float32); S = np.zeros((H, W), np.float32); ram = 24 if z <= 8 else 400 >> 12 - z
    for a, b, i, v, part in read(q, z, x, y, W, H, work, workers) if fix is None or 'squares' not in fix else fix['squares']:
        ok, d = ramp(v, a, b, W, H, ram); d = np.minimum(d, ram) / ram; d = (d * d * (3 - 2 * d) + 1e-4) * ok; h, w = ok.shape; c = (slice(b, b + h), slice(a, a + w)); S[c] += d; t = v.astype(np.float32) * 1e-4
        for n in range(4) if fix else ():
            f = fix.get(f'{i}-{n}'); m = part == n
            if f is None or not m.any(): continue
            ys, xs = np.flatnonzero(m.any(1)), np.flatnonzero(m.any(0)); q = (slice(ys[0], ys[-1] + 1), slice(xs[0], xs[-1] + 1)); (cx, cy), f = f; k = 8 << z - 8; X8, Y8 = fix['corner'][0] << z - 8, fix['corner'][1] << z - 8
            mx, my = np.meshgrid(((np.arange(xs[0], xs[-1] + 1, dtype=np.float32) + .5 + (x + a - X8)) / k - .5 - cx).astype(np.float32), ((np.arange(ys[0], ys[-1] + 1, dtype=np.float32) + .5 + (y + b - Y8)) / k - .5 - cy).astype(np.float32))
            t[q] = np.where(m[q][..., None], (t[q] + EPS) * np.exp(cv2.remap(f.astype(np.float32), mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)) - EPS, t[q])
        if fix: t = soft(t, ok, part, z)
        A[c] += np.where(ok[..., None], t, 0) * d[..., None]
    A /= np.maximum(S, 1e-9)[..., None]; A[S == 0] = np.nan; return A
def agree(L, W, H, long=60):
    """Hides the joins. Every square, in fields of some 2.4 km, is changed softly until it meets its neighbours: a screened Poisson solve over the whole country, which takes each step of brightness from
    inside one square and none from the jump between two, and is held to the picture as it was. The jump is spread over some 150 km. Gives for every square a small field of what to multiply."""
    K = 8; hh, ww = H // K, W // K; best = np.zeros((hh, ww), np.float32); V = np.zeros((hh, ww, 4), np.float32); own = np.full((hh, ww), -1, np.int32); P = []
    for a, b, i, v, part in L:
        ok, d = ramp(v, a, b, W, H, 24); ca, cb = a // K, b // K; ea, eb = -(-(a + v.shape[1]) // K), -(-(b + v.shape[0]) // K); pad = ((b - cb * K, eb * K - b - v.shape[0]), (a - ca * K, ea * K - a - v.shape[1])); m = lambda f: np.pad(f.astype(np.float32), pad).reshape(eb - cb, K, ea - ca, K).mean((1, 3)); q = (slice(cb, eb), slice(ca, ea)); g = np.log(np.maximum(v * np.float32(1e-4), -.012) + EPS)
        for n in range(4):
            o = ok & (part == n)
            if not o.any(): continue
            c = m(o); u = np.stack([m(np.where(o, g[..., k], 0)) for k in range(4)], -1) / np.maximum(c, 1e-6)[..., None]; good = c > .5; dd = (m(d * o) + 1) * good
            t = dd > best[q]; best[q] = np.where(t, dd, best[q]); own[q] = np.where(t, len(P), own[q]); V[q] = np.where(t[..., None], u, V[q]); P.append((f'{i}-{n}', ca, cb, u, good))
    none = own < 0; flat = np.array([V[~none][:, k].mean() for k in range(4)], np.float32); V[none] = flat; gx = np.zeros((hh, ww, 4), np.float32); gy = gx.copy(); nx = np.zeros((hh, ww), np.float32); ny = nx.copy()
    # a step from one field to the next, as the square sees it that owns one of the two
    for n, (i, ca, cb, u, good) in enumerate(P):
        q = own[cb:cb + u.shape[0], ca:ca + u.shape[1]] == n
        for g, cnt, ax in ((gx, nx, 1), (gy, ny, 0)):
            s0 = [slice(None)] * 2; s1 = list(s0); s0[ax], s1[ax] = slice(0, -1), slice(1, None); s0, s1 = tuple(s0), tuple(s1); both = good[s0] & good[s1]; w = both * (q[s0].astype(np.float32) + q[s1]); o_ = (slice(cb, cb + w.shape[0]), slice(ca, ca + w.shape[1])); g[o_] += w[..., None] * (u[s1] - u[s0]); cnt[o_] += w
    gx = np.where(nx[..., None] > 0, gx / np.maximum(nx, 1)[..., None], 0); gy = np.where(ny[..., None] > 0, gy / np.maximum(ny, 1)[..., None], 0); gx[:, -1] = 0; gy[-1] = 0; la = 1 / long ** 2; he, we = hh + hh % 2, ww + ww % 2; U = np.empty_like(V); lx = 2 - 2 * np.cos(np.pi * np.arange(we) / we); ly = 2 - 2 * np.cos(np.pi * np.arange(he) / he); den = (la + lx[None] + ly[:, None]).astype(np.float64)
    for k in range(4):
        div = gx[..., k].copy(); div[:, 1:] -= gx[:, :-1, k]; div += gy[..., k]; div[1:] -= gy[:-1, :, k]; r = np.pad((la * V[..., k] - div).astype(np.float64), ((0, he - hh), (0, we - ww)), 'edge'); U[..., k] = cv2.idct(cv2.dct(r) / den)[:hh, :ww]
    fix = {}
    for i, ca, cb, u, good in P:
        c = U[cb:cb + u.shape[0], ca:ca + u.shape[1]] - u; w = cv2.GaussianBlur(good.astype(np.float32), (0, 0), 2.5) + 1e-4; c = cv2.GaussianBlur(np.where(good[..., None], c, 0).astype(np.float32), (0, 0), 2.5) / w[..., None]; fix[i] = ((ca, cb), np.clip(c, -.9, .9).astype(np.float16))
    return fix
def heights(z, x, y, W, H, water=True, workers=8):
    """Metres above the sea, and what kind of water lies there: 0 none, 1 the sea, 2 a lake, 3 a river."""
    w, n = deg(x, y, z); e, s = deg(x + W, y + H, z); D = np.zeros((H, W), np.float32); B = np.ones((H, W), np.uint8)
    def one(q):
        la, lo = q; i = f"Copernicus_DSM_COG_10_{'N' if la >= 0 else 'S'}{abs(la):02d}_00_{'E' if lo >= 0 else 'W'}{abs(lo):03d}_00"; xa, ya = merc(lo, la + 1, z); xb, yb = merc(lo + 1, la, z); xa, ya, xb, yb = max(x, int(xa) - 1), max(y, int(ya) - 1), min(x + W, int(xb) + 2), min(y + H, int(yb) + 2)
        if xb <= xa or yb <= ya: return None
        d = window(f'{DEM}/{i}_DEM/{i}_DEM.tif', z, xa, ya, xb - xa, yb - ya, Resampling.average if z <= 9 else Resampling.cubic, -32767., **({'OVERVIEW_LEVEL': 0} if z == 10 else {}))
        b = window(f'{DEM}/{i}_DEM/AUXFILES/{i}_WBM.tif', z, xa, ya, xb - xa, yb - ya, Resampling.nearest, 255) if water and d is not None else None
        if b is not None:      # the last points of a square have no value of their own: they take their neighbour's
            for _ in range(3): e = b == 255; n_ = np.pad(np.where(e, 0, b), 1, 'edge'); b = np.where(e, np.maximum.reduce([n_[1:-1, 2:], n_[1:-1, :-2], n_[2:, 1:-1], n_[:-2, 1:-1]]), b)
        return None if d is None else (xa - x, ya - y, d, b)
    with ThreadPoolExecutor(workers) as ex:
        for g in ex.map(one, [(la, lo) for la in range(math.floor(s), math.floor(n) + 1) for lo in range(math.floor(w), math.floor(e) + 1)]):
            if g is None: continue
            a, b, d, k = g; c = (slice(b, b + d.shape[0]), slice(a, a + d.shape[1])); ok = d > -30000; D[c] = np.where(ok, d, D[c]); B[c] = np.where(ok, 0 if k is None else np.where(k == 255, 0, k), B[c])
    if water: heal(D, B)
    return D, B
def heal(D, B):
    """Where four squares meet, one point has no water of its own: with height nought and sea all round, it is sea."""
    B[(B == 0) & (np.abs(D) < .5) & (cv2.boxFilter((B == 1).astype(np.uint8), -1, (3, 3), normalize=False) >= 6)] = 1

def made(sea, dry, metre):
    """Land that was taken from the sea since the heights were measured: dry in the picture, in one piece, and joined to the shore or half a square kilometre large. Out in the water the same look is only a cloud, a ship at anchor or the sun on the waves."""
    k = max(3, int(120 / metre) | 1); far = cv2.distanceTransform(sea.astype(np.uint8), cv2.DIST_L2, 3) * metre; new = cv2.morphologyEx((sea & dry & (far < 2500)).astype(np.uint8), cv2.MORPH_OPEN, np.ones((k, k), np.uint8)); n, l, st, _ = cv2.connectedComponentsWithStats(new)
    big = np.flatnonzero(st[:, cv2.CC_STAT_AREA] * metre * metre > 5e5) # an island that a river made
    return np.isin(l, np.setdiff1d(np.union1d(l[(far < 150) & (new > 0)], big), 0))

# ---- the hand that paints ----
L3 = np.float32([.3, .59, .11])
def curve(A, exp=3.7, sat=1.42, con=.60, white=.80):
    x = np.clip(A, 0, None) * exp; w = white * exp; x = x * (1 + x / (w * w)) / (1 + x); v = np.clip(x, 0, 1) ** (1 / 2.2); y = (v @ L3)[..., None]; c = v - y; v = y + c * (sat * (1 - .5 * np.clip((y - .7) / .3, 0, 1))); g = np.clip((v[..., 1:2] - np.maximum(v[..., 0:1], v[..., 2:3])) * 4, 0, 1); v = v + g * np.float32([.030, -.012, -.006]); t = np.clip(v, 0, 1); v = v * (1 - con) + t * t * (3 - 2 * t) * con; y = np.clip(y, 0, 1)
    return np.clip(v + np.float32([.014, .004, -.018]) * y + np.float32([-.012, .0, .018]) * (1 - y) ** 2, 0, 1).astype(np.float32)
def family(v):
    """The small natural family: soft green, sage and gold, warm sand, grey-brown rock, cool snow, teal water, warm clay."""
    L = cv2.cvtColor(v, cv2.COLOR_RGB2Lab); l, a, b = L[..., 0] / 100, L[..., 1], L[..., 2]; gr = np.clip(-a / 22, 0, 1); a2 = a * (1 - .30 * gr); b2 = b * (1 - .34 * gr); w = np.clip(b / 40, 0, 1) * (1 - gr); b2 = b2 * (1 - .22 * w); a2 = a2 + 1.2 * w; pu = ss(1.5, -5, b2) * ss(-6, 1, a2); a2 = a2 * (1 - .75 * pu); b2 = b2 * (1 - .55 * pu)
    k = np.clip(a2 - np.maximum(b2, 0) / 1.6, 0, None); a2 = a2 - .62 * k; b2 = b2 + .34 * k      # pink and mauve ground and towns become warm clay
    l2 = l * (1 - .04 * gr); l2 = l2 + .13 * (1 - ss(0, .62, l2)) * (1 - np.exp(-l2 * 9)) - .075 * ss(.72, .97, l2)
    return np.clip(cv2.cvtColor(np.stack([np.clip(l2, 0, 1) * 100, a2 * .86, b2 * .86], -1).astype(np.float32), cv2.COLOR_Lab2RGB), 0, 1)
def tone(v, m, st):
    """Greens a little warmer, the rest calmer and deeper, no blue in the shade of a slope. The sea keeps its colour."""
    L = cv2.cvtColor(v, cv2.COLOR_RGB2Lab); l, a, b = L[..., 0], L[..., 1], L[..., 2]; w = ss(12, 32, l) * (1 - ss(86, 96, l)) * m; g = ss(-1, -9, a); a2 = a + w * (1.4 * g - .55 * np.clip(a, 0, 6) * (1 - g)); b2 = b + w * (1.2 + 3.2 * g); k = ss(3, -3, b2) * m * st * (1 - ss(45, 65, l))
    a2, b2 = a2 * (1 - .7 * k), b2 * (1 - .75 * k); l2 = l - w * 3.2 * (1 - ss(60, 80, l))
    t = ss(.3, 2.2, a2) * ss(-3, 1, b2) * (1 - ss(7, 14, b2)) * ss(22, 32, l2) * (1 - ss(72, 84, l2)) * m; b2 = b2 + t * .72 * np.maximum(13 - b2, 0); a2 = a2 + t * .9      # grey towns beside green fields look mauve: they are clay
    q = np.hypot(a2, b2); green = ss(0, -7, a2); q = np.where(q > 26, (26 + 20 * np.tanh((q - 26) / 20)) / np.maximum(q, 1), 1) * (1 - m * (.24 * (1 - green) + .08 * green))      # calm, and nothing shouts
    l3 = np.interp(l2, *LIGHT); return np.clip(cv2.cvtColor(np.stack([l2 + (l3 - l2) * m, a2 * q, b2 * q], -1).astype(np.float32), cv2.COLOR_Lab2RGB), 0, 1)
LIGHT = [0, 14, 27, 42, 57, 65, 73, 84, 95, 100], [0, 19, 34, 48.5, 60, 68, 77, 88, 96, 100]          # the shade is never a hole, the sand is light
def paint(V, dry, steep, light=1.):
    o = np.empty(V.shape, np.uint8)
    for a in range(0, len(V), 512): q = slice(a, a + 512); v = curve(V[q] * light); o[q] = (tone((v + (family(v) - v) / 3).astype(np.float32), dry[q], steep[q]) * 255 + .5).astype(np.uint8)
    return o
def nd(A): return (A[..., 1] - A[..., 3]) / (A[..., 1] + A[..., 3] + 1e-4)
def clouds(A, B, k=1):
    """A cloud is white in all bands, and in the other season the same ground is much darker. Snow lies there in both."""
    with np.errstate(invalid='ignore'): c = (A[..., 2] > .13) & (A[..., 2] - B[..., 2] > .06) & (A[..., 3] > .12) & (A[..., 2] > A[..., 0] * .78)
    e = lambda n: cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (n, n)); return cv2.dilate(cv2.morphologyEx(c.astype(np.uint8), cv2.MORPH_OPEN, e(5 if k == 1 else 1)), e(23 if k == 1 else 3)) > 0
def inland(V, water):
    """One deep, calm teal for rivers and lakes."""
    w = cv2.GaussianBlur(water.astype(np.float32), (0, 0), .8)[..., None]
    for a in range(0, len(V), 512): q = slice(a, a + 512); V[q] = V[q] * (1 - w[q] * .8) + w[q] * np.float32([.026, .044, .050]) * .8 * np.clip((V[q] @ L3)[..., None] / .05, .8, 1.25)
    return V
def finish(P, V, sea, deep, calm, ram):
    """The sea takes the colour of the whole earth's picture, greener over the shallows, with its foam; and what lies far from the country is a little quieter, without a line. [ram]: metres of one point."""
    get = lambda f, q: f(q) if callable(f) else f[q]; d = cv2.distanceTransform(sea.astype(np.uint8), cv2.DIST_L2, 5) * ram if sea.any() else None; edge = cv2.GaussianBlur(sea.astype(np.float32), (0, 0), 1.) if sea.any() else None
    for a in range(0, len(P), 512):
        q = slice(a, a + 512); f = P[q].astype(np.float32); k = get(calm, q)[..., None]
        if k.min() < .995: g = f.mean(-1, keepdims=True); f = ((f * .72 + g * .28) * .80 + np.float32([6.3, 8.7, 11.9])) * (1 - k) + f * k
        if d is not None and edge[q].any():
            e = d[q]; foam = (np.clip(((V[q] @ L3) - .10) / .12, 0, 1) * np.exp(-e / 95) * .8)[..., None]; near, wide = (np.exp(-e / 420) * .62)[..., None], (np.exp(-e / 5200) * .30)[..., None]; c = get(deep, q) * (1 - wide) + np.float32([34, 92, 116]) * wide; c = c * (1 - near) + np.float32([74, 134, 140]) * near; c = c * (1 - foam) + np.float32([232, 238, 236]) * foam; m = edge[q][..., None]; f = f * (1 - m) + c * m
        P[q] = f + .5
    return P
def world(who):
    """The picture of the whole earth (NASA Blue Marble) where this country lies, one point for 16."""
    return cv2.imread(os.path.join(HERE, f'world-{who}.webp'))[..., ::-1]
def focus(who, x, y, W, H, step):
    """1 where the country is, less and less beyond it: a soft egg, never the line of a border."""
    lo, la, a, b = LAND[who]['focus']; X = np.arange(W // step, dtype=np.float32) * step + step / 2 + x; Y = np.arange(H // step, dtype=np.float32) * step + step / 2 + y; lon = deg(X, 0, 8)[0]; lat = np.array([deg(0, v, 8)[1] for v in Y]); return np.exp(-(((lon[None] - lo) / a) ** 4 + ((lat[:, None] - la) / b) ** 4) ** 2).astype(np.float32)
def sun(day, lat):
    """Where the sun stands at half past ten: its height and its bearing."""
    g = 2 * np.pi / 365.24 * (day - 1); dec = .006918 - .399912 * np.cos(g) + .070257 * np.sin(g) - .006758 * np.cos(2 * g) + .000907 * np.sin(2 * g); la = np.radians(lat); ha = np.radians(-22.5); el = np.arcsin(np.sin(la) * np.sin(dec) + np.cos(la) * np.cos(dec) * np.cos(ha)); return float(el), float(np.arctan2(np.sin(ha), np.cos(ha) * np.sin(la) - np.tan(dec) * np.cos(la)) + np.pi)
def slopes(D, gr): gy, gx = np.gradient(cv2.GaussianBlur(D, (0, 0), 1.2)); return gx / gr, gy / gr
def lit(gx, gy, el, az): return np.clip((-gx * np.sin(az) * np.cos(el) + gy * np.cos(az) * np.cos(el) + np.sin(el)) / np.sqrt(gx * gx + gy * gy + 1), 0, 1).astype(np.float32)

# ---- pass 1 and 2 ----
def fixes(who, q, work):
    f = np.load(f'{work}/{who}-{q}-fix.npz'); x, y, _, _ = frame(who); return {'corner': (x, y), **{i: (tuple(f[f'{i}_at'].tolist()), f[i]) for i in f.files if not i.endswith('_at')}}
def small(who, work):
    c = LAND[who]; x, y, W, H = frame(who); q = [c['season'], *c['fill']]; o = c.get('other'); q += [o['season'], *o['fill']] if o else []
    for s in dict.fromkeys(q):
        f = f'{work}/{who}-{s}.npy'
        if os.path.exists(f): continue
        L = list(read(s, 8, x, y, W, H, work, 12)); say(who, s, len(L), 'squares'); fix = agree(L, W, H); np.savez(f'{work}/{who}-{s}-fix.npz', **{i: v for i, (_, v) in fix.items()}, **{f'{i}_at': np.array(p) for i, (p, _) in fix.items()}); big = np.array([[float(v[..., k].min()), float(v[..., k].max())] for _, v in fix.values() for k in range(3)]); say('the squares change by', np.round(np.percentile(np.abs(big), (50, 90, 100)), 3)); fix.update(squares=L, corner=(x, y)); A = season(s, 8, x, y, W, H, work, fix=fix); del L, fix; np.save(f, np.where(np.isnan(A), -32768, np.clip(np.round(A * 1e4), -9999, 32767)).astype(np.int16)); say(who, s, W, 'x', H, 'without a picture %.2f %%' % (np.isnan(A[..., 0]).mean() * 100))
def spread(v, m, s):
    """Values known only at some places, carried softly to all; where nothing is near, from further away."""
    three = v.ndim == 3; k = cv2.GaussianBlur(m.astype(np.float32), (0, 0), s); o = cv2.GaussianBlur(np.where(m[..., None] if three else m, v, 0).astype(np.float32), (0, 0), s); r = o / ((k[..., None] if three else k) + 1e-6)
    if k.min() >= .004 or not m.any(): return r
    t = ss(.0005, .004, k); t = t[..., None] if three else t; return r * t + (spread(v, m, s * 3) if s * 3 < max(m.shape) else v[m].mean(0).astype(np.float32)) * (1 - t)
def light(q):
    """How the sun of that day lay on one piece of the relief, and how steep it is, drawn down to zoom 8."""
    j, i, z, x, y, day = q; g = 8; d, _ = heights(z, x - g, y - g, T + 2 * g, T + 2 * g, water=False, workers=2); la = deg(0, y + T / 2, z)[1]; gx, gy = slopes(d, 2 * HALF / (T << z) * math.cos(math.radians(la))); e, a = sun(day, la); k = T >> z - 8; s = lambda v: cv2.resize(v[g:-g, g:-g], (k, k), interpolation=cv2.INTER_AREA); return j, i, s(lit(gx, gy, e, a)), s(np.degrees(np.arctan(np.hypot(gx, gy))).astype(np.float32))
def join(who, work):
    c = LAND[who]; X, Y, W, H = frame(who); get = lambda s: (lambda a: np.where(a == -32768, np.nan, a * np.float32(1e-4)).astype(np.float32))(np.load(f'{work}/{who}-{s}.npy')); o = c.get('other'); K = 8; keep = {}
    def filled(cc, name):
        A = get(cc['season'])
        for i, q in enumerate(cc['fill']):
            B = get(q); ok = ~np.isnan(B[..., 0]); hole = np.isnan(A[..., 0]); cl = clouds(A, B, 0) & ok; both = ok & ~hole & ~cl; f = lambda v: cv2.resize(np.where(both[..., None], v, 0), (W // K, H // K), interpolation=cv2.INTER_AREA); m = cv2.resize(both.astype(np.float32), (W // K, H // K), interpolation=cv2.INTER_AREA)
            m = cv2.GaussianBlur(m, (0, 0), 2.5)[..., None] + 1e-4; r = np.clip((cv2.GaussianBlur(f(A), (0, 0), 2.5) / m + .004) / (cv2.GaussianBlur(f(B), (0, 0), 2.5) / m + .004), .5, 2.); near = ss(.02, .3, cv2.GaussianBlur(m[..., 0], (0, 0), 1)); r = r * near[..., None] + 1 - near[..., None]; keep[f'{name}{i}'] = r.astype(np.float16)
            take = (hole | cl) & ok; A = np.where(take[..., None], B * cv2.resize(r.astype(np.float32), (W, H), interpolation=cv2.INTER_LINEAR), A); say(name, q, 'holes %.2f %%' % (hole.mean() * 100), 'clouds %.2f %%' % (cl.mean() * 100))
        return A
    A = filled(c, 'fill'); days = np.full((H // K, W // K), c['day'], np.float32)
    if o:
        p = np.array([[merc(a, b, 8)[0] - X, merc(a, b, 8)[1] - Y] for a, b in o['where']]); m = cv2.fillPoly(np.zeros((H, W), np.uint8), [np.round(p).astype(np.int32)], 1).astype(np.float32); m = cv2.resize(cv2.GaussianBlur(cv2.resize(m, (W // K, H // K), interpolation=cv2.INTER_AREA), (0, 0), 14), (W, H), interpolation=cv2.INTER_LINEAR); keep['west'] = cv2.resize(m, (W // K, H // K), interpolation=cv2.INTER_AREA).astype(np.float16); B = filled(o, 'west_fill'); m = m[..., None]; A = np.where(np.isnan(B), A, np.where(np.isnan(A), B, A * (1 - m) + B * m)); days = np.where(keep['west'] > .5, o['day'], days)
    fh = f'{work}/{who}-heights.npz'
    if os.path.exists(fh): D, wb = np.load(fh)['d'], np.load(fh)['w']
    else: D, wb = heights(8, X, Y, W, H, workers=16); np.savez(fh, d=D, w=wb)
    say('heights from', round(float(D.min())), 'to', round(float(D.max()))); lat = np.array([deg(0, Y + j + .5, 8)[1] for j in range(H)], np.float32); gr = (2 * HALF / (T << 8) * np.cos(np.radians(lat)))[:, None]; gap = np.isnan(A[..., 0]); sea = wb == 1
    ndw = np.where(gap, 0, nd(A)); water = ~gap & (ndw > .10) & (A[..., 3] < .075) & ~sea; land = ~gap & ~sea & ~water
    # The haze: the darkest value of each band, place by place, softly.
    c_ = 64; hh, ww = H // c_, W // c_; dark = np.zeros((hh, ww, 3), np.float32); has = np.zeros((hh, ww), bool)
    for j in range(hh):
        for i in range(ww):
            q = (slice(max(0, j * c_ - c_), (j + 2) * c_), slice(max(0, i * c_ - c_), (i + 2) * c_)); m = land[q]
            if m.sum() > 4000: dark[j, i] = np.percentile(A[q][m][::3, :3], .4, axis=0); has[j, i] = True
    dark = np.where(has[..., None], np.minimum(dark, np.float32([.03, .035, .045]) / .72), 0); air = np.clip(spread(dark, has, 1.6) * .72, 0, [.03, .035, .045]).astype(np.float32); keep['air'] = air; say('haze, middle', np.round(np.median(air[has], 0), 4), 'most', np.round(air[has].max(0), 4))
    # The old shade: how much each band follows the sun, in windows of some 30 km. Worked out from the light of a finer relief, since a middle of lights is the light of the middle.
    z = 10; f = 1 << z - 8; I = np.zeros((H, W), np.float32); SL = np.zeros((H, W), np.float32); fl = f'{work}/{who}-light.npz'
    if os.path.exists(fl): I, SL = np.load(fl)['i'], np.load(fl)['s']
    else:
        jobs = [(j, i, z, X * f + i * T, Y * f + j * T, float(days[min(days.shape[0] - 1, (j * T + T // 2) // f // K), min(days.shape[1] - 1, (i * T + T // 2) // f // K)])) for j in range(H * f // T) for i in range(W * f // T) if not sea[j * T // f:(j + 1) * T // f, i * T // f:(i + 1) * T // f].all()]
        with multiprocessing.get_context('forkserver').Pool(18) as pool:
            for j, i, a, b in pool.imap_unordered(light, jobs, 4): k = T // f; I[j * k:j * k + k, i * k:i * k + k] = a; SL[j * k:j * k + k, i * k:i * k + k] = b
        np.savez(fl, i=I, s=SL)
    say('light of the relief'); rows = [slice(a, min(H, a + 1024)) for a in range(0, H, 1024)]
    def part(v, q):
        """A small field drawn out over some rows of the country."""
        v = v.astype(np.float32); k = W / v.shape[1]; return cv2.remap(v, *np.meshgrid(((np.arange(W, dtype=np.float32) + .5) / k - .5).astype(np.float32), ((np.arange(q.start, q.stop, dtype=np.float32) + .5) / k - .5).astype(np.float32)), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    V = np.empty((H, W, 3), np.float32)
    for q in rows: V[q] = np.where(gap[q][..., None], 0, A[q][..., :3]) - part(air, q)
    del A; m = (land & (SL > 4) & (V.min(-1) < .28)).astype(np.float32); bl = lambda v: cv2.blur(v, (97, 97))[::K, ::K]; n = bl(m) + 1e-6; mx = bl(m * I) / n; vx = bl(m * I * I) / n - mx * mx; C = np.zeros((H // K, W // K, 3), np.float32); sure = C.copy()
    for k in range(3):
        y = np.minimum(V[..., k], .35); my = bl(m * y) / n; cov = bl(m * I * y) / n - mx * my; b = cov / (vx + 1e-7); a = my - b * mx; r = cov / np.sqrt((vx + 1e-9) * np.maximum(bl(m * y * y) / n - my * my, 1e-9)); C[..., k] = np.where(b > 1e-3, np.clip(a / np.maximum(b, 1e-3), .12, 6), 6); sure[..., k] = ss(.10, .32, r) * ss(.03, .12, n)
    C = np.exp(cv2.GaussianBlur(np.log(C), (0, 0), 6)); sure = cv2.GaussianBlur(sure, (0, 0), 6); keep['shade'] = C.astype(np.float16); keep['sure'] = sure.astype(np.float16); say('old shade: sure of it', np.round([np.percentile(sure[n > .3], p) for p in (10, 50, 90)], 2) if (n > .3).any() else '-')
    
    for q in rows: k = part(C, q); V[q] = np.maximum(V[q], .002) * (1 + (np.clip(((.75 + k) / (I[q][..., None] + k)) ** (.6 * part(sure, q)), .72, 1.9) - 1) * (ss(2, 9, SL[q]) * ~(water[q] | sea[q]))[..., None])
    del I; lk = cv2.resize(land.astype(np.float32), (W // K, H // K), interpolation=cv2.INTER_AREA); back = cv2.resize(np.where(land[..., None], V, 0), (W // K, H // K), interpolation=cv2.INTER_AREA) / np.maximum(lk, 1e-3)[..., None]; back = spread(back, lk > .3, 5)
    for q in rows: V[q] = np.where(gap[q][..., None], part(back, q), V[q])
    V = inland(V, water); dry = cv2.GaussianBlur((~(sea | water)).astype(np.float32), (0, 0), 1.); st = ss(7, 14, SL).astype(np.float32); del SL, D, gap; calm = focus(who, X, Y, W, H, K); keep['calm'] = calm.astype(np.float16)
    # The same middle brightness for every country: the light is turned until its land has it.
    t = (land & (cv2.resize(calm, (W, H)) > .9))[::16, ::16]; v = V[::16, ::16][t][:, None]; one = np.ones(v.shape[:2], np.float32); lo, hi = .4, 2.5
    for _ in range(12):
        g = (lo * hi) ** .5; m = float(np.median(cv2.cvtColor(paint(v, one, one * 0, g).astype(np.float32) / 255, cv2.COLOR_RGB2Lab)[..., 0])); lo, hi = (g, hi) if m < MIDDLE else (lo, g)
    keep['light'] = np.float32(g); say('light', round(g, 3), 'gives', round(m, 1)); w_ = world(who).astype(np.float32); far = cv2.resize(cv2.erode(sea[8::16, 8::16].astype(np.uint8), np.ones((3, 3), np.uint8)), (w_.shape[1], w_.shape[0])) > 0; deep = spread(w_, far & (w_[..., 2] > w_[..., 0] * 1.3), 3) if far.any() else w_; keep['deep'] = cv2.resize(deep, (W // K, H // K), interpolation=cv2.INTER_CUBIC).astype(np.float16)
    P = finish(paint(V, dry, st, g), V, sea, lambda q: part(keep['deep'], q), lambda q: part(calm, q), 250.); q = P[::16, ::16][t]; say('painted, middle', np.median(q, 0)); keep['back'] = back.astype(np.float16); keep['days'] = days
    np.savez_compressed(f'{work}/{who}-join.npz', **keep); np.save(f'{work}/{who}-land.npy', P); cv2.imwrite(f'{work}/{who}.jpg', cv2.resize(P, None, fx=.2, fy=.2, interpolation=cv2.INTER_AREA)[..., ::-1], [1, 90]); say('done')

# ---- pass 3 ----
def metres(p, step):
    """Heights as a picture without loss (terrarium), in steps no finer than the eye can use."""
    v = np.round(p.astype(np.float64) / step) * step + 32768; return cv2.imencode('.webp', np.dstack([v % 1 * 256, np.floor(v) % 256, np.floor(v / 256)]).astype(np.uint8), [cv2.IMWRITE_WEBP_QUALITY, 101])[1].tobytes()
_join, _one = {}, threading.Lock()
def piece(job):
    """One piece of zoom 9 in full: {(zoom, x, y): picture}, {(zoom, x, y): heights}, and where it is green."""
    who, bx, by, work, want, out, top = job; c = LAND[who]; S9 = T << top - 9; M = S9 // 16; far = 1 << 12 - top      # top: the zoom it is made from; far: how much coarser than the full one
    with _one:
        if who not in _join: _join[who] = dict(np.load(f'{work}/{who}-join.npz'))
    J = _join[who]; X, Y, W8, H8 = frame(who); t1 = time.time(); note = {}; x, y = bx * S9 - M, by * S9 - M; W = H = S9 + 2 * M; F = 1 << top - 8
    def at(f):
        """What pass 2 measured, here: a small field of the country drawn out over this piece."""
        f = f.astype(np.float32); k = W8 / f.shape[1] * F; mx, my = np.meshgrid(((np.arange(W, dtype=np.float32) + .5 + x - X * F) / k - .5).astype(np.float32), ((np.arange(H, dtype=np.float32) + .5 + y - Y * F) / k - .5).astype(np.float32)); return cv2.remap(f, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    fx = lambda q: J.setdefault('fix' + q, None) or J.update({'fix' + q: fixes(who, q, work)}) or J['fix' + q]
    def whole(cc, name):
        A = season(cc['season'], top, x, y, W, H, work, fix=fx(cc['season'])); hole = np.isnan(A[..., 0]); note['holes'] = round(float(hole.mean() * 100), 2)
        for i, q in enumerate(cc['fill']):
            if i and hole.mean() < 2e-5: break
            B = season(q, top, x, y, W, H, work, fix=fx(q)); ok = ~np.isnan(B[..., 0]); cl = clouds(A, B, top == 12) & ok; take = (hole | cl) & ok; note['clouds'] = round(float(cl.mean() * 100), 2)
            if take.any():
                r = at(J[f'{name}{i}']); a = np.where(take, 1, cv2.GaussianBlur(take.astype(np.float32), (0, 0), 3))
                for k in range(4): f = B[..., k] * r[..., k]; A[..., k] = np.where(hole & ok, f, np.where(ok, A[..., k] * (1 - a) + f * a, A[..., k]))
            hole = np.isnan(A[..., 0])
        return A
    D, wb = heights(top, x, y, W, H); sea = wb == 1; day = c['day']
    if sea.all(): return who, bx, by, {}, {}, None, note
    if 'west' in J:
        m = at(J['west']); o = c['other']
        if m.max() < .01: A = whole(c, 'fill')
        elif m.min() > .99: A = whole(o, 'west_fill'); day = o['day']
        else: A = whole(c, 'fill'); B = whole(o, 'west_fill'); m = m[..., None]; A = np.where(np.isnan(B), A, np.where(np.isnan(A), B, A * (1 - m) + B * m)); day = o['day'] if m.mean() > .5 else day; del B
    else: A = whole(c, 'fill')
    gap = np.isnan(A[..., 0]); lat = deg(0, y + H / 2, top)[1]; GR = 2 * HALF / (T << top) * math.cos(math.radians(lat)); gx, gy = slopes(D, GR); SL = np.degrees(np.arctan(np.hypot(gx, gy))).astype(np.float32); ndw = np.where(gap, 0, nd(A)); new = made(sea, ~gap & (ndw <= -.05), GR); sea &= ~new; water = ~gap & (ndw > .10) & (A[..., 3] < .075) & (SL < 5) & ~sea
    green = np.where(gap | sea, 0, np.clip((A[..., 3] - A[..., 0]) / (A[..., 3] + A[..., 0] + 1e-4), 0, 1)); green = (green * 255).astype(np.uint8)[M:-M, M:-M]
    V = np.where(gap[..., None], at(J['back']), np.maximum(A[..., :3] - at(J['air']), .002)).astype(np.float32); del A
    el, az = sun(day, lat); I = lit(gx, gy, el, az); del gx, gy; tn, dx, dy = math.tan(el) * GR * 2, math.sin(az) * 2, -math.cos(az) * 2; rise = float(D.max() - D.min())
    if rise > 60:
        occ = np.full(D.shape, -1e4, np.float32)
        for k in range(1, 70):
            if k * tn > min(2200, rise): break
            np.maximum(occ, cv2.warpAffine(D, np.float32([[1, 0, dx * k], [0, 1, dy * k]]), (W, H), flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP, borderMode=cv2.BORDER_REPLICATE) - tn * k, out=occ)
        I *= .25 + .75 * np.clip(1 - (occ - D) / 18, 0, 1); del occ
        C, su, f = at(J['shade']), at(J['sure']), ss(2, 9, SL) * ~(water | sea)
        for k in range(3): V[..., k] *= 1 + (np.clip(((math.sin(el) + C[..., k]) / (I + C[..., k])) ** (.6 * su[..., k]), .72, 1.9) - 1) * f
        del C, su, f
    del I; V = inland(V, water); dry = cv2.GaussianBlur((~(sea | water)).astype(np.float32), (0, 0), 1.); im = finish(paint(V, dry, ss(7, 14, SL), float(J['light'])), V, sea, at(J['deep']), at(J['calm']), GR); del V, dry
    pic, hs = {}, {}; z, m, n = top, M, S9
    while z >= 9:
        s = {12: None, 11: (5, 9, 1.4), 10: (5, 14, 1.8), 9: (7, 18, 2.2)}[z] if top == 12 else (3, 8, 1.) if z == 9 else None; a = cv2.bilateralFilter(im, *s) if s else im
        for j in range(n // T):
            for i in range(n // T):
                k = (z, (bx << z - 9) + i, (by << z - 9) + j)
                if want is None or z == 9 or (k[1] >> z - 10, k[2] >> z - 10) in want: pic[k] = cv2.imencode('.webp', a[m + j * T:m + (j + 1) * T, m + i * T:m + (i + 1) * T, ::-1], [cv2.IMWRITE_WEBP_QUALITY, 80])[1].tobytes()
        z -= 1; m //= 2; n //= 2; im = cv2.resize(im, (im.shape[1] // 2, im.shape[0] // 2), interpolation=cv2.INTER_AREA)
    D = D[M:-M, M:-M]
    for z in range(min(11, top), 8, -1):
        f = 1 << top + 1 - z; u = cv2.resize(D, (S9 // f, S9 // f), interpolation=cv2.INTER_AREA)
        for j in range(S9 // f // 256):
            for i in range(S9 // f // 256):
                k = (z, (bx << z - 9) + i, (by << z - 9) + j); p = u[j * 256:j * 256 + 256, i * 256:i * 256 + 256]
                if want is not None and z > 9 and (k[1] >> z - 10, k[2] >> z - 10) not in want or z == 11 and p.max() - p.min() < 90: continue      # in the plains zoom 10 says it all
                hs[k] = metres(p, 1 if z == 9 else .5)
    if out and top == 12: cv2.imwrite(f'{out}/green-{bx}-{by}.png', green)
    note.update(s=round(time.time() - t1, 1), gb=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e6, 1)); return who, bx, by, pic, hs, None, note
def near(who, work):
    """Zoom 9 of a whole country, for the map inside the app: made from pictures of 60 metres, four times as coarse as the packs, by the same hand. Pictures and heights into two files of work."""
    import shapely, make as streets
    g = shapely.union_all([streets.shape(v) for v in streets.PROVINCES.values() if v[:2].lower() == who]); g = shapely.intersection(g, shapely.box(*CUT[who]))
    g = shapely.transform(shapely.buffer(shapely.simplify(g, .02), .12), lambda c: np.column_stack([v / T for v in merc(c[:, 0], c[:, 1], 9)])); a, b, c, d = map(int, g.bounds); want = [(i, j) for i in range(a, c + 1) for j in range(b, d + 1) if g.intersects(shapely.box(i, j, i + 1, j + 1))]; say(who, len(want), 'pieces of zoom 9'); pic, hs = {}, {}; box = f'{work}/{who}-near'; os.makedirs(box, exist_ok=True)
    def one(q):      # what is made stays, so that it goes on where it was stopped
        f = f'{box}/{q[0]}-{q[1]}.pkl'
        if not os.path.exists(f):
            r = piece((who, *q, work, set(), None, 10))
            with open(f + '.new', 'wb') as o: pickle.dump((r[3], r[4], r[6]), o)
            os.replace(f + '.new', f)
        with open(f, 'rb') as o: return q, *pickle.load(o)
    with ThreadPoolExecutor(int(os.environ.get('JOBS', 12))) as pool:      # small pieces wait for the net and not for the machine: many hands, one copy of what pass 2 measured
        for i, (q, p, h, note) in enumerate(f.result() for f in as_completed([pool.submit(one, q) for q in want])):
            pic.update(p); hs.update(h)
            if i % 25 == 0: say(i + 1, q, note)
    for l, t in (('s', pic), ('d', hs)): n, size = pmtiles.write(f'{work}/{who}-near-{l}.pmtiles', t, 'webp'); say(who, l, n, 'pieces', round(size / 1e6, 1), 'MB')
def pack(path):
    f = open(path, 'rb'); return pmtiles.far(lambda a, n: (f.seek(a), f.read(n))[1])
def base(earth, work, out):
    """The map inside the app: the whole earth to zoom 4 (from the folder [earth]: base-s and base-d), both countries over it to zoom 8, and what near() made of zoom 9."""
    dec = lambda b: cv2.imdecode(np.frombuffer(b, np.uint8), cv2.IMREAD_COLOR)[..., ::-1]; webp = lambda a, q: cv2.imencode('.webp', a[..., ::-1], [cv2.IMWRITE_WEBP_QUALITY, q])[1].tobytes(); half = lambda a: cv2.resize(a, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA); _, es = pack(f'{earth}/base-s.pmtiles'); hd, ed = pack(f'{earth}/base-d.pmtiles'); pic, hs, high = {}, {}, {}; sixteen = [(x, y) for x in range(16) for y in range(16)]
    W4 = np.zeros((8192, 8192, 3), np.uint8); has = {k for k in sixteen if es(4, *k)}
    for x, y in has: W4[y * T:y * T + T, x * T:x * T + T] = dec(es(4, x, y))
    for who in LAND:
        X, Y, W, H = frame(who); P = np.load(f'{work}/{who}-land.npy'); D = np.load(f'{work}/{who}-heights.npz')['d']; sea = np.load(f'{work}/{who}-heights.npz')['w'] == 1; jx, jy = np.arange(W, dtype=np.float32), np.arange(H, dtype=np.float32); away = lambda n, v: np.minimum(v + .5, n - v - .5); x4, y4, w4, h4 = X // 16, Y // 16, W // 16, H // 16; q = (slice(y4, y4 + h4), slice(x4, x4 + w4))
        fe = lambda a, b: ss(a, b, away(H, jy))[:, None] * ss(a, b, away(W, jx))[None]; f8 = fe(60, 620); f4 = cv2.resize(f8, (w4, h4), interpolation=cv2.INTER_AREA)[..., None]; P4 = cv2.resize(P, (w4, h4), interpolation=cv2.INTER_AREA).astype(np.float32); land4 = (cv2.resize((~sea).astype(np.float32), (w4, h4), interpolation=cv2.INTER_AREA) > .6) & (f4[..., 0] > .5)
        # beyond its edge the earth takes on the country's tone, less and less
        pad = 90; big = (slice(max(0, y4 - pad), y4 + h4 + pad), slice(max(0, x4 - pad), x4 + w4 + pad)); r = np.zeros(W4[big].shape, np.float32); m = np.zeros(r.shape[:2], bool); i, j = y4 - big[0].start, x4 - big[1].start; r[i:i + h4, j:j + w4] = np.clip(np.log((P4 + 8) / (W4[q].astype(np.float32) + 8)), -.5, .5); m[i:i + h4, j:j + w4] = land4; near_ = cv2.GaussianBlur(m.astype(np.float32), (0, 0), 30); t = spread(r, m, 12); t = (.4 * t + .6 * t.mean(-1, keepdims=True)) * np.clip(near_ * 2.2, 0, 1)[..., None]; e = W4[big].astype(np.float32); dry = (cv2.GaussianBlur(((e[..., 2] < e[..., 0] * 1.25) | (e.sum(-1) > 260)).astype(np.float32), (0, 0), 1.5))[..., None]; W4[big] = np.clip((e + 8) * np.exp(t * dry) - 8, 0, 255); C = W4[q].astype(np.float32); sky = C.copy(); W4[q] = np.clip(C * (1 - f4) + P4 * f4 + .5, 0, 255)
        full = cv2.resize(sky, (W, H), interpolation=cv2.INTER_CUBIC)
        for a in range(0, H, 512): v = slice(a, a + 512); full[v] = np.clip(full[v] * (1 - f8[v][..., None]) + P[v] * f8[v][..., None] + .5, 0, 255)
        cur, cd = full.astype(np.uint8), D * fe(20, 300); del full; ox, oy = X, Y
        for z in (8, 7, 6, 5):
            if z < 8:      # whole pieces again: the earth's picture round it
                a, b, c, d = ox % 1024, oy % 1024, -(ox + cur.shape[1]) % 1024, -(oy + cur.shape[0]) % 1024
                if a or b or c or d:
                    k = 1 << z - 3; e = cv2.resize(W4[(oy - b) // k:(oy + cur.shape[0] + d) // k, (ox - a) // k:(ox + cur.shape[1] + c) // k], (cur.shape[1] + a + c, cur.shape[0] + b + d), interpolation=cv2.INTER_CUBIC); e[b:b + cur.shape[0], a:a + cur.shape[1]] = cur; cur = e; cd = np.pad(cd, ((b, d), (a, c))); ox -= a; oy -= b
                cur, cd, ox, oy = half(cur), half(cd), ox // 2, oy // 2
            for y in range(cur.shape[0] // T):
                for x in range(cur.shape[1] // T): k = (z, ox // T + x, oy // T + y); q = (slice(y * T, y * T + T), slice(x * T, x * T + T)); pic[k] = webp(cur[q], 80); h_ = cv2.resize(cd[q], (256, 256), interpolation=cv2.INTER_AREA); h_ = np.maximum(h_, high[k]) if k in high else h_; high.update({k: h_} if z < 8 else {}); hs[k] = metres(h_, 2 if z < 8 else 1)      # two countries may share a piece from far
        say(who, 'laid into the earth'); del P, cur, cd
    for x, y in has: pic[4, x, y] = webp(W4[y * T:y * T + T, x * T:x * T + T], 84)
    W3 = np.concatenate([np.concatenate([dec(es(3, x, y)) for x in range(8)], 1) for y in range(8)]); h4 = half(W4)
    for x, y in has: W3[y * 256:y * 256 + 256, x * 256:x * 256 + 256] = h4[y * 256:y * 256 + 256, x * 256:x * 256 + 256]
    for z in (3, 2, 1, 0):
        for x in range(1 << z):
            for y in range(1 << z): pic[z, x, y] = webp(W3[y * T:y * T + T, x * T:x * T + T], 86)
        W3 = half(W3) if z else W3
    for z in range(5): hs.update({(z, x, y): b for x in range(1 << z) for y in range(1 << z) if (b := ed(z, x, y))})
    for who in LAND:
        for l, t in (('s', pic), ('d', hs)):
            _, get = pack(f'{work}/{who}-near-{l}.pmtiles'); X, Y, W, H = frame(who, 9); t.update({(9, x, y): b for x in range(X // T, (X + W) // T) for y in range(Y // T, (Y + H) // T) if (b := get(9, x, y))})
    os.makedirs(out, exist_ok=True)
    for l, t, c in (('s', pic, CREDIT + '; NASA Earth Observatory'), ('d', hs, DEMCREDIT + '; NASA Earth Observatory')): n, size = pmtiles.write(f'{out}/base-{l}.pmtiles', t, 'webp', {'name': 'base', 'attribution': c}); say('base-' + l, n, 'pieces', round(size / 1e6, 1), 'MB')
def full(name, work, out, box=None):
    import shapely, make as streets
    os.makedirs(out, exist_ok=True)
    if box: g = shapely.box(*box); who = 'za' if box[1] < 0 else 'bd' if box[0] > 80 else 'pk'
    else: who = streets.PROVINCES[name][:2].lower(); g = streets.shape(streets.PROVINCES[name]); g = shapely.intersection(g, shapely.box(16, -35.2, 33.2, -21)) if who == 'za' else g
    g = shapely.transform(shapely.buffer(shapely.simplify(g, .003), .004), lambda c: np.column_stack([v / T for v in merc(c[:, 0], c[:, 1], 10)])); shapely.prepare(g); a, b, c, d = map(int, g.bounds); want = {(i, j) for i in range(a, c + 1) for j in range(b, d + 1) if g.intersects(shapely.box(i, j, i + 1, j + 1))}; jobs = {}
    for i, j in want: jobs.setdefault((i // 2, j // 2), set()).add((i, j))
    say(name, len(jobs), 'pieces of zoom 9'); pic, hs = {}, {}
    with multiprocessing.get_context('forkserver').Pool(int(os.environ.get('JOBS', 3)), maxtasksperchild=6) as pool:
        for i, (_, bx, by, p, h, _, note) in enumerate(pool.imap_unordered(piece, [(who, a, b, work, w, out, 12) for (a, b), w in sorted(jobs.items())])): pic.update(p); hs.update(h); say(i + 1, (bx, by), note, len(p))
    lon = [deg(i * T, 0, 10)[0] for i in (min(k[0] for k in want), max(k[0] for k in want) + 1)]; lat = [deg(0, j * T, 10)[1] for j in (max(k[1] for k in want) + 1, min(k[1] for k in want))]; bb = (lon[0], lat[0], lon[1], lat[1])
    for letter, t, credit in (('s', pic, CREDIT), ('d', hs, DEMCREDIT)): t = {k: v for k, v in t.items() if k[0] > 9 or box}; n, size = pmtiles.write(f'{out}/{name}-{letter}.pmtiles', t, 'webp', {'name': name, 'attribution': credit}, bb); say(f'{name}-{letter}', n, 'pieces', round(size / 1e6, 1), 'MB')
if __name__ == '__main__':
    k, *a = sys.argv[1:]
    if k == 'small': small(*a)
    elif k == 'join': join(*a)
    elif k == 'near': near(*a)
    elif k == 'base': base(*a)
    elif k == 'full': full(*a[:3], [float(v) for v in a[3].split(',')] if len(a) > 3 else None)
    else: sys.exit(__doc__)
