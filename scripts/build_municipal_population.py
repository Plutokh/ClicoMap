"""Rebuild the local population snapshot from the official MOIS CSV.

python scripts/build_municipal_population.py --download
Without --download, replay the preserved CSV. Existing research inputs are untouched.
"""
import argparse
import hashlib
import json
from pathlib import Path
import pandas as pd
import geopandas as gpd

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / 'data/municipal_population'
URL = 'https://jumin.mois.go.kr/downloadCsvAge.do?searchYearMonth=month&xlsStats=2'
PARAMS = dict(sltOrgType='1', sltOrgLvl1='A', sltOrgLvl2='', sum='sum', sltUndefType='',
    searchYearStart='2024', searchMonthStart='12', searchYearEnd='2024', searchMonthEnd='12',
    sltOrderType='1', sltOrderValue='ASC', sltArgTypes='5', sltArgTypeA='0', sltArgTypeB='100', category='month', state='2')


def source_code(code):
    if code == '47720':
        return '27720'
    return {'42': '51', '45': '52'}.get(code[:2], code[:2]) + code[2:]


def build():
    raw_path = DEST / 'mois_2024_12.csv'
    raw = pd.read_csv(raw_path, encoding='cp949', thousands=',')
    if len(raw.columns) != 24 or '65~69세' not in raw.columns[16] or '총인구수' not in raw.columns[1]:
        raise ValueError('Unexpected MOIS age schema')
    raw['source_code'] = raw.iloc[:, 0].str.extract(r'\((\d{5})\d{5}\)')
    if raw.source_code.duplicated().any() or raw.source_code.isna().any():
        raise ValueError('Population codes must be unique')
    age_cols = list(raw.columns[3:24])
    if not (raw[age_cols].sum(axis=1) == raw.iloc[:, 1]).all():
        raise ValueError('Age bands must sum to total population')
    geo = gpd.read_file(ROOT / 'clicomap/data/static/sgg.geojson')
    geo['source_code'] = geo.sgg_code.map(source_code)
    areas = geo.to_crs(5179).area / 1e6
    rows = []
    for idx, row in geo.iterrows():
        found = raw[raw.source_code.eq(row.source_code)]
        if len(found) != 1:
            raise ValueError(f'Missing population: {row.sgg_code}')
        data = found.iloc[0]
        rows.append(dict(sgg_code=row.sgg_code, source_code=row.source_code,
            name=row.sido_name + ' ' + row.sgg_short_name,
            source_name=data.iloc[0], population=int(data.iloc[1]),
            population_65_plus=int(data.iloc[16:24].sum()), area_km2=round(areas[idx], 6),
            density_per_km2=round(data.iloc[1] / areas[idx], 2), reference_date='2024-12-31'))
    frame = pd.DataFrame(rows)
    province_codes = raw.iloc[:, 0].str.extract(r'\((\d{10})\)')[0]
    provinces = raw[province_codes.str.endswith('00000000')]
    if len(provinces) != 17 or frame.population.sum() != provinces.iloc[:, 1].sum() or frame.population_65_plus.sum() != provinces.iloc[:, 16:24].sum().sum():
        raise ValueError('Municipal totals must reconcile with the 17 provincial totals')
    frame.to_csv(DEST / 'population.csv', index=False, encoding='utf-8')
    manifest = dict(source='행정안전부 주민등록 인구통계 · 전체 시군구 · 2024년 12월',
        source_url='https://jumin.mois.go.kr/ageStatMonth.do', download_url=URL, parameters=PARAMS,
        raw_sha256=hashlib.sha256(raw_path.read_bytes()).hexdigest(), raw_rows=len(raw), matched_regions=len(frame),
        national_total=int(frame.population.sum()), national_age65=int(frame.population_65_plus.sum()),
        population_scope='주민등록 인구; 외국인 제외; 합계; 평가기간 내 인구 고정',
        mapping='앱 고정 경계 코드: 강원 42→51, 전북 45→52, 군위 47720→27720; 면적은 앱 경계 EPSG:5179 근사 면적',
        geography_sha256=hashlib.sha256((ROOT/'clicomap/data/static/sgg.geojson').read_bytes()).hexdigest(),
        density_method='총 주민등록인구 / 앱 경계 면적(km²); 밀도는 표시용이며 건강편익에 중복 곱하지 않음')
    (DEST/'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'{len(frame)} municipal regions matched; population, age 65+, approximate area and density saved.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--download', action='store_true')
    args = parser.parse_args()
    DEST.mkdir(parents=True, exist_ok=True)
    if args.download:
        import requests
        response = requests.post(URL, data=PARAMS, timeout=60)
        response.raise_for_status()
        (DEST/'mois_2024_12.csv').write_bytes(response.content)
    build()
