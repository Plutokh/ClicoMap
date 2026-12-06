"""Extract the Ministry's paired road PM10 measurements from Attachment 2."""
import argparse
from datetime import date
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile


SOURCE_URL = 'https://eiec.kdi.re.kr/policy/materialView.do?num=225490'
ORIGINAL_SHA256 = '13d5988209e42191a54bf85927c2b74d3b6fc376623c0f0f8c30fc5d3c109df5'
KINDS = {'분진흡입': 11, '고압살수': 4, '진공노면': 20}


def table_rows(table):
    for row in table.findall('./{*}tr'):
        yield [' '.join(text.text.strip() for text in cell.findall('.//{*}t') if text.text and text.text.strip())
               for cell in row.findall('./{*}tc')]


def build(original):
    content = original.read_bytes()
    if sha256(content).hexdigest() != ORIGINAL_SHA256:
        raise ValueError('공개 HWPX 원본의 식별값이 다릅니다.')
    with ZipFile(BytesIO(content)) as archive:
        document = ET.fromstring(archive.read('Contents/section0.xml'))
    candidates = [list(table_rows(table)) for table in document.findall('.//{*}tbl')]
    rows, = [table for table in candidates if any('마곡중앙로' in row for row in table)]
    measurements = []
    for row in rows:
        if not row[0].isdigit():
            continue
        index, measured, province, district, road, km, vehicle, before, after, change = row
        measured = date.fromisoformat(measured).isoformat()
        km, before, after, change = float(km), int(before), int(after), float(change)
        if (int(index) != len(measurements)+1 or not '2021-12-01' <= measured <= '2022-03-31'
                or province not in ('서울', '인천', '경기', '대전') or not district or not road
                or vehicle not in KINDS or km <= 0 or before <= 0 or after < 0
                or abs((before-after)/before*100-change) > .051):
            raise ValueError(f'붙임 2의 {index}번 측정값과 저감률을 확인해 주세요.')
        measurements.append(dict(row=int(index), date=measured, province=province, district=district, road=road,
                                 km=km, vehicle=vehicle, before=before, after=after, published_pct=change))
    if {kind: sum(row['vehicle'] == kind for row in measurements) for kind in KINDS} != KINDS:
        raise ValueError('붙임 2의 청소차 유형별 행 수가 다릅니다.')
    return dict(version='mcee-keco-cleaning-pairs-v1', source=dict(url=SOURCE_URL, published='2022-04-20',
                attachment='붙임 2. 도로 청소차 미세먼지 제거효과 측정결과', sha256=ORIGINAL_SHA256),
                scope=dict(start='2021-12-01', end='2022-03-31', screened_roads=493, measured_roads=35,
                           minutes_before=[10, 30], minutes_after=[30, 60]), measurements=measurements)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('original', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    args.output.write_bytes((json.dumps(build(args.original), ensure_ascii=False, indent=2, allow_nan=False)+'\n').encode())
