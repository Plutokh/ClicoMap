"""Archive public primary evidence without touching existing research snapshots."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[2]
DEST = ROOT / 'data/regional_iam/2026-10-30'
SOURCES = {
    'jeong2026': 'https://www.jekosae.or.kr/_common/do.php?a=current&aidx=49828&b=42&bidx=4474',
    'oak2025': 'https://acp.copernicus.org/articles/25/3233/2025/',
    'benmap': 'https://www.epa.gov/benmap/how-benmap-ce-estimates-health-and-economic-effects-air-pollution',
    'jeong2026_figure6': 'https://www.jekosae.or.kr/xml/49828/KOSAE_2026_v42n2_306_f006.jpg',
}


def main():
    DEST.mkdir(parents=True, exist_ok=True)
    manifest = []
    for key, url in SOURCES.items():
        path = DEST / (key + ('.jpg' if url.endswith('.jpg') else '.html'))
        receipt = DEST / (key + '.source.json')
        if path.exists() and receipt.exists():
            record = json.loads(receipt.read_text(encoding='utf-8'))
            if hashlib.sha256(path.read_bytes()).hexdigest() != record['sha256']:
                raise ValueError('Existing source fingerprint differs: ' + key)
        else:
            response = requests.get(url, timeout=60)
            response.raise_for_status()
            if ('image' if path.suffix == '.jpg' else 'html') not in response.headers.get('Content-Type', ''):
                raise ValueError('Unexpected source media type: ' + key)
            path.write_bytes(response.content)
            record = dict(id=key, url=url, resolved_url=response.url, status=response.status_code,
                          retrieved_at=datetime.now(timezone.utc).isoformat(),
                          bytes=len(response.content), sha256=hashlib.sha256(response.content).hexdigest(),
                          file=path.name, method='public_GET')
            receipt.write_text(json.dumps(record, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        manifest.append(record)
        print(key, record['bytes'], record['sha256'])
    (DEST/'source_manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')


if __name__ == '__main__':
    main()
