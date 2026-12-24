"""Reads parts of the open map of the Overture Maps Foundation, straight out of its public store: only the row groups that touch a
box, and only the columns asked for. Needs pyarrow. Nothing is said to the store but which bytes are wanted."""
import functools, io, json, os, re, threading, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
import pyarrow.compute as pc, pyarrow.parquet as pq

STORE = 'https://overturemaps-us-west-2.s3.amazonaws.com/'
RELEASE = '2026-12-16.0'
CACHE = os.environ.get('LAND_CACHE', os.path.join(os.path.expanduser('~'), '.cache', 'land-streets'))


def get(url, at=None, n=None, tries=5):
    for i in range(tries):
        try:
            q = urllib.request.Request(url, headers={'User-Agent': 'land-streets', **({} if at is None else {'Range': f'bytes={at}-{at + n - 1}'})})
            with urllib.request.urlopen(q, timeout=120) as r: b = r.read()
            if n is not None and len(b) != n: raise IOError(f'{len(b)} of {n}')
            return b
        except Exception:
            if i == tries - 1: raise
            time.sleep(2 ** i)


class Far(io.RawIOBase):
    """A file that lies in the store. Reads are made a little larger than asked, so that many small ones become few."""
    def __init__(self, url, size, ahead=1 << 20): self.url, self.size, self.at, self.ahead, self.have = url, size, 0, ahead, (0, b''); self.lock = threading.Lock()
    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.at
    def seek(self, n, how=0): self.at = n if how == 0 else self.at + n if how == 1 else self.size + n; return self.at
    def read(self, n=-1):
        with self.lock:
            n = self.size - self.at if n is None or n < 0 else min(n, self.size - self.at)
            if n <= 0: return b''
            a, b = self.have
            if not (a <= self.at and self.at + n <= a + len(b)): a = self.at; b = get(self.url, a, min(max(n, self.ahead), self.size - a)); self.have = (a, b)
            r = b[self.at - a:self.at - a + n]; self.at += n; return r
    def readinto(self, b): r = self.read(len(b)); b[:len(r)] = r; return len(r)


def files(kind):
    """All files of one kind, for example buildings/type=building, with their sizes."""
    out = []; more = ''; theme, typ = kind.split('/')
    while True:
        t = get(f'{STORE}?list-type=2&prefix=release/{RELEASE}/theme={theme}/{typ}/&max-keys=1000{more}').decode()
        out += [(k, int(s)) for k, s in re.findall(r'<Key>([^<]+\.parquet)</Key>.*?<Size>(\d+)</Size>', t)]
        m = re.search(r'<NextContinuationToken>([^<]+)<', t)
        if not m: return out
        more = '&continuation-token=' + urllib.parse.quote(m[1], safe='')


def groups(kind):
    """Where every row group lies on the earth: [file, size, group, rows, west, south, east, north]. Read once and kept."""
    os.makedirs(CACHE, exist_ok=True); c = os.path.join(CACHE, f"{RELEASE}-{kind.replace('/', '-').replace('=', '-')}.json")
    if os.path.exists(c): return json.load(open(c))
    def one(f):
        k, size = f; m = pq.ParquetFile(Far(STORE + k, size, 4 << 20)).metadata; names = {m.row_group(0).column(i).path_in_schema: i for i in range(m.num_columns)}; o = []
        for g in range(m.num_row_groups):
            r = m.row_group(g); s = lambda n: r.column(names[n]).statistics; o.append([k, size, g, r.num_rows, s('bbox.xmin').min, s('bbox.ymin').min, s('bbox.xmax').max, s('bbox.ymax').max])
        return o
    with ThreadPoolExecutor(16) as ex: l = [x for o in ex.map(one, files(kind)) for x in o]
    json.dump(l, open(c + '.new', 'w')); os.replace(c + '.new', c); return l


@functools.lru_cache(24)
def foot(k, size):
    """What stands at the end of a file: where every column of every row group lies. Kept on the disk, since it is asked for again and again."""
    c = os.path.join(CACHE, 'foot', RELEASE + '-' + os.path.basename(os.path.dirname(k)) + '-' + os.path.basename(k)[:10] + '-' + str(size))
    if not os.path.exists(c):
        end = get(STORE + k, size - 8, 8); n = int.from_bytes(end[:4], 'little') + 8; b = get(STORE + k, size - n, n)
        os.makedirs(os.path.dirname(c), exist_ok=True); t = f'{c}.{os.getpid()}.{threading.get_ident()}'; open(t, 'wb').write(b); os.replace(t, c)
    b = open(c, 'rb').read(); return pq.read_metadata(io.BytesIO(b'PAR1' + b))


class Pieces(io.RawIOBase):
    """A file of which only some pieces have been fetched, all of them beforehand."""
    def __init__(self, size, have): self.size, self.have, self.at = size, have, 0
    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.at
    def seek(self, n, how=0): self.at = n if how == 0 else self.at + n if how == 1 else self.size + n; return self.at
    def read(self, n=-1):
        for a, b in self.have:
            if a <= self.at and self.at + n <= a + len(b): r = b[self.at - a:self.at - a + n]; self.at += n; return r
        raise IOError(f'not fetched: {self.at} {n}')
    def readinto(self, b): r = self.read(len(b)); b[:len(r)] = r; return len(r)


def rows(kind, box, columns, workers=12):
    """Every thing whose own box touches [box], a table for each row group, as they come."""
    w, s, e, n = box; want = [g for g in groups(kind) if g[4] <= e and g[6] >= w and g[5] <= n and g[7] >= s]; tops = {*columns, 'bbox'}
    if not want: return
    def one(g):
        m = foot(g[0], g[1]); r = m.row_group(g[2]); l = []
        for i in range(m.num_columns):
            c = r.column(i)
            if c.path_in_schema.split('.')[0] in tops: a = c.dictionary_page_offset if c.has_dictionary_page and c.dictionary_page_offset else c.data_page_offset; l.append((a, a + c.total_compressed_size))
        near = []
        for a, b in sorted(l):                       # what lies close together is fetched in one go, but never more than 8 MB
            if near and a - near[-1][1] < 1 << 17 and b - near[-1][0] < 1 << 23: near[-1][1] = max(b, near[-1][1])
            else: near.append([a, b])
        have = list(fetch.map(lambda q: (q[0], get(STORE + g[0], q[0], q[1] - q[0])), near))
        t = pq.ParquetFile(Pieces(g[1], have), metadata=m, pre_buffer=False).read_row_group(g[2], columns=[*columns, 'bbox'], use_threads=False)
        b = t.column('bbox'); f = lambda k: pc.struct_field(b, k)
        return t.filter(pc.and_(pc.and_(pc.less_equal(f('xmin'), e), pc.greater_equal(f('xmax'), w)), pc.and_(pc.less_equal(f('ymin'), n), pc.greater_equal(f('ymax'), s)))).drop(['bbox'])
    with ThreadPoolExecutor(workers) as ex, ThreadPoolExecutor(workers * 2) as fetch: yield from ex.map(one, want)
