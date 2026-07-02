#!/usr/bin/env python3
"""Decode countries-110m topojson, project with Natural Earth I, emit SVG paths keyed by ISO2."""
# NOTE: paths below were parameterized for the public repo. Recreate the inputs:
#   data/    -> the AEI v3 raw CSVs (aei_raw_claude_ai_*.csv, aei_raw_1p_api_*.csv)
#   ext/     -> external downloads (see README "Rebuilding" for the exact curl commands)
#   out/     -> outputs (dash_data.json, map_paths.json)

import json, math

EXT = './ext'
OUT = './out/map_paths.json'

w = json.load(open(f'{EXT}/world110m.json'))
tf = w['transform']; sx, sy = tf['scale']; tx, ty = tf['translate']

# decode arcs (delta-encoded, quantized)
arcs = []
for arc in w['arcs']:
    pts, x, y = [], 0, 0
    for dx, dy in arc:
        x += dx; y += dy
        pts.append((x * sx + tx, y * sy + ty))
    arcs.append(pts)

def ring_coords(arc_idxs):
    out = []
    for i in arc_idxs:
        pts = arcs[~i][::-1] if i < 0 else arcs[i]
        if out and out[-1] == pts[0]:
            out.extend(pts[1:])
        else:
            out.extend(pts)
    return out

# ISO numeric -> alpha2 via GeoNames
num2a2 = {}
for line in open(f'{EXT}/countryInfo.txt', encoding='utf-8'):
    if line.startswith('#') or not line.strip(): continue
    p = line.split('\t')
    if len(p) > 4 and p[2].strip().isdigit():
        num2a2[p[2].strip().lstrip('0') or '0'] = p[0].strip()
# topojson quirks: Kosovo uses id "-99" in some builds; N. Cyprus etc. Somaliland -> SO? leave unmapped if absent
EXTRA = {'-99': None}

# Natural Earth I projection (d3-geo naturalEarth1Raw)
def ne1(lon, lat):
    lam, phi = math.radians(lon), math.radians(lat)
    p2 = phi * phi; p4 = p2 * p2
    x = lam * (0.8707 - 0.131979 * p2 + p4 * (-0.013791 + p4 * (0.003971 * p2 - 0.001529 * p4)))
    y = phi * (1.007226 + p2 * (0.015085 + p4 * (-0.044475 + 0.028874 * p2 - 0.005916 * p4)))
    return x, -y  # SVG y down

W = 960
raw = {}   # id -> list of rings (projected)
minx = miny = 1e9; maxx = maxy = -1e9
for g in w['objects']['countries']['geometries']:
    gid = str(g.get('id', ''))
    a2 = num2a2.get(gid.lstrip('0') or '0')
    name = g['properties']['name']
    if gid == '010':  # Antarctica: skip
        continue
    polys = g['arcs'] if g['type'] == 'MultiPolygon' else [g['arcs']]
    rings = []
    for poly in polys:
        for ring in poly:  # outer + holes; fill-rule evenodd handles holes
            pts = [ne1(lon, lat) for lon, lat in ring_coords(ring)]
            rings.append(pts)
            for x, y in pts:
                minx, maxx = min(minx, x), max(maxx, x)
                miny, maxy = min(miny, y), max(maxy, y)
    raw[gid] = dict(a2=a2, name=name, rings=rings)

scale = W / (maxx - minx)
H = (maxy - miny) * scale

def fmt(v): return f'{v:.1f}'.rstrip('0').rstrip('.')

paths = []
JUMP = W * 0.45  # antimeridian guard: a segment spanning ~half the canvas is a wrap-around, not a coastline
for gid, obj in raw.items():
    d = []
    for pts in obj['rings']:
        # scale + simplify: drop consecutive points < 0.8px apart; split on antimeridian jumps
        segs, cur, last = [], [], None
        for x, y in pts:
            X, Y = (x - minx) * scale, (y - miny) * scale
            if last is not None and abs(X - last[0]) > JUMP:
                if len(cur) >= 3: segs.append(cur)
                cur = []
                last = None
            if last is None or abs(X - last[0]) + abs(Y - last[1]) > 0.8:
                cur.append((X, Y)); last = (X, Y)
        if len(cur) >= 3: segs.append(cur)
        for spts in segs:
            d.append('M' + 'L'.join(f'{fmt(X)} {fmt(Y)}' for X, Y in spts) + 'Z')
    if d:
        paths.append(dict(id=obj['a2'], name=obj['name'], d=''.join(d)))

# Microstates / territories invisible at 110m: render as dots at approximate centroids
MICRO = {'AD':(42.5,1.5),'BB':(13.1,-59.6),'BH':(26.0,50.55),'BM':(32.3,-64.75),'CV':(15.1,-23.6),
 'CW':(12.2,-69.0),'DM':(15.4,-61.35),'GD':(12.1,-61.7),'GF':(4.0,-53.0),'GG':(49.45,-2.58),
 'GP':(16.25,-61.55),'GU':(13.45,144.79),'IM':(54.2,-4.5),'JE':(49.21,-2.13),'KY':(19.3,-81.25),
 'LC':(13.9,-61.0),'LI':(47.16,9.55),'MC':(43.73,7.42),'MQ':(14.65,-61.0),'MT':(35.9,14.4),
 'MU':(-20.3,57.55),'MV':(3.2,73.2),'PF':(-17.65,-149.4),'RE':(-21.1,55.5),'SC':(-4.65,55.45),
 'SG':(1.35,103.82),'SM':(43.94,12.46)}
NAMES = {'AD':'Andorra','BB':'Barbados','BH':'Bahrain','BM':'Bermuda','CV':'Cabo Verde','CW':'Curaçao',
 'DM':'Dominica','GD':'Grenada','GF':'French Guiana','GG':'Guernsey','GP':'Guadeloupe','GU':'Guam',
 'IM':'Isle of Man','JE':'Jersey','KY':'Cayman Islands','LC':'St. Lucia','LI':'Liechtenstein','MC':'Monaco',
 'MQ':'Martinique','MT':'Malta','MU':'Mauritius','MV':'Maldives','PF':'French Polynesia','RE':'Réunion',
 'SC':'Seychelles','SG':'Singapore','SM':'San Marino'}
dots = []
for a2, (lat, lon) in MICRO.items():
    x, y = ne1(lon, lat)
    dots.append(dict(id=a2, name=NAMES[a2], x=round((x - minx) * scale, 1), y=round((y - miny) * scale, 1)))

json.dump(dict(w=W, h=round(H, 1), paths=paths, dots=dots), open(OUT, 'w'), separators=(',', ':'))
import os
print(f'{len(paths)} countries | {os.path.getsize(OUT)//1024} KB | viewBox 0 0 {W} {round(H,1)}')
mapped = {p['id'] for p in paths if p['id']}
data_ids = {c['id'] for c in json.load(open('./out/dash_data.json'))['countries']}
print('countries w/ data but not on map:', sorted(data_ids - mapped))
print('map shapes with no iso2:', [p['name'] for p in paths if not p['id']])
