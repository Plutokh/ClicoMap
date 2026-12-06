"""Read and compare Cheongju's public furnace-day measurements."""
import csv
from datetime import date, timedelta
from hashlib import sha256
from io import StringIO
from math import isfinite
from pathlib import Path
from statistics import fmean, median


DATA = Path(__file__).resolve().parents[1] / 'data/static/cheongju_incinerator_days.csv'
SOURCE = 'https://www.data.go.kr/data/15140933/fileData.do'
HASH = '8735132a55dc2e99a4b77ac313b6164d1697af568c3d92e8c7b65fc21dc04dec'
RAW_HASHES = {
    '2024-12': '3d80f8a9c2f8f1472a5dbe0f81190b0c84287a8e4dc53d083a206fd051e4dce6',
    '2025-01': 'b426857635141fbac602025d06c6200197c11871e6cc45dbb43266e03da293ed',
    '2025-02': 'cccb65c243f65bf34c4c1f84fcc72c94a0e5f77adb155c74b64b88929aeb4e83',
    '2025-03': '71a66e1bf8be71fdd2b9ec6fb3c4d1b728d5a06aac4c6601388d69266e7f9bb5',
}
START, END = date(2024, 12, 1), date(2025, 3, 31)
FURNACES = ('1호기', '2호기')
MEASURES = {
    'nox_ppm': ('질소산화물(NOx)', 'ppm'),
    'sox_ppm': ('황산화물(SOx)', 'ppm'),
    'hcl_ppm': ('염화수소(HCl)', 'ppm'),
    'co_ppm': ('일산화탄소(CO)', 'ppm'),
    'dust_mg_m3': ('먼지', 'mg/m³'),
}
FIELDS = ('date', 'furnace', 'treated_tonnes', *MEASURES)
OBSERVED = '원자료 기록'
NO_RECORD = '공개 기록 없음'
ZERO_THROUGHPUT = '처리량 0톤 · 운영일지 확인 필요'
ZERO_CONCENTRATIONS = '농도 5종 모두 0 · 측정상태 확인 필요'


def load():
    extract = DATA.read_bytes().replace(b'\r\n', b'\n')
    if sha256(extract).hexdigest() != HASH:
        raise ValueError('청주 소각로 원자료 추출본의 식별값이 일치하지 않습니다.')
    reader = csv.DictReader(StringIO(extract.decode('utf-8')))
    if tuple(reader.fieldnames or ()) != FIELDS:
        raise ValueError('청주 소각로 원자료의 열을 확인해 주세요.')
    rows = {}
    for row in reader:
        day, furnace = date.fromisoformat(row['date']), row['furnace']
        measurements = {key: float(row[key]) for key in FIELDS[2:]}
        if not START <= day <= END or furnace not in FURNACES or (day, furnace) in rows or any(
            value < 0 or not isfinite(value) for value in measurements.values()
        ):
            raise ValueError('청주 소각로의 일별 기록을 확인해 주세요.')
        rows[day, furnace] = measurements
    return rows


def default_selection():
    return dict(start=START.isoformat(), end=END.isoformat(), furnaces=list(FURNACES), measure='nox_ppm')


def _status(record):
    if record is None:
        return NO_RECORD
    if not record['treated_tonnes']:
        return ZERO_THROUGHPUT
    if not any(record[key] for key in MEASURES):
        return ZERO_CONCENTRATIONS
    return OBSERVED


def summarize(selection):
    start, end = (date.fromisoformat(selection[key]) for key in ('start', 'end'))
    furnaces = selection['furnaces']
    if start > end or not furnaces or furnaces != [name for name in FURNACES if name in furnaces] or selection['measure'] not in MEASURES:
        raise ValueError('청주 소각로 조회 기간과 호기를 확인해 주세요.')
    records = load()
    first, last = max(start, START), min(end, END)
    dates = [first + timedelta(days=offset) for offset in range((last - first).days + 1)]
    days, coverage, paired = [], [], []
    for furnace in furnaces:
        entries = [(day, records.get((day, furnace))) for day in dates]
        valid = [record[selection['measure']] for _, record in entries if _status(record) == OBSERVED]
        for day, record in entries:
            values = record if record is not None else dict.fromkeys(FIELDS[2:])
            days.append(dict(date=day.isoformat(), furnace=furnace, status=_status(record), **values))
        coverage.append(dict(furnace=furnace, requested_days=(end - start).days + 1,
                             covered_days=len(dates), recorded_days=sum(record is not None for _, record in entries),
                             no_record_days=sum(record is None for _, record in entries),
                             zero_throughput_days=sum(_status(record) == ZERO_THROUGHPUT for _, record in entries),
                             all_zero_concentration_days=sum(_status(record) == ZERO_CONCENTRATIONS for _, record in entries),
                             recorded_tonnes=round(sum(record['treated_tonnes'] for _, record in entries if record is not None), 2),
                             usable_days=len(valid), measure_average=round(fmean(valid), 3) if valid else None))
    if tuple(furnaces) == FURNACES:
        for day in dates:
            left, right = (records.get((day, furnace)) for furnace in FURNACES)
            if _status(left) == _status(right) == OBSERVED:
                paired.append((left, right))
    comparisons = []
    if paired:
        for key, (label, unit) in {'treated_tonnes': ('소각 처리량', '톤/일'), **MEASURES}.items():
            comparisons.append(dict(key=key, label=label, unit=unit, days=len(paired),
                                    furnace_1=round(fmean(left[key] for left, _ in paired), 3),
                                    furnace_2=round(fmean(right[key] for _, right in paired), 3),
                                    median_difference=round(median(right[key] - left[key] for left, right in paired), 3)))
    return dict(days=days, coverage=coverage, comparisons=comparisons)
