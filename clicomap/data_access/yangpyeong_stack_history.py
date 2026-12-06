"""Read annual monitoring summaries for Yangpyeong outlet 1."""
import csv
from hashlib import sha256
from io import StringIO
from math import fsum, isfinite
from pathlib import Path


DATA = Path(__file__).resolve().parents[1] / 'data/static/yangpyeong_stack_history.csv'
SOURCE = 'https://www.data.go.kr/data/15139695/fileData.do'
SOURCE_SHA256 = '929956849aa8dd74de8f3f4c33d05fe00ca21e47228340684576866c2fc30b7c'
EXTRACT_SHA256 = '8a1b16c0756ce9042ee8c8d2f36629ac45d50e2da04d76debea66b515da68180'
POLICY_SOURCE = 'https://www.yp21.go.kr/www/selectBbsNttView.do?key=1112&bbsNo=2&nttNo=278465'
BUDGET_SOURCE = 'https://www.yp21.go.kr/site/www/download/cts4662_file00.pdf'
INCINERATOR_SOURCE = 'https://www.yp21.go.kr/env/contents.do?key=2008'
INCINERATOR_SOURCE_SHA256 = 'd45f55e94c90d77857d4140e775d1ea33c1110b17677ba2e504e6e7c7d0ba451'
SLUDGE_SOURCE = 'https://www.hasudoinfo.or.kr/cms/lay1/WS10000008/program.do?viewType=sludge'
SLUDGE_SOURCE_SHA256 = '23d7b26e34e8bdb38640354a5d582224454f1a9379548b090a5d77249346c6bd'
SLUDGE_EXTRACT_SHA256 = 'f7569ad56002012b05da0d7583a09c3377601ad17fe87c8653e9e097903553b6'

INCINERATED_TONNES = {2019: 10_597, 2020: 11_585, 2021: 12_100.2, 2022: 11_486.9, 2023: 11_410.2, 2024: 12_102.4}
INCINERATOR_MAINTENANCE_MILLION_KRW = {2021: 1583, 2022: 1824, 2023: 2634, 2024: 2634}
WASTE_REPORTS = {2021: (1296, 67), 2022: (1416, 69), 2023: (1512, 66), 2024: (1596, 66)}
WASTE_SOURCE = ('https://www.recycling-info.or.kr/rrs/stat/envStatDetail.do?menuNo=M130601'
                '&bbsId=BBSMSTR_000000000002&nttId={}&s_nttSj=KEC005')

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

# 양평군 결산서, 하수도사업 특별회계 환경사업소 부서 성과 및 사업별조서.
SETTLEMENTS = {
    2023: dict(post=275375, attachment=198597, operating_page=352, expansion_page=354,
               budget_krw=2_197_072_000, spent_krw=2_062_987_020, balance_krw=134_084_980,
               sha256='76b48129741841927dfae1e0aaa232ce8d67117dedb03b2be499fc828e9bca39'),
    2024: dict(post=291337, attachment=220738, operating_page=362, expansion_page=363,
               budget_krw=2_100_000_000, spent_krw=1_993_273_650, balance_krw=106_726_350,
               sha256='9092c7f882b1e406fd58ef2b629400785861a7f202554b041b910c1545bf6f3c'),
    2025: dict(post=313044, attachment=251115, operating_page=381, expansion_page=382,
               budget_krw=2_092_000_000, spent_krw=2_027_537_260, balance_krw=64_462_740,
               sha256='17e4eff22433881a1f319e5989bd4066584178e12425103f2a299323ed4955d2'),
}
EXPANSION_CARRYOVER_KRW = 322_950_000


def settlement_url(record):
    return f"https://www.yp21.go.kr/www/selectBbsNttView.do?bbsNo=13&key=1149&nttNo={record['post']}"


def settlement_rows(years):
    rows = []
    for year in years:
        if year not in SETTLEMENTS:
            continue
        record = SETTLEMENTS[year]
        budget, spent, balance = (record[key] for key in ('budget_krw', 'spent_krw', 'balance_krw'))
        if budget != spent + balance:
            raise ValueError('양평 소각시설 운영 지출액과 집행잔액을 확인해 주세요.')
        tonnes = INCINERATED_TONNES.get(year)
        rows.append(dict(year=year, budget_krw=budget, spent_krw=spent, balance_krw=balance,
                         expansion_budget_krw=EXPANSION_CARRYOVER_KRW, expansion_carryover_krw=EXPANSION_CARRYOVER_KRW,
                         expansion_spent_krw=0,  # 지출액 공란, 예산현액 전액 이월, 집행잔액·반납액 없음
                         operating_cost_per_tonne_krw=round(spent / tonnes) if tonnes else None,
                         source=settlement_url(record), pdf_page=record['operating_page'],
                         expansion_pdf_page=record['expansion_page']))
    return rows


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


def load_sludge():
    extract = DATA.with_name('yangpyeong_sludge_disposal.csv').read_bytes().replace(b'\r\n', b'\n')
    if sha256(extract).hexdigest() != SLUDGE_EXTRACT_SHA256:
        raise ValueError('양평 하수처리시설 처분 자료의 식별값을 확인하지 못했습니다.')
    rows = tuple(csv.DictReader(StringIO(extract.decode('utf-8-sig'))))
    expected = tuple(f'{year}-{month:02d}' for year in range(2019, 2026) for month in range(1, 13))
    if tuple(row['month'] for row in rows) != expected:
        raise ValueError('양평 하수처리시설 처분 자료의 집계기간을 대조하지 못했습니다.')
    return rows, extract


def sludge_totals(rows, start, end):
    period = [row for row in rows if start <= row['month'] <= end]
    disposed = round(fsum(float(row['disposed_t']) for row in period), 3)
    cost = sum(int(row['reported_cost_krw']) for row in period)
    return dict(disposed_t=disposed, cost_krw=cost, cost_per_t=cost / disposed if disposed > 0 else None)
