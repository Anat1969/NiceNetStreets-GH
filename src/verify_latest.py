"""בודק שהקבצים להורדה הם האחרונים: כל קובץ ב-models/ תואם לחתימה שלו ב-site/manifest.json,
אין קובץ חסר או עודף, והגרסה שבדף (site/data.json) היא הגרסה שבמניפסט.
הרצה אחרי בנייה: python3 src/verify_latest.py
"""
import hashlib
import json
import sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
mf = json.loads((root / 'site/manifest.json').read_text(encoding='utf-8'))
data = json.loads((root / 'site/data.json').read_text(encoding='utf-8'))
errs = []
listed = {f['path']: f for f in mf['files']}
actual = {'models/' + p.relative_to(root / 'models').as_posix() for p in (root / 'models').rglob('*') if p.is_file()}
for p in sorted(actual - set(listed)):
    errs.append(f'קובץ שלא במניפסט: {p}')
for p, f in listed.items():
    fp = root / p
    if not fp.exists():
        errs.append(f'קובץ חסר: {p}')
    elif hashlib.sha256(fp.read_bytes()).hexdigest() != f['sha256']:
        errs.append(f'קובץ שהשתנה אחרי הבנייה: {p}')
version = hashlib.sha256(''.join(f['sha256'] for f in mf['files']).encode()).hexdigest()[:8]
if version != mf['version'] or data.get('release', {}).get('version') != mf['version']:
    errs.append('מזהה הגרסה בדף לא תואם לקבצים')
for e in errs:
    print('נכשל:', e)
print(f"גרסה {mf['version']} מ-{mf['built']}: {len(listed) - len(errs)} מתוך {len(listed)} קבצים תואמים")
sys.exit(1 if errs else 0)
