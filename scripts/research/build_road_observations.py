"""Rebuild the frozen road PM10 observations from KECO's public query pages."""
import argparse
from collections import defaultdict
from datetime import date, time
from hashlib import sha256
from html import unescape
import json
from pathlib import Path
import re
from zipfile import ZipFile


URL = 'https://www.cleanroad.or.kr/main/dataOpen.do'
SCOPES = {('12', '12300'): ('29170', '광주 북구'), ('11', '11680'): ('11680', '강남구')}


def _cells(markup):
    body = re.search(r'<tbody>(.*?)</tbody>', markup, re.S)
    if body is None:
        raise ValueError('공표 표를 찾을 수 없습니다.')
    for row in re.findall(r'<tr\b[^>]*>(.*?)</tr>', body[1], re.S):
        cells = [' '.join(unescape(re.sub(r'<[^>]*>', ' ', cell)).split())
                 for cell in re.findall(r'<td\b[^>]*>(.*?)</td>', row, re.S)]
        if len(cells) != 13:
            raise ValueError('공표 열 구성이 예상과 다릅니다.')
        yield cells


def build(path):
    scopes, observations = defaultdict(list), []
    with ZipFile(path) as archive:
        receipts = sorted(name for name in archive.namelist() if name.endswith('.source.json'))
        if not receipts or len(set(archive.namelist())) != len(archive.namelist()):
            raise ValueError('공표 원본 목록을 확인할 수 없습니다.')
        for name in receipts:
            entry = json.loads(archive.read(name))
            body = archive.read(name.removesuffix('.source.json')+'.html')
            if entry['url'] != URL or entry['method'] != 'POST' or sha256(body).hexdigest() != entry['sha256']:
                raise ValueError('공개 원본의 식별값을 확인할 수 없습니다.')
            form = entry['form']
            code, district = SCOPES[form['searchSido'], form['searchSgg']]
            start, end = form['searchStrDate'], form['searchEndDate']
            markup = body.decode('utf-8')
            last = re.search(r'class="last ctrl" onclick="fn_list\(\'(\d+)\'\)"', markup)
            page = int(form['currentPageNo'])
            group = scopes[code, start, end]
            if page != len(group)+1 or form['searchRoadNm'] or form['searchLegendNm']:
                raise ValueError('공표 범위 또는 페이지 순서를 확인해 주세요.')
            expected_row = 1+sum(item['rows'] for item in group)
            rows = list(_cells(markup))
            group.append(dict(entry, member=name.removesuffix('.source.json')+'.html', rows=len(rows), pages=int(last[1]) if last else 1))
            for offset, row in enumerate(rows):
                index, day, hour, _, actual_district, road, origin, destination, length, temp, humidity, pm10, status = row
                if int(index) != expected_row+offset or actual_district != district or not road or not origin or not destination:
                    raise ValueError('공표 페이지의 지역 또는 행 번호가 다릅니다.')
                date.fromisoformat(day)
                time.fromisoformat(hour)
                observations.append(dict(region=code, date=day, time=hour, road=road, origin=origin, destination=destination,
                                         length_km=float(length), temperature_c=float(temp), humidity_pct=float(humidity),
                                         pm10_ug_m3=float(pm10), status=status, page=group[-1]['member'], row=int(index)))
    if any(any(item['pages'] != len(group) for item in group) for group in scopes.values()):
        raise ValueError('공표 결과에 수집하지 않은 페이지가 있습니다.')
    keys = [(row['region'], row['road'], row['origin'], row['destination'], row['date'], row['time']) for row in observations]
    if len(keys) != len(set(keys)):
        raise ValueError('동일 구간과 시각의 공표 행이 중복되었습니다.')
    return dict(version='keco-road-pm10-v1', source=URL, unit='µg/m³',
                query_scopes=[dict(region=code, public_start=start, public_end=end, pages=group)
                              for (code, start, end), group in sorted(scopes.items())], observations=observations)


def encode(result):
    return (json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)+'\n').encode('utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('original', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    args.output.write_bytes(encode(build(args.original)))
