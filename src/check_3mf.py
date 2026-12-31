"""בודק שכל קובץ 3MF נקרא בספריית הייחוס של הפורמט (lib3mf), ושיש בו גאומטריה.
הרצה: python3 src/check_3mf.py   (דורש pip install lib3mf)
נוסף אחרי שקבצים עם גרשיים בשם הרובע (י"א) יצאו XML שבור, ו-Bambu Studio דחה אותם.
"""
import sys
from pathlib import Path
import lib3mf

root = Path(__file__).resolve().parent.parent / 'models'
w = lib3mf.get_wrapper() if hasattr(lib3mf, 'get_wrapper') else lib3mf.Wrapper()
bad = 0
files = sorted(root.rglob('*.3mf'))
for f in files:
    try:
        m = w.CreateModel()
        r = m.QueryReader('3mf')
        r.SetStrictModeActive(True)
        r.ReadFromFile(str(f))
        it, n = m.GetBuildItems(), 0
        while it.MoveNext():
            n += 1
        it, tri = m.GetMeshObjects(), 0
        while it.MoveNext():
            tri += it.GetCurrentMeshObject().GetTriangleCount()
        if n == 0 or tri == 0:
            raise ValueError(f'ריק: {n} פריטים, {tri} משולשים')
    except Exception as e:
        bad += 1
        print('נכשל', f.relative_to(root), e)
print(f'{len(files) - bad} מתוך {len(files)} קבצים תקינים')
sys.exit(1 if bad else 0)
