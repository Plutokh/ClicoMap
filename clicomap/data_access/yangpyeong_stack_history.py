"""Read annual monitoring summaries for Yangpyeong outlet 1."""
import csv
from hashlib import sha256
from io import StringIO
from math import isfinite
from pathlib import Path


DATA = Path(__file__).resolve().parents[1] / 'data/static/yangpyeong_stack_history.csv'
SOURCE = 'https://www.data.go.kr/data/15139695/fileData.do'
SOURCE_SHA256 = '929956849aa8dd74de8f3f4c33d05fe00ca21e47228340684576866c2fc30b7c'
EXTRACT_SHA256 = '8a1b16c0756ce9042ee8c8d2f36629ac45d50e2da04d76debea66b515da68180'
POLICY_SOURCE = 'https://www.yp21.go.kr/www/selectBbsNttView.do?key=1112&bbsNo=2&nttNo=278465'
BUDGET_SOURCE = 'https://www.yp21.go.kr/site/www/download/cts4662_file00.pdf'

# Column prefixes are the public portal's field names, including its unit notation.
MEASURES = {
    '총부유먼지(TSP)': ('총부유입자(밀리그램)', '공표 단위 밀리그램'),
    '질소산화물(NOx)': ('질소산화물(피피엠)', 'ppm'),
    '황산화물(SOx)': ('황산화물(피피엠)', 'ppm'),
    '염화수소(HCl)': ('염산(피피엠)', 'ppm'),
    '일산화탄소(CO)': ('일산화탄소(피피엠)', 'ppm'),
    '배출구 유량': ('1배출구유량(표준세제곱미터)', '공표 단위 표준㎥'),
    '굴뚝 산소 농도': ('산소(퍼센트)', '%'),
}

OPERATING_BUDGET = {
    '대기오염 방지 약품': (100_000_000, 135_600_000),
    '유지보수·소각재 처리': (200_000_000, 420_000_000),
    '도시가스·전기': (246_000_000, 492_000_000),
    '운전 위탁': (685_158_000, 1_000_000_000),
}
OPERATING_TOTAL = (1_390_158_000, 2_206_600_000)


def load():
    extract = DATA.read_bytes().replace(b'\r\n', b'\n')
    if sha256(extract).hexdigest() != EXTRACT_SHA256:
        raise ValueError('양평군 공표 파일의 식별값을 확인하지 못했습니다.')
    rows = tuple(csv.DictReader(StringIO(extract.decode('utf-8-sig'))))
    years = tuple(int(row['측정기간']) for row in rows)
    if years != tuple(range(2019, 2026)) or any(
        row['사업장명'] != '양평군 환경사업소' or row['배출구'] != '1' for row in rows
    ):
        raise ValueError('양평군 배출구 1번의 공표 연도를 대조하지 못했습니다.')
    return rows, extract


def series(rows, measure):
    prefix, _ = MEASURES[measure]
    values = []
    for row in rows:
        minimum, mean, maximum = (float(row[prefix + label]) for label in ('최소값', '평균값', '최대값'))
        if not all(map(isfinite, (minimum, mean, maximum))) or not 0 <= minimum <= mean <= maximum:
            raise ValueError('공표 최솟값·평균·최댓값의 순서를 확인하지 못했습니다.')
        values.append(dict(year=int(row['측정기간']), minimum=minimum, mean=mean, maximum=maximum))
    return values


def change_pct(previous, current):
    return 100 * (current - previous) / previous if previous > 0 else None
