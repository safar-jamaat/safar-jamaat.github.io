"""Writes maps.json, the list the app reads before it offers a closer map, for a folder of finished maps.

  python3 -I tools/land/list.py <folder>

In the folder lie, for every province named here, <id>-s.pmtiles (seen from above), <id>-d.pmtiles (heights), <id>-n.pmtiles (lights)
where there are any, <id>-v.pmtiles (streets, fields and names), <id>-h.pmtiles (houses and trees) and always <id>-licence.txt. All of them, with maps.json, go into one release
of the public place with the tag "maps". A province that is not in the folder is simply not offered. Nothing else may lie there:
no route, no plan, no name of anybody.
"""
import hashlib, json, os, re, sys

LANDS = {'PK': ['Punjab', 'Sindh', 'Balochistan', 'Khyber Pakhtunkhwa', 'Islamabad', 'Gilgit-Baltistan', 'Azad Kashmir'],
         'BD': ['Dhaka', 'Chattogram', 'Sylhet', 'Khulna', 'Rajshahi', 'Rangpur', 'Mymensingh', 'Barishal'],
         'ZA': ['Gauteng', 'Limpopo', 'Mpumalanga', 'KwaZulu-Natal', 'Free State', 'North West', 'Northern Cape', 'Western Cape', 'Eastern Cape']}
MOST = 2 << 30  # what one file of a release may hold


def ident(name): return name.lower().replace(' ', '-')


def sha(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while b := f.read(1 << 20): h.update(b)
    return h.hexdigest()


def make(folder):
    left = {f for f in os.listdir(folder) if f != 'maps.json'}; out = []
    for land, names in LANDS.items():
        for n in names:
            i = ident(n); mine = sorted(f for f in left if re.fullmatch(re.escape(i) + r'-([sdnvh]\.pmtiles|licence\.txt)', f))
            if not mine: continue
            if i + '-licence.txt' not in mine or len(mine) < 2: sys.exit(f'{n}: a map and its licence belong together, here is only {mine}')
            for f in mine:
                size = os.path.getsize(os.path.join(folder, f))
                if not 0 < size < MOST: sys.exit(f'{f}: {size} bytes, it has to be under 2 GB')
                if f.endswith('.pmtiles'):
                    with open(os.path.join(folder, f), 'rb') as x:
                        if x.read(8) != b'PMTiles\x03': sys.exit(f'{f}: this is no map')
            left -= set(mine); out.append({'id': i, 'name': n, 'country': land, 'files': [{'file': f, 'size': os.path.getsize(os.path.join(folder, f)), 'sha256': sha(os.path.join(folder, f))} for f in mine]})
    if left: sys.exit(f'these belong to no province and may not go out: {sorted(left)}')
    if not out: sys.exit('there is no map in it')
    with open(os.path.join(folder, 'maps.json'), 'w') as f: json.dump({'maps': out}, f, indent=1)
    return out


if __name__ == '__main__':
    for p in make(sys.argv[1]): print(f"{p['name']}: {len(p['files'])} files, {sum(f['size'] for f in p['files']) / 1e6:.0f} MB")
