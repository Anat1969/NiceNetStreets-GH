"""האייקון של האפליקציה: רובע ח' כחלק פאזל לבן על כחול נייבי, והרחובות שלו חרוטים בו.
נגזר מהגאומטריה האמיתית. הרחובות מעובים ורק הארוכים נשארים, כדי שייקראו גם בגודל של לשונית דפדפן.
הרצה: python3 src/icon.py [שם רובע]   (כותב icon.svg; קובצי ה-PNG נוצרים ממנו)
"""
import sys

from shapely import affinity
from shapely.ops import unary_union

import build as B
import quarters as Q

NAME = sys.argv[1] if len(sys.argv) > 1 else "רובע ח'"
OUTF = sys.argv[2] if len(sys.argv) > 2 else str(Q.ROOT / 'icon.svg')
ways, city, coast, places = Q.load()
q = next(x for x in Q.derive(ways, city, coast, places) if x['name'] == NAME)
poly = q['poly']
minx, miny, maxx, maxy = poly.bounds
k = 400 / max(maxx - minx, maxy - miny)          # החלק ממלא 400 מתוך 512
cx, cy = (minx + maxx) / 2, (miny + maxy) / 2


def fit(g):
    return affinity.scale(affinity.translate(g, -cx, -cy), k, -k, origin=(0, 0))


body = fit(poly).buffer(-8).buffer(8)
parts = []
for w in ways:
    hw, line = w['hw'], w['line']
    if not line.intersects(poly):
        continue
    if hw in Q.COLLECTOR:
        parts.append(fit(line).buffer(8, cap_style=1))
    elif hw in Q.LOCAL and line.length > 180:
        parts.append(fit(line).buffer(5, cap_style=1))
white = body.difference(unary_union(parts)).buffer(-2).buffer(2)
white = unary_union([p for p in B.polys(white) if p.area > 250])
svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="-256 -256 512 512">'
       '<rect x="-256" y="-256" width="512" height="512" rx="96" fill="#14213D"/>'
       f'<path d="{B.path_d(white, flip=False)}" fill="#fff" fill-rule="evenodd"/></svg>')
open(OUTF, 'w', encoding='utf-8').write(svg)
print(NAME, len(svg), len(B.polys(white)), 'blocks')
