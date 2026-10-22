"""Preserve public non-Seoul road sources without replacing prior evidence."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
from html.parser import HTMLParser
import argparse
import json
from pathlib import Path
from urllib.parse import urljoin

import requests

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / 'clicomap/data/raw/regional_roads_2026-10-22'
PAGES = {
    'busan_2024_page.html': 'https://www.busan.go.kr/depart/trafficcensus0101/1671093?curPage=1',
    'incheon_2024_page.html': 'https://www.incheon.go.kr/traffic/TR060002/3008364',
    'daegu_intro.html': 'https://car.daegu.go.kr/center/intro',
    'daegu_traffic_page.html': 'https://car.daegu.go.kr/board/trafficData',
}


def fetch(name, url, *, source_page=None, method='GET', form=None):
    RAW.mkdir(parents=True, exist_ok=True)
    path = RAW / name
    receipt_path = path.with_suffix(path.suffix + '.source.json')
    if path.exists():
        receipt = json.loads(receipt_path.read_text(encoding='utf-8'))
        if (receipt['url'] != url or receipt.get('method', 'GET') != method or receipt.get('form') != form
                or sha256(path.read_bytes()).hexdigest() != receipt['sha256']):
            raise ValueError('Cached source differs: ' + name)
        return receipt
    response = requests.request(method, url, data=form, timeout=(20, 120),
                                headers={'User-Agent': 'Mozilla/5.0 (compatible; ClicoMap public-source research)'})
    response.raise_for_status()
    payload = response.content
    if name.endswith('.pdf') and not payload.startswith(b'%PDF'):
        raise ValueError('Not a PDF: ' + name)
    if name.endswith('.xlsx') and not payload.startswith(b'PK'):
        raise ValueError('Not an XLSX: ' + name)
    receipt = dict(name=name, url=url, source_page=source_page or url, method=method, form=form,
                   retrieved_at_utc=datetime.now(timezone.utc).isoformat(),
                   status_code=response.status_code, content_type=response.headers.get('Content-Type'),
                   bytes=len(payload), sha256=sha256(payload).hexdigest())
    # Complete response only, exclusive creation; failed HTTP responses are never originals.
    with path.open('xb') as stream:
        stream.write(payload)
    with receipt_path.open('x', encoding='utf-8') as stream:
        json.dump(receipt, stream, ensure_ascii=False, indent=2)
    return receipt


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.scripts, self.anchor = [], [], None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'a' and attrs.get('href'):
            self.anchor = dict(text='', href=attrs['href'])
        if tag == 'script' and attrs.get('src'):
            self.scripts.append(attrs['src'])

    def handle_data(self, data):
        if self.anchor is not None:
            self.anchor['text'] += data.strip() + ' '

    def handle_endtag(self, tag):
        if tag == 'a' and self.anchor is not None:
            self.links.append(self.anchor)
            self.anchor = None


def discover(name, url):
    result = fetch(name, url)
    parser = Links()
    parser.feed((RAW / name).read_text(encoding='utf-8'))
    links = [dict(text=a['text'].strip(), href=urljoin(url, a['href']))
             for a in parser.links
             if any(x in (a['href'] + a['text']).lower()
                    for x in ('download', '첨부', '.pdf', '.xlsx', '교통량', '속도', '조사자료'))]
    scripts = [urljoin(url, src) for src in parser.scripts]
    return dict(source=result, links=links, scripts=scripts)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--pages', action='store_true')
    parser.add_argument('--catalog', type=Path)
    args = parser.parse_args()
    if args.pages:
        with ThreadPoolExecutor(max_workers=3) as pool:
            jobs = [pool.submit(discover, name, url) for name, url in PAGES.items()]
            for job in jobs:
                try:
                    print(json.dumps(job.result(), ensure_ascii=False))
                except Exception as exc:
                    print(json.dumps(dict(error=str(exc)), ensure_ascii=False))
    if args.catalog:
        entries = json.loads(args.catalog.read_text(encoding='utf-8'))
        with ThreadPoolExecutor(max_workers=3) as pool:
            jobs = [(e, pool.submit(fetch, **{k:v for k,v in e.items() if k in ('name','url','source_page','method','form')})) for e in entries]
            for entry, job in jobs:
                try:
                    print(json.dumps(job.result(), ensure_ascii=False))
                except Exception as exc:
                    print(json.dumps(dict(name=entry['name'], error=str(exc)), ensure_ascii=False))


if __name__ == '__main__':
    main()
