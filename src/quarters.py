"""גזירת גבולות הרבעים של אשדוד מרשת הרחובות.

במפה הפתוחה (OSM) לכל רובע יש נקודה ושם, אבל אין גבול.
הגבול נגזר כאן: הרחובות הראשיים (secondary ומעלה) מחלקים את העיר לתאים,
וכל תא מקבל את שם הרובע שהנקודה שלו נמצאת בתוכו.
זו הערכה שנגזרת מהרשת, לא גבול סטטוטורי.
"""
import json
import math
from pathlib import Path

from shapely import STRtree
from shapely.geometry import LineString, MultiPoint, Point, Polygon
from shapely.ops import polygonize, unary_union, voronoi_diagram

ROOT = Path(__file__).resolve().parent.parent
LON0, LAT0 = 34.65, 31.80
KX = 111320 * math.cos(math.radians(LAT0))
KY = 110574

ARTERIAL = {'trunk', 'primary', 'secondary', 'trunk_link', 'primary_link',
            'secondary_link', 'motorway_link'}
COLLECTOR = {'tertiary', 'tertiary_link', 'unclassified'}
LOCAL = {'residential', 'living_street', 'pedestrian'}

HEB = 'אבגדהוזחטיכלמנסעפצקרשת'


def to_m(pts):
    return [((lon - LON0) * KX, (lat - LAT0) * KY) for lon, lat in pts]


def to_lonlat(x, y):
    return (x / KX + LON0, y / KY + LAT0)


def is_lettered(name):
    return name.startswith('רובע ') and name[5] in HEB and len(name) <= 9


def letter_order(name):
    """רובע א'=1 ... רובע י"ז=17, שאר השמות אחריהם."""
    if not is_lettered(name):
        return 100
    vals = {'א': 1, 'ב': 2, 'ג': 3, 'ד': 4, 'ה': 5, 'ו': 6, 'ז': 7, 'ח': 8, 'ט': 9, 'י': 10}
    return sum(vals.get(c, 0) for c in name[5:])


def load():
    d = json.load(open(ROOT / 'data/osm/ashdod.json', encoding='utf-8'))
    ways = [{'hw': w['hw'], 'name': w['name'], 'uc': w.get('uc', 0), 'line': LineString(to_m(w['pts']))}
            for w in d['ways']]
    outer = [LineString(to_m(p)) for p in d['boundary']]
    city = unary_union(list(polygonize(unary_union(outer))))
    coast = [LineString(to_m(p)) for p in d['coast']]
    places = [(p['name'], Point(*to_m([[p['lon'], p['lat']]])[0])) for p in d['places']]
    return ways, city, coast, places


def _solid(geom):
    geom = geom.buffer(2).buffer(-2)
    if geom.geom_type == 'MultiPolygon':
        geom = max(geom.geoms, key=lambda g: g.area)
    return Polygon(geom.exterior)


def derive(ways, city, coast, places):
    art = [w['line'] for w in ways if w['hw'] in ARTERIAL]
    col = [w['line'] for w in ways if w['hw'] in COLLECTOR]
    street = [w['line'] for w in ways if w['hw'] in COLLECTOR | LOCAL]
    tree = STRtree(street)

    def density(f):
        """מטר רחוב לדונם."""
        if f.area == 0:
            return 0
        return sum(street[i].intersection(f).length for i in tree.query(f)) / f.area * 1000

    cells = [f for f in polygonize(unary_union(art + [city.boundary] + coast))
             if f.representative_point().within(city)]
    res = {}
    absorbed = {}
    free_cells = []
    open_cells = []
    for f in cells:
        inside = [(n, p) for n, p in places if f.contains(p)]
        if f.area > 3e6:
            open_cells.append((f, inside))
            continue
        lettered = [t for t in inside if is_lettered(t[0])]
        if len(lettered) == 1:
            res[lettered[0][0]] = f
        elif len(inside) == 1:
            res[inside[0][0]] = f
        elif len(inside) > 1:
            # שני רבעים בתא אחד: מחלקים לפי הרחובות המאספים, כל תת־תא לרובע הקרוב
            pool = lettered or inside
            lines = [l for l in col if l.intersects(f)]
            subs = [s for s in polygonize(unary_union(lines + [f.boundary]))
                    if s.representative_point().within(f)]
            acc = {}
            for s in subs:
                hit = [n for n, p in pool if s.contains(p)]
                n = hit[0] if hit else min(pool, key=lambda t: t[1].distance(s))[0]
                acc.setdefault(n, []).append(s)
            for n, ss in acc.items():
                res[n] = _solid(unary_union(ss))
        else:
            free_cells.append(f)

    # נקודה לא ממוספרת שנפלה לתא של רובע ממוספר: עוברת לתא הפנוי הסמוך
    for n, p in places:
        if n in res or not free_cells:
            continue
        big = [c for c in free_cells if c.area > 1.2e5]
        if not big:
            break
        f = min(big, key=lambda c: c.distance(p))
        if f.distance(p) < 450 and not is_lettered(n):
            res[n] = f
            free_cells.remove(f)

    # שולי העיר, שהרחובות הראשיים לא סוגרים: השטח הבנוי מתחלק לפי הנקודה הקרובה
    for f, inside in open_cells:
        todo = [(n, p) for n, p in inside if n not in res]
        # רובע ממוספר גובר על שם לא ממוספר שצמוד אליו, כמו בתאים הסגורים
        for n, p in list(todo):
            if is_lettered(n):
                continue
            host = [m for m, q in todo if is_lettered(m) and q.distance(p) < 900]
            if host:
                todo.remove((n, p))
                absorbed.setdefault(host[0], []).append(n)
        if not todo:
            continue
        lines = [street[i] for i in tree.query(f) if street[i].intersects(f)]
        built = unary_union([l.buffer(75) for l in lines]).buffer(-35).intersection(f)
        taken = unary_union(list(res.values())).buffer(1)
        built = built.difference(taken)
        if len(todo) > 1:
            vor = voronoi_diagram(MultiPoint([p for _, p in todo]), envelope=f.envelope.buffer(5000))
            regions = list(vor.geoms)
        else:
            regions = [f]
        for n, p in todo:
            reg = next((r for r in regions if r.contains(p)), None)
            if reg is None:
                continue
            g = built.intersection(reg).intersection(p.buffer(1700 if n in absorbed else 1300))
            parts = list(g.geoms) if hasattr(g, 'geoms') else [g]
            parts = [q for q in parts if q.geom_type == 'Polygon' and q.area > 2e4]
            if not parts:
                continue
            best = min(parts, key=lambda q: q.distance(p))
            if best.distance(p) < 300 and best.area > 8e4:
                res[n] = Polygon(best.buffer(70).buffer(-70).exterior).simplify(6)

    # תאים בלי שם בלב העיר, כדי שלא יישאר חור בפאזל
    core = unary_union(list(res.values())).convex_hull
    k = 0
    for f in sorted(free_cells, key=lambda c: -c.centroid.y):
        if 1.2e5 < f.area < 3e6 and density(f) > 2.5 and f.centroid.within(core):
            k += 1
            res[f'אזור {k}'] = f

    names_file = ROOT / 'data/names.json'
    rename = json.load(open(names_file, encoding='utf-8')) if names_file.exists() else {}
    out = []
    for n, f in res.items():
        n2 = rename.get(n, n)
        if n2 is None or n2 == '':
            continue
        out.append({'name': n2, 'poly': f, 'density': density(f), 'absorbed': absorbed.get(n, [])})
    out.sort(key=lambda q: (letter_order(q['name']), q['name']))
    return out


if __name__ == '__main__':
    qs = derive(*load())
    for q in qs:
        print(q['name'], round(q['poly'].area / 1e6, 2), round(q['density'], 1))
