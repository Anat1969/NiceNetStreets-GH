"""בנאי הפאזל: מרבעים ורחובות לקבצי הדפסה, לתבניות SVG ולנתוני הדף.

הרעיון: הרחובות הראשיים הם קווי החיתוך של הפאזל, והם גם השלד שבמגש.
הרחובות הפנימיים חרוטים בכל חלק כתבנית נגטיבית.
הרצה: python3 src/build.py
"""
import hashlib
import json
import math
import shutil
import zipfile
from pathlib import Path

import numpy as np
import trimesh
from matplotlib.font_manager import FontProperties
from matplotlib.textpath import TextPath
from shapely import affinity
from shapely.geometry import MultiPolygon, Polygon, box
from shapely.ops import unary_union

import quarters as Q

ROOT = Q.ROOT
OUT = ROOT / 'models'
SITE = ROOT / 'site'

THICK = 2.0        # עובי החלק במ"מ
FLOOR = 0.8        # רצפה מלאה מתחת לחריטה
LABEL_DEPTH = 0.4  # חריטת השם בגב החלק
TRAY_BASE = 1.0
CLEAR = 0.2        # מרווח בין חלק לצלע המגש, לכל צד
BED = 256.0
BASE_COLOR = '#14213D'   # כחול נייבי: הרצפה, הרחובות והמגש
TOP_COLOR = '#FFFFFF'    # לבן: הבלוקים המובלטים

PRESETS = {
    # שם: (קנה מידה, תיאור)
    'plate': (None, 'כל הפאזל על משטח אחד'),
    'large': (15000, 'פאזל גדול, קריא יותר'),
}
# רוחב אמיתי במטרים ורוחב מינימלי להדפסה במ"מ
W_ART = (36, 1.4)
W_COL = (20, 0.8)
W_LOC = (12, 0.5)


def polys(g):
    if g.is_empty:
        return []
    if g.geom_type == 'Polygon':
        return [g]
    return [p for p in getattr(g, 'geoms', []) if p.geom_type == 'Polygon' and not p.is_empty]


def clean(g, min_w=0.4, min_area=0.8):
    g = g.buffer(-min_w / 2).buffer(min_w / 2).simplify(0.03)
    return [p for p in polys(g) if p.area > min_area]


def extrude(parts, z0, z1):
    meshes = []
    for p in parts:
        try:
            m = trimesh.creation.extrude_polygon(p, z1 - z0)
        except Exception:
            continue
        m.apply_translation([0, 0, z0])
        meshes.append(m)
    return trimesh.util.concatenate(meshes) if meshes else None


def label_geom(text, height):
    """מתאר האותיות כפוליגון, בכתיבה מימין לשמאל."""
    tp = TextPath((0, 0), text[::-1], size=height, prop=FontProperties(family='DejaVu Sans', weight='bold'))
    rings = [Polygon(r) for r in tp.to_polygons() if len(r) >= 4]
    rings = [r.buffer(0) for r in rings if r.area > 0]
    g = Polygon()
    for r in sorted(rings, key=lambda r: -r.area):
        g = g.symmetric_difference(r)
    return g


def short(name):
    return name.replace('רובע ', '') if Q.is_lettered(name) else name.split(' ע"ש')[0]


def dna(ways, poly):
    """מדדי תבנית התנועה של רובע."""
    deg = {}
    length = 0.0
    uc = 0.0
    bins = np.zeros(18)
    inner = poly.buffer(-15)
    for w in ways:
        if w['hw'] not in Q.COLLECTOR | Q.LOCAL or not w['line'].intersects(poly):
            continue
        cs = list(w['line'].coords)
        for a, b in zip(cs[:-1], cs[1:]):
            mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            if not poly.contains(Q.Point(mid)):
                continue
            seg = math.hypot(b[0] - a[0], b[1] - a[1])
            length += seg
            if w.get('uc'):
                uc += seg
            ang = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 180
            bins[int(ang // 10) % 18] += seg
            for p in (a, b):
                k = (round(p[0], 1), round(p[1], 1))
                deg[k] = deg.get(k, 0) + 1
    ins = {k: v for k, v in deg.items() if inner.contains(Q.Point(k))}
    dead = sum(1 for v in ins.values() if v == 1)
    three = sum(1 for v in ins.values() if v == 3)
    four = sum(1 for v in ins.values() if v >= 4)
    p = bins / bins.sum() if bins.sum() else bins
    ent = float(-(p[p > 0] * np.log(p[p > 0])).sum() / math.log(18)) if bins.sum() else 0
    ha = poly.area / 1e4
    return {
        'area_ha': round(ha, 1),
        'street_km': round(length / 1000, 1),
        'uc_km': round(uc / 1000, 1),               # מתוכם רחובות בבנייה
        'density': round(length / ha, 0),            # מטר רחוב להקטר
        'junctions': three + four,
        'cross_share': round(four / max(1, three + four), 2),   # חלק הצמתים בארבע זרועות
        'dead_ends': dead,
        'dead_share': round(dead / max(1, dead + three + four), 2),
        'entropy': round(ent, 2),                    # 0 רשת ישרה, 1 כל הכיוונים
        'rose': [round(float(x), 3) for x in p],
    }


def geometry(ways, qs, scale_den):
    """כל הגאומטריה במילימטרים, במיקום האמיתי במפה."""
    s = 1000.0 / scale_den

    def w(spec):
        return max(spec[1], spec[0] * s)

    gap, wc, wl = w(W_ART), w(W_COL), w(W_LOC)
    allq = unary_union([q['poly'] for q in qs])
    minx, miny, maxx, maxy = allq.bounds
    cx, cy = (minx + maxx) / 2, (miny + maxy) / 2

    def mm(g):
        return affinity.scale(affinity.translate(g, -cx, -cy), s, s, origin=(0, 0))

    pieces = []
    for q in qs:
        poly = q['poly']
        body = mm(poly).buffer(-gap / 2).simplify(0.03)
        body = max(polys(body), key=lambda p: p.area)
        lines_c, lines_l = [], []
        for wy in ways:
            if not wy['line'].intersects(poly):
                continue
            if wy['hw'] in Q.LOCAL:
                lines_l.append(wy['line'])
            else:
                # גם רחוב ראשי שעובר בתוך הרובע ולא על גבולו נחרט
                lines_c.append(wy['line'])
        groove = unary_union(
            [mm(l).buffer(wc / 2, cap_style=1) for l in lines_c] +
            [mm(l).buffer(wl / 2, cap_style=1) for l in lines_l]).intersection(body)
        top = clean(body.difference(groove))
        groove = body.difference(unary_union(top)) if top else groove
        h = max(3.0, min(9.0, math.sqrt(body.area) * 0.22))
        lab = label_geom(short(q['name']), h)
        c = body.representative_point()
        lb = lab.bounds
        lab = affinity.translate(lab, c.x - (lb[0] + lb[2]) / 2, c.y - (lb[1] + lb[3]) / 2)
        if not lab.within(body.buffer(-0.8)):
            k = 0.6
            lab = affinity.scale(lab, k, k, origin=(c.x, c.y))
        # החריטה בגב: מראה אופקית סביב מרכז התווית, כדי שתיקרא נכון כשהופכים
        lab_back = affinity.scale(lab, -1, 1, origin=(c.x, c.y))
        if not lab_back.within(body.buffer(-0.6)):
            lab_back = Polygon()
        pieces.append({'name': q['name'], 'short': short(q['name']), 'body': body,
                       'top': top, 'groove': groove, 'label': lab, 'label_back': lab_back})

    bodies = unary_union([p['body'] for p in pieces])
    outline = unary_union([mm(q['poly']).buffer(gap / 2) for q in qs]).buffer(3).buffer(-3)
    tray_out = unary_union([Polygon(p.exterior) for p in polys(outline.buffer(3.0))]).simplify(0.05)
    ridges = clean(tray_out.difference(bodies.buffer(CLEAR)), min_w=0.6, min_area=1.0)
    return {'scale': scale_den, 'gap': gap, 'wc': wc, 'wl': wl, 'pieces': pieces,
            'tray_out': tray_out, 'ridges': ridges}


def fit_scale(qs):
    allq = unary_union([q['poly'] for q in qs])
    minx, miny, maxx, maxy = allq.bounds
    span = max(maxx - minx, maxy - miny)
    den = span * 1000 / (BED - 16)
    return int(math.ceil(den / 1000.0) * 1000)


def piece_meshes(p):
    base_parts = []
    if not p['label_back'].is_empty:
        base_parts.append(extrude(polys(p['body'].difference(p['label_back'])), 0, LABEL_DEPTH))
        base_parts.append(extrude([p['body']], LABEL_DEPTH, FLOOR))
    else:
        base_parts.append(extrude([p['body']], 0, FLOOR))
    base = trimesh.util.concatenate([m for m in base_parts if m is not None])
    top = extrude(p['top'], FLOOR, THICK)
    return base, top


ZDATE = (2026, 1, 1, 0, 0, 0)   # תאריך קבוע בתוך הקבצים, כדי שאותו תוכן ייתן אותה חתימה


def zadd(z, name, data, store=False):
    zi = zipfile.ZipInfo(name, date_time=ZDATE)
    zi.compress_type = zipfile.ZIP_STORED if store else zipfile.ZIP_DEFLATED
    zi.external_attr = 0o644 << 16
    z.writestr(zi, data)


def write_3mf(path, objects):
    """objects: רשימה של (שם, [(שם חלק, mesh), ...]). כל אובייקט נשמר עם חלקיו, לשני צבעים."""
    esc = lambda s: s.replace('&', '&amp;').replace('"', '&quot;').replace('<', '&lt;')
    res = [f'<basematerials id="1000"><base name="בסיס" displaycolor="{BASE_COLOR}"/>'
           f'<base name="הבלטה" displaycolor="{TOP_COLOR}"/></basematerials>']
    build, oid = [], 1
    for name, parts in objects:
        comp = []
        for pname, m in parts:
            mat = 1 if pname == 'רחובות' else 0
            if m is None:
                continue
            v = ''.join(f'<vertex x="{x:.3f}" y="{y:.3f}" z="{z:.3f}"/>' for x, y, z in m.vertices)
            # משולש עם שני קודקודים זהים פסול בפורמט
            t = ''.join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in m.faces
                        if a != b and b != c and a != c)
            res.append(f'<object id="{oid}" name="{esc(pname)}" type="model" pid="1000" pindex="{mat}"><mesh><vertices>{v}</vertices>'
                       f'<triangles>{t}</triangles></mesh></object>')
            comp.append(oid)
            oid += 1
        res.append(f'<object id="{oid}" name="{esc(name)}" type="model"><components>' +
                   ''.join(f'<component objectid="{c}"/>' for c in comp) + '</components></object>')
        build.append(f'<item objectid="{oid}"/>')
        oid += 1
    model = ('<?xml version="1.0" encoding="UTF-8"?>\n'
             '<model unit="millimeter" xml:lang="he" '
             'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
             '<resources>' + ''.join(res) + '</resources><build>' + ''.join(build) + '</build></model>')
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        zadd(z, '[Content_Types].xml',
                   '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        zadd(z, '_rels/.rels',
                   '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
        zadd(z, '3D/3dmodel.model', model)


def path_d(g, flip=True):
    d = []
    for p in polys(g) if not isinstance(g, list) else g:
        for ring in [p.exterior] + list(p.interiors):
            cs = [(x, -y if flip else y) for x, y in ring.coords]
            d.append('M' + ' '.join(f'{x:.2f},{y:.2f}' for x, y in cs) + 'Z')
    return ''.join(d)


def svg_piece(p, medallion=False):
    """תבנית לחיתוך לייזר: אדום לחיתוך, שחור לחריטה. המידות במ"מ."""
    body, groove = p['body'], p['groove']
    if medallion:
        c = body.centroid
        r = max(math.hypot(x - c.x, y - c.y) for x, y in body.exterior.coords)
        k = 36.0 / r
        body = affinity.scale(affinity.translate(body, -c.x, -c.y), k, k, origin=(0, 0))
        groove = affinity.scale(affinity.translate(groove, -c.x, -c.y), k, k, origin=(0, 0))
        return ('<svg xmlns="http://www.w3.org/2000/svg" width="80mm" height="80mm" viewBox="-40 -40 80 80">'
                '<circle r="39.5" fill="none" stroke="#e00" stroke-width="0.2"/>'
                f'<path d="{path_d(body)}" fill="none" stroke="#000" stroke-width="0.25"/>'
                f'<path d="{path_d(groove)}" fill="#000" fill-rule="evenodd"/></svg>')
    x0, y0, x1, y1 = body.bounds
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{x1-x0+2:.1f}mm" height="{y1-y0+2:.1f}mm" '
            f'viewBox="{x0-1:.2f} {-y1-1:.2f} {x1-x0+2:.2f} {y1-y0+2:.2f}">'
            f'<path d="{path_d(body)}" fill="none" stroke="#e00" stroke-width="0.2"/>'
            f'<path d="{path_d(groove)}" fill="#000" fill-rule="evenodd"/></svg>')


def slug(i):
    return f'q{i + 1:02d}'


def release():
    """חתימה לכל קובץ להורדה, ומזהה גרסה אחד לכולם. נכתב ל-site/manifest.json."""
    files = []
    for f in sorted(OUT.rglob('*')):
        if f.is_file():
            files.append({'path': 'models/' + f.relative_to(OUT).as_posix(), 'bytes': f.stat().st_size,
                          'sha256': hashlib.sha256(f.read_bytes()).hexdigest()})
    version = hashlib.sha256(''.join(x['sha256'] for x in files).encode()).hexdigest()[:8]
    mf = SITE / 'manifest.json'
    old = json.loads(mf.read_text(encoding='utf-8')) if mf.exists() else {}
    # התאריך מתחלף רק כשהתוכן מתחלף
    built = old.get('built') if old.get('version') == version else __import__('datetime').date.today().isoformat()
    rel = {'version': version, 'built': built, 'count': len(files)}
    mf.write_text(json.dumps({**rel, 'files': files}, ensure_ascii=False, indent=1), encoding='utf-8')
    return rel


def build():
    ways, city, coast, places = Q.load()
    qs = Q.derive(ways, city, coast, places)
    for d in (OUT, SITE / 'svg'):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
    presets = dict(PRESETS)
    presets['plate'] = (fit_scale(qs), presets['plate'][1])
    meta = {'presets': {}, 'quarters': [], 'colors': {'base': BASE_COLOR, 'top': TOP_COLOR}}
    sizes = {}
    for key, (den, desc) in presets.items():
        g = geometry(ways, qs, den)
        pdir = OUT / key
        pdir.mkdir()
        objs = []
        for i, p in enumerate(g['pieces']):
            base, top = piece_meshes(p)
            one = [(p['short'], [('רצפה', base), ('רחובות', top)])]
            # קובץ בודד ממורכז בראשית
            c = p['body'].centroid
            for _, parts in one:
                cp = [(n, m.copy().apply_translation([-c.x, -c.y, 0]) if m is not None else None) for n, m in parts]
            write_3mf(pdir / f'{slug(i)}.3mf', [(p['short'], cp)])
            objs += one
        # המגש, מחולק לאריחים אם הוא גדול מהמשטח
        x0, y0, x1, y1 = g['tray_out'].bounds
        nx, ny = math.ceil((x1 - x0) / (BED - 6)), math.ceil((y1 - y0) / (BED - 6))
        tiles = []
        for ix in range(nx):
            for iy in range(ny):
                cell = box(x0 + ix * (x1 - x0) / nx, y0 + iy * (y1 - y0) / ny,
                           x0 + (ix + 1) * (x1 - x0) / nx, y0 + (iy + 1) * (y1 - y0) / ny)
                b = extrude(polys(g['tray_out'].intersection(cell)), 0, TRAY_BASE)
                r = extrude([q for rr in g['ridges'] for q in polys(rr.intersection(cell))],
                            TRAY_BASE, TRAY_BASE + THICK)
                if b is not None:
                    tiles.append((f'מגש {len(tiles) + 1}', [('בסיס', b), ('שלד', r)]))  # שניהם בצבע הבסיס
        sizes[key] = [[round(p['body'].bounds[2] - p['body'].bounds[0]), round(p['body'].bounds[3] - p['body'].bounds[1])]
                      for p in g['pieces']]
        # קבצים מוכנים: הכול ממוקם על משטח ההדפסה, בלי סיבוב
        rdir = OUT / f'ready-1-{den}'
        rdir.mkdir()

        def moved(objects, d):
            return [(n, [(pn, m.copy().apply_translation(d) if m is not None else None) for pn, m in parts])
                    for n, parts in objects]
        margin = 5.0
        use = BED - 2 * margin
        pb = unary_union([p['body'] for p in g['pieces']]).bounds
        if pb[2] - pb[0] <= use and pb[3] - pb[1] <= use:
            # כל החלקים נכנסים במקומם במפה: משטח אחד
            sh = [BED / 2 - (pb[0] + pb[2]) / 2, BED / 2 - (pb[1] + pb[3]) / 2, 0]
            plates = [moved(objs, sh)]
        else:
            # אריזה בשורות, מהגבוה לנמוך, בלי סיבוב. כל חלק נכנס למקום הראשון שמתאים לו.
            order = sorted(range(len(objs)), key=lambda i: -(g['pieces'][i]['body'].bounds[3] - g['pieces'][i]['body'].bounds[1]))
            shelves = []   # לכל משטח: רשימת שורות [y, גובה, x הבא]
            placed = []
            for i in order:
                bb = g['pieces'][i]['body'].bounds
                w, h = bb[2] - bb[0], bb[3] - bb[1]
                spot = None
                for pi, rows in enumerate(shelves):
                    for r in rows:
                        if h <= r[1] and r[2] + w <= BED - margin:
                            spot = (pi, r)
                            break
                    if spot is None:
                        top = rows[-1][0] + rows[-1][1] + 3
                        if top + h <= BED - margin:
                            rows.append([top, h, margin])
                            spot = (pi, rows[-1])
                    if spot:
                        break
                if spot is None:
                    shelves.append([[margin, h, margin]])
                    spot = (len(shelves) - 1, shelves[-1][0])
                pi, r = spot
                placed.append((pi, i, [r[2] - bb[0], r[0] - bb[1], 0]))
                r[2] += w + 3
            plates = [[] for _ in shelves]
            for pi, i, d in placed:
                plates[pi] += moved([objs[i]], d)
        files = []
        for k, pl in enumerate(plates):
            # שם הקובץ אומר מה בתוכו: קנה מידה, חלקים או לוח, כמה רבעים, ואיזה משטח מתוך כמה
            fn = f'ashdod-{den}-pieces-' + (f'all-{len(pl)}' if len(plates) == 1 else f'{k + 1}of{len(plates)}-{len(pl)}q') + '.3mf'
            write_3mf(rdir / fn, pl)
            files.append({'f': fn, 'kind': 'pieces', 'n': len(pl), 'k': k + 1})
        for k, t in enumerate(tiles):
            m0 = t[1][0][1]
            c = (m0.bounds[0] + m0.bounds[1]) / 2
            fn = f'ashdod-{den}-board' + ('' if len(tiles) == 1 else f'-{k + 1}of{len(tiles)}') + '.3mf'
            write_3mf(rdir / fn, moved([t], [BED / 2 - c[0], BED / 2 - c[1], 0]))
            files.append({'f': fn, 'kind': 'tray', 'n': 1, 'k': k + 1})
        # ניסיון: רובע אחד ופינת המגש שלו, זה לצד זה
        ti = next(i for i, p in enumerate(g['pieces']) if p['name'] == "רובע ט'")
        bx = box(*g['pieces'][ti]['body'].buffer(4.5).bounds)
        tb = extrude(polys(g['tray_out'].intersection(bx)), 0, TRAY_BASE)
        tr = extrude([q for rr in g['ridges'] for q in polys(rr.intersection(bx))], TRAY_BASE, TRAY_BASE + THICK)
        w = bx.bounds[2] - bx.bounds[0]
        c0 = [(bx.bounds[0] + bx.bounds[2]) / 2, (bx.bounds[1] + bx.bounds[3]) / 2]
        tname = f'test-one-quarter-{den}.3mf'
        write_3mf(OUT / tname,
                  moved([objs[ti]], [BED / 2 - w / 2 - 3 - c0[0], BED / 2 - c0[1], 0]) +
                  moved([('פינת מגש', [('בסיס', tb), ('שלד', tr)])], [BED / 2 + w / 2 + 3 - c0[0], BED / 2 - c0[1], 0]))
        zname = f'ashdod-ready-1-{den}.zip'
        with zipfile.ZipFile(OUT / zname, 'w', zipfile.ZIP_STORED) as z:
            for f in sorted(rdir.glob('*.3mf')):
                zadd(z, f.name, f.read_bytes(), store=True)
            zadd(z, 'README.txt', ('Ashdod street puzzle, scale 1:%d\n\n' % den) + ''.join(
                '%s  -  %s\n' % (x['f'], ('%d quarter pieces, one plate' % x['n']) if x['kind'] == 'pieces' else 'the board')
                for x in files) + '\nPrint every file once. Base filament first, white from 0.8 mm.\n')
        meta.setdefault('ready', []).append({
            'scale': den, 'dir': f'models/ready-1-{den}', 'zip': f'models/{zname}',
            'zip_mb': round((OUT / zname).stat().st_size / 1e6, 1), 'files': files, 'test': f'models/{tname}',
            'piece_plates': len(plates), 'tray_plates': len(tiles),
            'size_mm': [round(x1 - x0), round(y1 - y0)],
            'test_mm': [round(2 * w + 6), round(bx.bounds[3] - bx.bounds[1])]})
        meta['presets'][key] = {
            'scale': den, 'desc': desc, 'tiles': len(tiles),
            'size_mm': [round(x1 - x0), round(y1 - y0)],
            'gap': round(g['gap'], 2), 'wc': round(g['wc'], 2), 'wl': round(g['wl'], 2)}
        if key == 'large':
            for i, p in enumerate(g['pieces']):
                (SITE / 'svg' / f'{slug(i)}.svg').write_text(svg_piece(p), encoding='utf-8')
                (SITE / 'svg' / f'{slug(i)}-medal.svg').write_text(svg_piece(p, True), encoding='utf-8')
            # מפת הפאזל המורכב, לדף
            vb = f'{x0:.1f} {-y1:.1f} {x1 - x0:.1f} {y1 - y0:.1f}'
            parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{vb}" id="city">',
                     f'<path class="tray" d="{path_d(g["tray_out"])}"/>']
            for i, p in enumerate(g['pieces']):
                c = p['body'].representative_point()
                parts.append(f'<g class="pc" data-i="{i}"><path class="body" d="{path_d(p["body"])}"/>'
                             f'<path class="st" d="{path_d(p["groove"])}" fill-rule="evenodd"/></g>')
            parts.append('</svg>')
            (SITE / 'city.svg').write_text(''.join(parts), encoding='utf-8')
            for i, (q, p) in enumerate(zip(qs, g['pieces'])):
                x0b, y0b, x1b, y1b = p['body'].bounds
                meta['quarters'].append({
                    'id': slug(i), 'name': q['name'], 'short': p['short'],
                    'lettered': Q.is_lettered(q['name']), 'absorbed': q['absorbed'],
                    'size_mm': [round(x1b - x0b), round(y1b - y0b)],
                    'dna': dna(ways, q['poly'])})
    for i, q in enumerate(meta['quarters']):
        q['sizes'] = {k: v[i] for k, v in sizes.items()}
    gj = {'type': 'FeatureCollection', 'features': [
        {'type': 'Feature', 'properties': {'name': q['name']},
         'geometry': {'type': 'Polygon', 'coordinates': [[list(map(lambda v: round(v, 6), Q.to_lonlat(x, y)))
                                                          for x, y in q['poly'].exterior.coords]]}}
        for q in qs]}
    (ROOT / 'data/quarters.geojson').write_text(json.dumps(gj, ensure_ascii=False), encoding='utf-8')
    meta['release'] = release()
    (SITE / 'data.json').write_text(json.dumps(meta, ensure_ascii=False), encoding='utf-8')
    return meta


if __name__ == '__main__':
    m = build()
    for k, v in m['presets'].items():
        print(k, v)
    for q in m['quarters']:
        d = q['dna']
        print(q['id'], q['name'], q['size_mm'], d['street_km'], d['density'], d['junctions'], d['dead_share'], d['entropy'])
