"""Cuts the streets and houses of one province out of the open map (Overture Maps: OpenStreetMap, with outlines read from the
satellite where nobody has drawn them yet) into the two packs that streetstyle.js draws. Needs numpy, pyarrow and shapely.

  python3 make.py <province, for example gauteng> <folder>        the whole province
  python3 make.py <any name> <folder> west,south,east,north      only this box, to look at

The shapes of the provinces only decide which pieces belong to a file. No border is ever written into it.
Pieces that touch a province are whole, so two neighbours carry the same pieces along the line between them."""
import json, math, multiprocessing, os, pickle, re, sys, time, zlib
import numpy as np, shapely
import pyarrow as pa, pyarrow.compute as pc
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')]
import bangla, cells, pmtiles, read
from cells import CIRC, EXTENT, FAR, MASJID, N, PITCHED, READ, SHOP, SIDE, Z

PROVINCES = {'punjab': 'PK-PB', 'sindh': 'PK-SD', 'balochistan': 'PK-BA', 'khyber-pakhtunkhwa': 'PK-KP', 'islamabad': 'PK-IS', 'gilgit-baltistan': 'PK-GB', 'azad-kashmir': 'PK-JK',
             'gauteng': 'ZA-GP', 'limpopo': 'ZA-LP', 'mpumalanga': 'ZA-MP', 'kwazulu-natal': 'ZA-KZN', 'free-state': 'ZA-FS', 'north-west': 'ZA-NW', 'northern-cape': 'ZA-NC', 'western-cape': 'ZA-WC', 'eastern-cape': 'ZA-EC',
             'dhaka': 'BD-C', 'chattogram': 'BD-B', 'sylhet': 'BD-G', 'khulna': 'BD-D', 'rajshahi': 'BD-E', 'rangpur': 'BD-F', 'mymensingh': 'BD-H', 'barishal': 'BD-A'}   # the names of tools/land/list.py
MOST = 85                                            # trees in one field of 400 metres
BLOCK = 9                                            # one piece of work is one piece of zoom 9, about 65 km wide
# how wide a road is, in metres. South Africa builds wider, and tars more
WIDE = {'motorway': 13, 'trunk': 12, 'primary': 11, 'secondary': 9, 'tertiary': 8, 'unclassified': 5.5, 'residential': 5, 'living_street': 3.8, 'service': 4, 'pedestrian': 3, 'track': 2.6, 'footway': 1.8, 'path': 1.4, 'cycleway': 1.8, 'bridleway': 1.4}
WIDE_ZA = {**WIDE, 'trunk': 13, 'primary': 12, 'secondary': 10.5, 'tertiary': 9.5, 'unclassified': 6.5, 'residential': 6.5, 'living_street': 5}
FROM = {12: {'motorway', 'trunk', 'primary', 'secondary', 'tertiary', 'unclassified'}, 13: {'motorway', 'trunk', 'primary', 'secondary', 'tertiary', 'unclassified', 'residential', 'living_street', 'service', 'pedestrian'}}
KINDS = {**dict.fromkeys(('farmland', 'farmyard', 'meadow', 'grass', 'recreation_ground', 'village_green', 'allotments', 'animal_keeping'), 'field'), **dict.fromkeys(('orchard', 'vineyard', 'plant_nursery'), 'orchard'),
         **dict.fromkeys(('forest', 'wood'), 'wood'), **dict.fromkeys(('scrub', 'grassland', 'heath', 'shrub', 'tundra', 'fell'), 'scrub'), **dict.fromkeys(('park', 'garden', 'pitch', 'playground', 'golf_course', 'dog_park', 'stadium', 'schoolyard'), 'park'),
         **dict.fromkeys(('cemetery', 'grave_yard'), 'grave'), **dict.fromkeys(('sand', 'beach', 'shingle', 'bare_rock', 'scree', 'dune'), 'sand')}
ORDER = ('sand', 'scrub', 'field', 'orchard', 'wood', 'park', 'grave', 'bed', 'water', 'line')
latin = re.compile(r'^[\W\d]*[A-Za-z]'); arabic = re.compile('[\u0600-\u06ff]')

def grid(g, z=0):
    """Degrees to pieces of zoom z."""
    def f(c): s = np.sin(np.radians(c[:, 1])); return np.column_stack(((c[:, 0] + 180) / 360 * (1 << z), (.5 - np.log((1 + s) / (1 - s)) / (4 * math.pi)) * (1 << z)))
    return shapely.transform(g, f)
def deg(x, y, z): return cells.place(x, y, z)
def scale(g, k): return shapely.transform(g, lambda c: c * k)

def named(names):
    """A name as it is written there: the English one, and the one in Urdu."""
    if not names or not names.get('primary'): return '', ''
    c = dict(names.get('common') or []); p = names['primary'].strip(); n = (c.get('en') or (p if latin.match(p) else '')).strip(); u = (c.get('ur') or (p if arabic.search(p) else '')).strip()
    if not n and not u and bangla.BANGLA.search(p): n = bangla.latin(p)      # in Bangladesh most names stand only in Bangla
    if bangla.BANGLA.search(n): n = re.sub(r'\s+', ' ', re.sub('[\u0980-\u09ff\u200c\u200d\u0964]+', ' ', n)).strip(' ,-()') if re.search('[A-Za-z]{3}', n) else bangla.latin(n)      # both on one sign: the English one
    n = re.sub(r'\b[Bb]azar\b', 'Bazaar', n); n = '' if re.match(r'^(St|ST|Rd|Street|Gali)\.? ?(#|[Nn]o)?\.? ?\d*$', n) else n
    return n[:60], u.replace('\u200e', '')[:60]

def shares(a, b, m2):
    """How much of each field is under roofs."""
    k, i = np.unique(np.column_stack((a, b)), axis=0, return_inverse=True); s = np.zeros(len(k)); np.add.at(s, i.ravel(), m2); return k, s, i.ravel()

def write_houses(rings, cx, cy, height, kind, trees):
    """The same bytes as cells.houses, for millions. [rings] polygons in pieces of zoom 14, the rest a number for each."""
    out = {}; a = np.floor(cx * N).astype(np.int64); b = np.floor(cy * N).astype(np.int64); side = np.array([cells.side(y) for y in range(int(b.min() // N) if len(b) else 0, (int(b.max() // N) if len(b) else 0) + 1)]) if len(b) else np.zeros(1); y0 = int(b.min() // N) if len(b) else 0
    if len(rings):
        ext = shapely.get_exterior_ring(rings); c, ix = shapely.get_coordinates(ext, return_index=True); last = np.r_[ix[1:] != ix[:-1], True]; c = c[~last]; ix = ix[~last]; m = side[b[ix] // N - y0] * 10
        x = np.round((c[:, 0] - a[ix] / N) * m).astype(np.int64); y = np.round((b[ix] / N - c[:, 1]) * m).astype(np.int64)
        def ends(ix): s = np.flatnonzero(np.r_[True, ix[1:] != ix[:-1]]); return s, np.r_[s[1:], len(ix)]
        def before(ix):
            s, e = ends(ix); p = np.arange(len(ix)) - 1; p[s] = e - 1; return p
        p = before(ix); keep = (x != x[p]) | (y != y[p]); x, y, ix = x[keep], y[keep], ix[keep]; p = before(ix); two = np.bincount(ix, x[p] * y - x * y[p], len(rings)); n = np.bincount(ix, minlength=len(rings)); good = (n >= 3) & (np.abs(two) >= 800)
        # against the clock
        s, e = ends(ix); st = np.zeros(len(rings), np.int64); en = st.copy(); st[ix[s]] = s; en[ix[s]] = e; o = np.arange(len(ix)); f = two[ix] < 0; o[f] = (st[ix] + en[ix] - 1 - o)[f]; x, y = x[o], y[o]
        g = np.flatnonzero(good); order = g[np.lexsort((g, a[g] % N, b[g] % N, a[g] // N, b[g] // N))]
        cnt = n[order]; lens = 2 + 2 * cnt; at = np.r_[0, np.cumsum(lens)]; v = np.zeros(at[-1], np.int64)
        h10 = np.maximum(10, np.round(height * 10)).astype(np.int64); v[at[:-1]] = h10[order]; v[at[:-1] + 1] = kind[order] + 16 * cnt
        w = np.repeat(np.arange(len(order)), cnt); j = np.arange(len(w)) - np.repeat(np.r_[0, np.cumsum(cnt)[:-1]], cnt); src = st[order][w] + j; X, Y = x[src], y[src]; dx, dy = X.copy(), Y.copy(); q = j > 0; dx[q] -= X[np.flatnonzero(q) - 1]; dy[q] -= Y[np.flatnonzero(q) - 1]
        zz = lambda t: np.where(t >= 0, t * 2, -t * 2 - 1); v[at[w] + 2 + 2 * j] = zz(dx); v[at[w] + 3 + 2 * j] = zz(dy)
        b_, pos = varints(v); body = np.r_[pos, len(b_)][at]; fa, fb = a[order], b[order]; m2 = np.abs(two[order]) / 200
    else: order = np.zeros(0, np.int64); fa = fb = order; m2 = np.zeros(0); body = np.zeros(1, np.int64); b_ = np.zeros(0, np.uint8)
    first = {}; 
    if len(order):
        ch = np.flatnonzero(np.r_[True, (fa[1:] != fa[:-1]) | (fb[1:] != fb[:-1])]); ce = np.r_[ch[1:], len(order)]
        for i, k in zip(ch, ce): first[int(fa[i]), int(fb[i])] = (i, k)
    tr = {}
    for x_, y_, h_ in trees: tr.setdefault((int(x_ * N), int(y_ * N)), []).append((x_, y_, h_))
    raw = b_.tobytes(); built = {}
    for tx, ty in sorted({(p // N, q // N) for p, q in [*first, *tr]}):
        o = bytearray([1]); m = cells.side(ty) * 10
        for j in range(N):
            for i in range(N):
                f = (tx * N + i, ty * N + j); r = first.get(f)
                if r: cells.var(o, int(r[1] - r[0])); o += raw[body[r[0]]:body[r[1]]]; built[f] = min(255, round(float(m2[r[0]:r[1]].sum()) * 100 / (m / N) ** 2 / .75 * 255))
                else: o.append(0)
                l = tr.get(f, ()); cells.var(o, len(l))
                for x_, y_, h_ in l: cells.zig(o, round((x_ - f[0] / N) * m)); cells.zig(o, round((f[1] / N - y_) * m)); cells.var(o, round(h_ * 10))
        out[Z, tx, ty] = cells.pack(o)
    return out, built
def varints(v):
    n = 1 + (v >= 1 << 7).astype(np.int64) + (v >= 1 << 14) + (v >= 1 << 21) + (v >= 1 << 28); at = np.r_[0, np.cumsum(n)]; o = np.zeros(at[-1], np.uint8)
    for k in range(5): q = np.flatnonzero(n > k); o[at[q] + k] = (v[q] >> 7 * k & 127) | np.where(n[q] > k + 1, 128, 0)
    return o, at[:-1]
def far(built):
    o = {}
    for (a, b), v in built.items(): o.setdefault((a // SIDE, b // SIDE), bytearray(SIDE * SIDE))[b % SIDE * SIDE + a % SIDE] = v
    return {(FAR, x, y): cells.pack(b) for (x, y), b in o.items()}

def trees_of(bx, by, k, m, houses, roads, green, counted, fx, fy):
    """Trees stand only where the satellite shows green (tools/land/sky keeps that picture, LAND_GREEN), never in a house or on a road. Those somebody has counted stand where they stand.
    Close to houses and in woods as many as the green allows, out in the fields a few. A field of 400 metres never gets more than a phone can draw."""
    rng = np.random.default_rng(bx * 4096 + by); F = k * N; out = [(x, y) for x, y in counted if bx * k <= x < (bx + 1) * k and by * k <= y < (by + 1) * k]; f = os.path.join(os.environ.get('LAND_GREEN', ''), f'green-{bx}-{by}.png')
    near = np.zeros((F, F), np.float32); np.add.at(near, (fy, fx), 1); near = sum(np.roll(near, (a, b), (0, 1)) for a in (-1, 0, 1) for b in (-1, 0, 1)); cand = np.array(out).reshape(-1, 2); sure = len(cand)
    if os.path.exists(f):
        from PIL import Image
        Image.MAX_IMAGE_PIXELS = None; V = np.asarray(Image.open(f)); S = V.shape[0]; n = int((k * m) ** 2 / 240); p = rng.random((n, 2)); v = V[(p[:, 1] * S).astype(int), (p[:, 0] * S).astype(int)] / 255.; near_ = near[(p[:, 1] * F).astype(int), (p[:, 0] * F).astype(int)]; keep = (v > .34) & (rng.random(n) < np.clip((v - .30) * 1.15, 0, .42)); lone = (near_ < 12) & keep; w = np.zeros(n, bool); xy = p * k + [bx * k, by * k]
        if green and lone.any(): i = np.flatnonzero(lone); w[i[np.unique(shapely.STRtree(np.array([q for q, _ in green])).query(shapely.points(xy[i]), predicate='intersects')[0])]] = True
        cand = np.concatenate([cand, xy[keep & (~lone | w | (rng.random(n) < .05))]])
    if not len(cand): return []
    pts = shapely.points(cand); free = np.ones(len(cand), bool)
    if len(houses): free[np.unique(shapely.STRtree(houses).query(pts, predicate='dwithin', distance=1.6 / m)[0])] = False
    if roads:
        i, j = shapely.STRtree(np.array([r[0] for r in roads])).query(pts, predicate='dwithin', distance=8.5 / m); wd = np.array([dict(r[2])['w'] / 2 + 1.2 for r in roads])[j]; hit = shapely.distance(pts[i], np.array([r[0] for r in roads])[j]) * m < wd; free[i[hit]] = False
    cand = cand[free]; first = np.arange(len(free))[free] < sure; q = np.column_stack((np.floor(cand * m / 4.5), first)).astype(np.int64); _, one = np.unique(q[:, :2], axis=0, return_index=True); cand = cand[one]; fld = (np.floor(cand[:, 0] * N) * 1e7 + np.floor(cand[:, 1] * N)).astype(np.int64); order = np.lexsort((rng.random(len(cand)), fld)); fld = fld[order]; start = np.r_[True, fld[1:] != fld[:-1]]; rank = np.arange(len(fld)) - np.maximum.accumulate(np.where(start, np.arange(len(fld)), 0)); cand = cand[order][rank < MOST]
    return [(x, y, z) for (x, y), z in zip(cand.tolist(), rng.uniform(.55, 1.35, len(cand)))]

def block(job):
    """All pieces of one block: ({piece: bytes} for the streets, {piece: bytes} for the houses, how closely each field is built)."""
    bx, by, want, za = job; k = 1 << Z - BLOCK; w, n = deg(bx, by, BLOCK); e, s = deg(bx + 1, by + 1, BLOCK); pad = .004; box = (w - pad, s - pad, e + pad, n + pad); m = cells.side(int((by + .5) * k)); t0 = time.time(); note = {}
    def rows(kind, cols): t = [x for x in read.rows(kind, box, cols) if x.num_rows]; return pa.concat_tables(t, promote_options='default') if t else None
    WI = WIDE_ZA if za else WIDE; roads = []; main = []
    t = rows('transportation/type=segment', ['geometry', 'subtype', 'class', 'subclass', 'names', 'road_flags', 'road_surface'])
    if t is not None:
        t = t.filter(pc.equal(t['subtype'], 'road')); g = grid(shapely.from_wkb(t['geometry'].to_numpy(zero_copy_only=False)), Z)
        for l, c, sc, nm, fl, su in zip(g, *(t[q].to_pylist() for q in ('class', 'subclass', 'names', 'road_flags', 'road_surface'))):
            fl = {x for q in fl or [] for x in q['values'] or []}
            if c not in WI or fl & {'is_tunnel', 'is_under_construction', 'is_abandoned', 'is_covered', 'is_indoor'} or sc in ('sidewalk', 'crosswalk', 'parking_aisle', 'cycle_crossing'): continue
            nn, u = named(nm); wd = WI[c] * (.62 if 'is_link' in fl or sc == 'link' else 1) * (.7 if sc in ('driveway', 'alley') else 1); su = (su or [{}])[0].get('value'); tar = za and (su in ('paved', 'metal') if su else c not in ('track', 'path', 'footway', 'bridleway', 'unclassified'))
            roads.append((l, c, (('c', c), ('w', round(wd, 1)), *([('n', nn)] if nn else []), *([('u', u)] if u else []), *([('b', 1)] if 'is_bridge' in fl else []), *([('t', 1)] if tar else []))))
            if c in ('trunk', 'primary', 'secondary', 'tertiary') or 'Bazaar' in nn: main.append(l)
    note['roads'] = len(roads); note['s roads'] = round(time.time() - t0, 1)
    areas = []; trees = []
    t = rows('base/type=water', ['geometry', 'subtype', 'class', 'is_intermittent'])
    if t is not None:
        g = grid(shapely.from_wkb(t['geometry'].to_numpy(zero_copy_only=False)), Z)
        for q, st, c, dry in zip(g, *(t[x].to_pylist() for x in ('subtype', 'class', 'is_intermittent'))):
            if st in ('ocean', 'physical') or c in ('swimming_pool', 'fairway'): continue
            if q.geom_type.endswith('Polygon'): areas.append((q, 'bed' if dry else 'water'))
            elif q.geom_type.endswith('LineString') and not dry and c in ('river', 'canal', 'stream', 'drain', 'ditch'): areas.append((q, 'line'))
    for kind in ('base/type=land_use', 'base/type=land'):
        t = rows(kind, ['geometry', 'class'])
        if t is None: continue
        t = t.filter(pc.is_in(t['class'], pa.array([*KINDS, 'tree', 'tree_row']))); g = grid(shapely.from_wkb(t['geometry'].to_numpy(zero_copy_only=False)), Z)
        for q, c in zip(g, t['class'].to_pylist()):
            if c == 'tree' and q.geom_type == 'Point': trees.append((q.x, q.y))
            elif c == 'tree_row' and q.geom_type == 'LineString': trees += [(p.x, p.y) for p in shapely.line_interpolate_point(q, np.arange(0, q.length, 8 / m))]
            elif c in KINDS and q.geom_type.endswith('Polygon'): areas.append((q, KINDS[c]))
    note['areas'] = len(areas); note['s areas'] = round(time.time() - t0, 1)
    pts = []; names = []
    t = rows('places/type=place', ['geometry', 'names', 'basic_category', 'confidence'])
    if t is not None:
        t = t.filter(pc.equal(t['basic_category'], 'muslim_place_of_worship')); g = grid(shapely.from_wkb(t['geometry'].to_numpy(zero_copy_only=False)), Z)
        for q, nm, cf in zip(g, t['names'].to_pylist(), t['confidence'].to_pylist()):
            if (cf or 0) < .6: continue
            pts.append(q); nn, u = named(nm)
            if (nn or u) and (cf or 0) >= .75: names.append((q, 'masjid', nn, u))
    t = rows('divisions/type=division', ['geometry', 'names', 'subtype'])
    if t is not None:
        t = t.filter(pc.is_in(t['subtype'], pa.array(['neighborhood', 'microhood', 'macrohood']))); g = grid(shapely.from_wkb(t['geometry'].to_numpy(zero_copy_only=False)), Z)
        for q, nm in zip(g, t['names'].to_pylist()):
            nn, u = named(nm)
            if nn or u: names.append((q, 'area', nn, u))
    # ---- houses ----
    H, built = {}, {}; t = rows('buildings/type=building', ['id', 'geometry', 'height', 'num_floors', 'class', 'subtype', 'sources', 'roof_shape', 'names', 'is_underground'])
    if t is not None:
        g = shapely.from_wkb(t['geometry'].to_numpy(zero_copy_only=False)); one = shapely.get_num_geometries(g) > 1
        if one.any():
            for i in np.flatnonzero(one): ps = shapely.get_parts(g[i]); g[i] = ps[int(np.argmax(shapely.area(ps)))]
        src = t['sources'].combine_chunks(); off = src.offsets.to_numpy(); f = src.values; ds = f.field('dataset').to_numpy(zero_copy_only=False)[off[:-1]]; cf = f.field('confidence').to_numpy(zero_copy_only=False)[off[:-1]].astype(float)
        g = grid(g, Z); g = shapely.simplify(g, .35 / m, preserve_topology=False)
        g[shapely.is_empty(g)] = shapely.Point(-1e9, -1e9)      # a house so small that nothing of it is left: it lies nowhere, and falls out below
        ar = shapely.area(g) * m * m; ce = shapely.centroid(g); cx, cy = shapely.get_x(ce), shapely.get_y(ce)
        ok = (shapely.get_type_id(g) == 3) & (ar >= 9) & ~((ds == 'Google Open Buildings') & (cf < .7)) & (cx >= bx * k) & (cx < (bx + 1) * k) & (cy >= by * k) & (cy < (by + 1) * k)
        und = t['is_underground'].to_numpy(zero_copy_only=False); ok &= np.array([x is not True for x in und]); i = np.flatnonzero(ok); g, ar, cx, cy, ds = g[i], ar[i], cx[i], cy[i], ds[i]; ce = ce[i]; col = lambda c: np.array(t[c].take(pa.array(i)).to_pylist(), dtype=object)
        cl, sb, rf = col('class'), col('subtype'), col('roof_shape'); hk = np.array([x if x else np.nan for x in col('height')], float); fl = np.array([x if x else np.nan for x in col('num_floors')], float); r = np.array([zlib.crc32(x.encode()) % 1000 / 1000 for x in t['id'].take(pa.array(i)).to_pylist()]) if len(i) else np.zeros(0)
        _, s_, ix = shares(np.floor(cx * N), np.floor(cy * N), ar) if len(i) else (0, np.zeros(1), np.zeros(0, int)); close = np.clip((s_ / (m / N) ** 2)[ix], 0, 1); mos = np.isin(cl, ['mosque'])
        if len(pts) and len(i):
            a, b = shapely.STRtree(g).query_nearest(np.array(pts), max_distance=25 / m, all_matches=False); mos[b] = True
        d = np.full(len(i), 1e9)
        if main and len(i): (a, _), q = shapely.STRtree(main).query_nearest(g, max_distance=40 / m, return_distance=True, all_matches=False); d[a] = q * m
        cen = np.clip((close - .22) / .3, 0, 1); shops = np.isin(cl, ['retail', 'commercial', 'supermarket', 'kiosk', 'shop'])
        if za:
            lv = np.where(ar < 400, np.where((ar > 130) & (r > .86), 2, 1), np.where(cen > .5, np.clip(np.round(1.6 + r * 2.6), 1, 4), np.where(ar > 900, 2, 1))).astype(float); h = lv * 2.8 + np.where(ar > 900, 1.2, 0); shop = shops | (d < 14) & (cen > .5) & (ar > 120)
        else:
            lv = .80 + .75 * cen + np.where(d < 14, 1., np.where(d < 40, .3, 0)) + np.where(ar > 220, .5, 0) - np.where(ar < 28, .7, 0); lv = np.clip(np.round(lv + (r - .5) * 1.5), 1, 4); lv = np.where(np.isin(cl, ['commercial', 'apartments']), np.maximum(lv, 3), lv); h = lv * 3. + .4; shop = shops | (d < 11) & (close > .08)
        h = np.where(np.isnan(fl), h, np.minimum(fl, 60) * 3. + .4); h = np.where(np.isnan(hk), h, np.clip(hk, 2, 250)); h = np.where(mos & np.isnan(hk), 6.5, h)
        pit = np.isin(rf, ['gabled', 'hipped', 'half_hipped', 'gambrel', 'mansard', 'pyramidal', 'skillion', 'saltbox']) | (za & (ar < 400) & (ar >= 34) & (close < .55) & np.isin(rf, [None]) & ~shop); pit &= ~mos & (ar < 900); pit |= mos & np.isin(rf, ['dome', 'onion'])
        kind = shop * SHOP + mos * MASJID + (ds != 'OpenStreetMap') * READ + pit * PITCHED; note['houses'] = len(i); note['heights known'] = int((~np.isnan(hk) | ~np.isnan(fl)).sum()); note['masajid'] = int(mos.sum())
        for q, x in zip(ce[mos], col('names')[mos]):
            nn, u = named(x)
            if nn or u: names.append((q, 'masjid', nn, u))
        tl = trees_of(bx, by, k, m, g, roads, [(q, c) for q, c in areas if c in ('wood', 'orchard', 'park')], trees, np.floor(cx * N).astype(int) - bx * k * N, np.floor(cy * N).astype(int) - by * k * N)
        H, built = write_houses(g, cx, cy, h, kind, tl); note['trees'] = len(tl)
    note['s houses'] = round(time.time() - t0, 1)
    # ---- streets, fields and names ----
    V = {}; seen = []; keep = []
    for q, c, nn, u in names:
        if any(c == c2 and (nn == n2 or abs(q.x - x2) + abs(q.y - y2) < 25 / m) and abs(q.x - x2) + abs(q.y - y2) < 260 / m for x2, y2, c2, n2 in seen[-400:]): continue
        seen.append((q.x, q.y, c, nn)); keep.append((q, c, nn, u))
    for z in (12, 13, 14):
        f = 1 / (1 << Z - z); rl = [r for r in roads if z == 14 or r[1] in FROM[z]]; rg = scale(np.array([r[0] for r in rl]), f) if rl else np.zeros(0, object); al = [a for a in areas if z == 14 or a[0].geom_type.endswith('LineString') and z == 13 or a[0].area * m * m > (3000 if z == 13 else 12000)]; ag = scale(np.array([a[0] for a in al]), f) if al else np.zeros(0, object)
        if len(ag): ag = shapely.simplify(ag, (1 if z == 14 else 2) / EXTENT)
        rt, at = shapely.STRtree(rg), shapely.STRtree(ag); q = 1 << z - BLOCK; pd = 80 / EXTENT; rk = [r[2] for r in rl]
        for tx in range(bx * q, bx * q + q):
            for ty in range(by * q, by * q + q):
                if z == 14 and (tx, ty) not in want: continue
                b = shapely.box(tx - pd, ty - pd, tx + 1 + pd, ty + 1 + pd); lay = {}; sh = lambda c: [(round((x - tx) * EXTENT), round((y - ty) * EXTENT)) for x, y in c]; i = at.query(b)
                if len(i):
                    cut = shapely.clip_by_rect(ag[i], tx - pd, ty - pd, tx + 1 + pd, ty + 1 + pd); by_ = {}
                    for x, j in zip(cut, i):
                        if not x.is_empty: by_.setdefault(al[j][1], []).append(x)
                    for c in ORDER:
                        if c not in by_: continue
                        if c == 'line': ps = [p for x in by_[c] for p in shapely.get_parts(x) if p.geom_type == 'LineString']; lay.setdefault('area', []).append((2, [sh(p.coords) for p in ps], {'k': c})) if ps else None; continue
                        try: u = shapely.union_all(shapely.make_valid(np.array(by_[c])), grid_size=.5 / EXTENT)
                        except shapely.GEOSException: u = shapely.geometrycollections(by_[c])
                        ps = [p for x in shapely.get_parts(u) for p in ([x] if x.geom_type == 'Polygon' else shapely.get_parts(x) if x.geom_type == 'MultiPolygon' else [])]; rs = []
                        for p in ps:
                            if p.area * EXTENT * EXTENT > 12: rs.append(sh(p.exterior.coords)); rs += [('hole', sh(o.coords)) for o in p.interiors if shapely.Polygon(o).area * EXTENT * EXTENT > 12]
                        if rs: lay.setdefault('area', []).append((3, rs, {'k': c}))
                i = rt.query(b)
                if len(i):
                    cut = shapely.clip_by_rect(rg[i], tx - pd, ty - pd, tx + 1 + pd, ty + 1 + pd); by_ = {}
                    for x, j in zip(cut, i):
                        if not x.is_empty: by_.setdefault(rk[j], []).extend(p for p in shapely.get_parts(x) if p.geom_type == 'LineString')
                    for key, l in by_.items():
                        if not l: continue
                        x = shapely.line_merge(shapely.multilinestrings(l)) if len(l) > 1 else l[0]; x = shapely.simplify(x, (.7 if z == 14 else 1.6) / EXTENT); p = dict(key); p = p if z == 14 else {k_: v_ for k_, v_ in p.items() if k_ in ('c', 'w', 't')}
                        lay.setdefault('road', []).append((2, [sh(y.coords) for y in shapely.get_parts(x)], p))
                if z == 14:
                    for x, c, nn, u in keep:
                        if tx <= x.x < tx + 1 and ty <= x.y < ty + 1: lay.setdefault('name', []).append((1, [[(round((x.x - tx) * EXTENT), round((x.y - ty) * EXTENT))]], {'k': c, **({'n': nn} if nn else {}), **({'u': u} if u else {})}))
                if lay and (p := cells.tile(lay)): V[z, tx, ty] = p
    H = {q: v for q, v in H.items() if (q[1], q[2]) in want}; note['s'] = round(time.time() - t0, 1); return V, H, built, note

def shape(who):
    """The land of one province."""
    c = os.path.join(read.CACHE, f'{read.RELEASE}-shape-{who}.wkb')
    if os.path.exists(c): return shapely.from_wkb(open(c, 'rb').read())
    for t in read.rows('divisions/type=division_area', {'PK': (60.8, 23.5, 78, 37.2), 'BD': (87.9, 20.4, 92.8, 26.8), 'ZA': (16.3, -35, 33, -22)}[who[:2]], ['subtype', 'region', 'class', 'geometry']):
        t = t.filter(pc.and_(pc.equal(t['region'], who), pc.and_(pc.equal(t['subtype'], 'region'), pc.equal(t['class'], 'land'))))
        if t.num_rows: b = t['geometry'][0].as_py(); open(c, 'wb').write(b); return shapely.from_wkb(b)
    raise SystemExit(f'no such province: {who}')

def main():
    who, out = sys.argv[1:3]; t0 = time.time(); os.makedirs(out, exist_ok=True)
    if len(sys.argv) > 3: box = [float(v) for v in sys.argv[3].split(',')]; land = shapely.box(*box); za = box[1] < 0
    else: land = shape(PROVINCES[who]); za = PROVINCES[who].startswith('ZA'); land = shapely.intersection(land, shapely.box(16, -35.2, 33.2, -21)) if za else land
    g = grid(shapely.buffer(shapely.simplify(land, .003), .004), Z); shapely.prepare(g); x0, y0, x1, y1 = (int(v) for v in g.bounds); X, Y = np.meshgrid(np.arange(x0, x1 + 1), np.arange(y0, y1 + 1)); hit = shapely.intersects(g, shapely.box(X.ravel(), Y.ravel(), X.ravel() + 1, Y.ravel() + 1)); want = {(int(a), int(b)) for a, b in zip(X.ravel()[hit], Y.ravel()[hit])}
    k = 1 << Z - BLOCK; jobs = {}
    for a, b in want: jobs.setdefault((a // k, b // k), set()).add((a, b))
    for kind in ('transportation/type=segment', 'base/type=water', 'base/type=land_use', 'base/type=land', 'places/type=place', 'divisions/type=division', 'buildings/type=building'): read.groups(kind)
    print(who, len(want), 'pieces in', len(jobs), 'blocks,', round(time.time() - t0), 's', flush=True); V, H, built, all_ = {}, {}, {}, {}
    with multiprocessing.get_context('forkserver').Pool(int(os.environ.get('JOBS', os.cpu_count() or 2)), maxtasksperchild=4) as pool:
        for i, (v, h, b, note) in enumerate(pool.imap_unordered(block, [(a, b, w, za) for (a, b), w in sorted(jobs.items(), key=lambda j: -len(j[1]))])):
            V.update(v); H.update(h); built.update(b); print(i + 1, note, round(time.time() - t0), 's', flush=True)
            for n, c in note.items():
                if not n.startswith('s'): all_[n] = all_.get(n, 0) + c
    H.update(far(built)); w, s, e, n = land.bounds; meta = {'name': who, 'attribution': '© OpenStreetMap contributors, Overture Maps Foundation', 'license': 'ODbL-1.0', 'release': read.RELEASE}; sizes = {}
    for f, t, kind in (('v', V, 'mvt'), ('h', H, 'own')):
        if t: sizes[f] = pmtiles.write(f'{out}/{who}-{f}.pmtiles', t, kind, meta, (w, s, e, n), packed=True)
    print(who, all_, {f: f'{a} pieces {b / 1e6:.1f} MB' for f, (a, b) in sizes.items()}, round(time.time() - t0), 's')
if __name__ == '__main__': main()
