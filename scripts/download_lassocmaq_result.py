"""Save an explicitly observed public LassoCMAQ download URL and its receipt."""
import argparse, hashlib, json
from pathlib import Path
from datetime import datetime, timezone
import requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'clicomap/data/raw/lassocmaq_pilot_v1'

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--url', required=True)
    p.add_argument('--name', required=True)
    p.add_argument('--reduction', type=float, required=True)
    p.add_argument('--kind', choices=['rds', 'csv'], default='rds')
    a = p.parse_args()
    if not a.name.replace('_', '').isalnum():
        raise ValueError('Unsafe name')
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / f'{a.name}.{a.kind}'
    if target.exists():
        raise FileExistsError(target)
    r = requests.get(a.url, timeout=(10, 180), stream=True)
    r.raise_for_status()
    if 'text/html' in r.headers.get('Content-Type', ''):
        raise ValueError('HTML response instead of model output')
    print('Response headers received: ' + str(r.headers.get('Content-Disposition')), flush=True)
    size = 0
    digest = hashlib.sha256()
    partial = target.with_suffix(target.suffix + '.part')
    with partial.open('wb') as f:
        for chunk in r.iter_content(1024 * 1024):
            f.write(chunk)
            digest.update(chunk)
            size += len(chunk)
            if size % (32 * 1024 * 1024) == 0:
                print(f'Downloaded {size // (1024 * 1024)} MiB', flush=True)
    partial.replace(target)
    receipt = dict(name=a.name, source_region='Chungnam', sector='Industry',
                   reduction=a.reduction, kind=a.kind, url=a.url,
                   retrieved_at_utc=datetime.now(timezone.utc).isoformat(),
                   bytes=size, sha256=digest.hexdigest(),
                   content_type=r.headers.get('Content-Type'),
                   content_disposition=r.headers.get('Content-Disposition'),
                   source_type='public_reduced_form_model_output',
                   original_ctm_output=False)
    target.with_suffix('.'+a.kind+'.source.json').write_text(json.dumps(receipt, indent=2), encoding='utf-8')
    print(json.dumps(receipt), flush=True)

if __name__ == '__main__':
    main()
