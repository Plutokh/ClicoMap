"""Freeze public road-activity sources and preserve exact requests and hashes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / 'clicomap/data/raw/road_expansion_2026-10-22'
OUT = ROOT / 'data/road_expansion/2026-10-22'


def fetch(spec):
    path = RAW / spec['file']
    sidecar = path.with_suffix(path.suffix + '.source.json')
    if path.exists() and sidecar.exists():
        previous = json.loads(sidecar.read_text(encoding='utf-8'))
        if hashlib.sha256(path.read_bytes()).hexdigest() != previous.get('sha256'):
            raise ValueError('Frozen source changed: ' + str(path))
        if any(previous.get(k)!=spec.get(k) for k in ('file','url','method','form','role','unit')):
            raise ValueError('Cached request differs from catalogue: '+str(path))
        return previous
    result = dict(spec, retrieved_at_utc=datetime.now(timezone.utc).isoformat())
    try:
        if path.exists():
            raise ValueError('Existing unreceipted source; refusing overwrite')
        response = requests.request(spec.get('method', 'GET'), spec['url'], data=spec.get('form'), timeout=(10, 45))
        response.raise_for_status()
        body = response.content
        if not body:
            raise ValueError('Empty public response')
        with path.open('xb') as stream:
            stream.write(body)
        result.update(status='downloaded', resolved_url=response.url, content_type=response.headers.get('Content-Type'),
            content_disposition=response.headers.get('Content-Disposition'), bytes=len(body),
            sha256=hashlib.sha256(body).hexdigest(), path=path.relative_to(ROOT).as_posix())
        sidecar.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n', encoding='utf-8', newline='\n')
    except (OSError, ValueError, requests.RequestException) as error:
        result.update(status='unavailable', error=str(error))
    return result


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument('--fetch', action='store_true')
    args = parser.parse_args()
    RAW.mkdir(parents=True, exist_ok=True)
    specs = json.loads((OUT/'source_catalog.json').read_text(encoding='utf-8'))
    if not args.fetch:
        specs = [s for s in specs if (RAW/s['file']).exists()]
    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(fetch, specs))
    (OUT/'source_manifest.json').write_text(json.dumps(dict(version=1, sources=results,
        note='Downloaded means bytes preserved; applicability and schema checks are in audit.json. Frozen prior sources are reused separately.'),
        ensure_ascii=False, indent=2)+'\n', encoding='utf-8', newline='\n')
    for result in results:
        print(result['file'], result['status'], result.get('bytes',''), result.get('error',''))


if __name__ == '__main__':
    main()
