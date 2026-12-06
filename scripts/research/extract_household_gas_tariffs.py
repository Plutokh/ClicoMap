"""Reproduce the household heating rows from public data file 15157367."""
import argparse
import csv
from datetime import date
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import re
from zipfile import ZipFile

from openpyxl import load_workbook


ORIGINAL_SHA256 = '139b13f6cdcba86da981ea6994c07a2efcd4bf8c31bf01281df0ece3054f5ddb'
# The workbook row must denote the same area as the model's municipality.
# Multi-supplier rows marked “외” and less precise supply areas are excluded.
AREA_CODES = {
    '서울특별시': '11', '부산시': '26', '대구시': '27', '광주시': '29', '대전시': '30', '울산시': '31',
    '세종시': '36110', '강원 춘천시': '42110', '강원 원주시': '42130', '충북 청주시': '4311',
    '충북 충주시': '43130', '충남 천안시': '4413', '충남 서산시': '44210', '전북 전주시': '4511',
    '전북 군산시': '45130', '전북 익산시': '45140', '전남 목포시': '46110', '전남 순천시': '46150',
    '전남 여수시': '46130', '전남 나주시': '46170', '경북 구미시': '47190', '경북 포항시': '4711',
    '경북 경주시': '47130', '경북 안동시': '47170', '경남 창원시': '4812', '경남 진주시': '48170',
    '경남 양산시': '48330',
}


def extract(archive):
    if sha256(archive.read_bytes()).hexdigest() != ORIGINAL_SHA256:
        raise ValueError('확인한 한국가스공사 원본과 파일 해시가 다릅니다.')
    records = []
    dates = set()
    with ZipFile(archive) as bundle:
        for member in sorted(bundle.namelist()):
            book = load_workbook(BytesIO(bundle.read(member)), read_only=True, data_only=True)
            try:
                for sheet in book:
                    if not re.fullmatch(r'20\d\d\.\d\d(?:\([12]\))?', sheet.title):
                        continue
                    rows = list(sheet.iter_rows(max_row=37, max_col=5, values_only=True))
                    match = re.search(r'(20\d\d)\.\s*(\d{1,2})\.\s*(\d{1,2})', str(rows[0][4]))
                    if rows[2][4] != '주택난방' or not match:
                        raise ValueError(f'{member}/{sheet.title}: 요금 종류 또는 기준일 확인 필요')
                    effective = date(*map(int, match.groups())).isoformat()
                    if sheet.title[:7].replace('.', '-') != effective[:7] or effective in dates:
                        raise ValueError(f'{member}/{sheet.title}: 기준일이 맞지 않거나 중복됩니다.')
                    dates.add(effective)
                    seen = set()
                    for number, (area, supplier, _, _, amount) in enumerate(rows[4:], 5):
                        if area not in AREA_CODES:
                            continue
                        if area in seen or type(amount) not in (int, float) or not 0 < amount < 100:
                            raise ValueError(f'{member}/{sheet.title}/E{number}: 주택난방 요금 확인 필요')
                        seen.add(area)
                        tariff = Decimal(str(amount)).quantize(Decimal('0.0001'))
                        records.append((effective, AREA_CODES[area], area, supplier.strip('()'), tariff, member, sheet.title, f'E{number}'))
                    if seen != AREA_CODES.keys():
                        raise ValueError(f'{member}/{sheet.title}: 지역 누락')
            finally:
                book.close()
    if len(dates) != 66:
        raise ValueError('공표 기준일 66건이 필요합니다.')
    return sorted(records)


if __name__ == '__main__':
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    records = extract(args.archive)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8', newline='') as file:
        writer = csv.writer(file, lineterminator='\n')
        writer.writerow(('effective_date', 'region_prefix', 'area', 'supplier', 'krw_per_mj', 'workbook', 'sheet', 'cell'))
        writer.writerows(records)
    print(len(records), sha256(args.output.read_bytes()).hexdigest())
