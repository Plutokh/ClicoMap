"""Offline, source-locked plant-level replay; not a causal policy coefficient.

Run from the repository root with .venv-policy/Scripts/python.exe.
Raw downloads are kept under ignored clicomap/data/raw; published extracts carry
source row numbers and hashes. No credentials, network calls or model writes.
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import re
from collections import defaultdict
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / 'data/plant_replay/namjeju_bio_2014'
RAW = ROOT / 'clicomap/data/raw/plant_replay_2026-09-24'
EMISSIONS = ROOT / 'clicomap/data/raw/public_collection_2026-09-09/industry/kospo_emissions_2010_2025.csv'
EMISSIONS_HASH = '8f43fa3b2144d39bb022030d0b768733ea8901275ed9558aa9834c0de854ef8d'
PLANT = '한국남부발전㈜남제주빛드림본부(기력)'
POLLUTANTS = {'황산화물 배출량': 'SOx', '질소산화물 배출량': 'NOx', '총먼지 배출량': 'total_dust'}
SOURCES = [
    dict(id='emissions', url='https://www.data.go.kr/data/15099713/fileData.do',
         title='한국남부발전 월별 대기오염물질 배출량; 기존 고정 원본',
         sha256=EMISSIONS_HASH, filename=EMISSIONS.name, encoding='cp949'),
    dict(id='kospo_2016_q3', url='https://kind.krx.co.kr/external/2016/11/14/001399/20161114002931/11013.htm',
         title='한국남부발전 2016년 3분기보고서', filename='kospo_2016_q3.html', encoding='utf-8',
         sha256='8e809642d54d5830512109caf32369a070866860d56d0dfb3e97cc0a3836f456',
         locator='II. 사업의 내용 / 나. 생산실적 및 가동률 / (1) 생산실적 / 남제주화력 행'),
    dict(id='kepco_2014_q3', url='https://kind.krx.co.kr/external/2014/11/14/001327/20141114002792/11013.htm',
         title='한국전력공사 2014년 3분기보고서', filename='kepco_2014_q3.html', encoding='utf-8',
         sha256='875500cf371c89d540cc0c72d999f51729a8f829e846320492fece5612cb7a97',
         locator='4. 한국남부발전(주) / 가. 생산실적 / 남제주화력 행'),
    dict(id='kospo_bio_2014', url='https://www.kospo.co.kr/bbs/kospo/95/100646/artclView.do',
         title='남부발전, 청정제주에 세계 최대 바이오발전소 운영 (2014-07-10)',
         filename='kospo_bio_2014.html', encoding='utf-8',
         sha256='141f50a309bf0bb6ddd310f67b803ab98d526e68ab6a86aed5ace1d1f522c9d1',
         locator='시험연소(~14.6.27), 사용전 검사(~14.7.1), 100MW 도입'),
]


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden = 0
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag in {'style', 'script'}:
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in {'style', 'script'}:
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden and data.strip():
            self.parts.append(data.strip())


def text_from_html(body):
    parser = VisibleText()
    parser.feed(body)
    return re.sub(r'\s+', ' ', ' '.join(parser.parts))


def locked_bytes(path, expected_hash):
    body = path.read_bytes()
    if hashlib.sha256(body).hexdigest() != expected_hash:
        raise ValueError(f'Source changed; review before use: {path.name}')
    return body


def extract_generation(text_2016, text_2014):
    """Select actual production, never the nearby production-capacity table."""
    section = re.search(r'나\. 생산실적 및 가동률 \(1\) 생산실적(.*?)\(2\) 가동률', text_2016)
    if not section or 'GWh' not in section[1]:
        raise ValueError('Missing actual generation section')
    section = section[1]
    if not re.search(r'2016년.*?2015년 2014년 2013년', section):
        raise ValueError('Unexpected generation year order')
    row = re.search(r'남제주화력 ([\d,.]+) ([\d,.]+) ([\d,.]+) ([\d,.]+) 남제주내연', section)
    if not row:
        raise ValueError('Thermal/internal-combustion boundary not found')
    actual = {y: float(v.replace(',', '')) for y, v in zip([2015, 2014, 2013], row.groups()[1:])}
    old = re.search(r'4\. 한국남부발전\(주\) 가\. 생산실적(.*?)나\. 당해사업년', text_2014)
    if not old or 'GWh' not in old[1] or '2014년 3분기 2013년 2012년' not in old[1]:
        raise ValueError('Missing 2012 reference generation section')
    row = re.search(r'남제주화력 ([\d,.]+) ([\d,.]+) ([\d,.]+) 남제주내연', old[1])
    if not row or float(row[2].replace(',', '')) != actual[2013]:
        raise ValueError('2013 generation does not reconcile across filings')
    actual[2012] = float(row[3].replace(',', ''))
    return [dict(plant_id='namjeju_thermal', year=y, generation_gwh=g,
                 generation_mwh=g * 1000, reporting_resolution_gwh=1,
                 source_id='kepco_2014_q3' if y == 2012 else 'kospo_2016_q3',
                 source_row_label='남제주화력', scope='thermal_plant_excludes_internal_combustion')
            for y, g in sorted(actual.items())]


def normalize_emissions(body):
    reader = csv.DictReader(body.decode('cp949').splitlines())
    expected = ['사업장명', '호기', '년월', *POLLUTANTS]
    if reader.fieldnames != expected:
        raise ValueError('Unexpected emissions schema')
    records, seen = [], set()
    for source_row, row in enumerate(reader, 2):
        if row['사업장명'] != PLANT or not ('2012-01' <= row['년월'] <= '2015-12'):
            continue
        key = (row['호기'], row['년월'])
        if key in seen:
            raise ValueError('Duplicate plant-unit-month')
        seen.add(key)
        if row['호기'] not in {'1', '2'} or not re.fullmatch(r'201[2-5]-(0[1-9]|1[0-2])', row['년월']):
            raise ValueError('Unexpected reported unit or month')
        for column, pollutant in POLLUTANTS.items():
            value = float(row[column])  # Blank is an error, not a zero.
            if not math.isfinite(value) or value < 0:
                raise ValueError('Invalid emission mass')
            records.append(dict(plant_id='namjeju_thermal', reported_unit_label=row['호기'],
                                month=row['년월'], pollutant=pollutant, reported_kg=value,
                                value_status='reported_positive' if value > 0 else 'zero_cause_unconfirmed',
                                physical_treated_unit_id='', source_id='emissions', source_row=source_row,
                                source_sha256=EMISSIONS_HASH))
    expected_keys = {(unit, f'{year}-{month:02}') for unit in ['1', '2']
                     for year in range(2012, 2016) for month in range(1, 13)}
    if seen != expected_keys:
        raise ValueError('Missing expected month or unit; cannot construct complete annual totals')
    return sorted(records, key=lambda r: (r['month'], r['reported_unit_label'], r['pollutant']))


def join_annual(emissions, generation):
    g = {r['year']: r for r in generation}
    if len(g) != len(generation):
        raise ValueError('Duplicate plant-year generation')
    grouped = defaultdict(list)
    for row in emissions:
        if row['plant_id'] != 'namjeju_thermal':
            raise ValueError('Plant mismatch')
        grouped[(int(row['month'][:4]), row['pollutant'])].append(row)
    out = []
    for (year, pollutant), rows in sorted(grouped.items()):
        if year not in g or g[year]['plant_id'] != 'namjeju_thermal':
            raise ValueError('Unmatched generation year or plant')
        if len({(r['month'], r['reported_unit_label']) for r in rows}) != 24 or len(rows) != 24:
            raise ValueError('Incomplete or duplicated annual emissions')
        mwh = g[year]['generation_mwh']
        if not math.isfinite(mwh) or mwh <= 0:
            raise ValueError('Annual generation must be positive')
        if any(r['value_status'] != 'reported_positive' for r in rows):
            raise ValueError('Unresolved zero/missing value; do not silently sum')
        kg = sum(r['reported_kg'] for r in rows)
        out.append(dict(plant_id='namjeju_thermal', year=year, pollutant=pollutant,
                        period_role={2012:'pre_reference', 2013:'pre_primary', 2014:'transition_excluded', 2015:'post'}[year],
                        reported_emissions_kg=kg, generation_mwh=mwh, intensity_kg_per_mwh=kg/mwh,
                        source_unit_month_count=len(rows), milestone_date='2014-07-01',
                        milestone_type='pre_use_inspection_completed_by',
                        actual_unit_operation_date='', policy_effect_validated=False, approved_for_model=False))
    if set(g) != {r['year'] for r in out}:
        raise ValueError('Unmatched emissions year')
    return out


def compare(annual, baseline=2013, post=2015):
    indexed = {(r['year'], r['pollutant']): r for r in annual}
    out = []
    for pollutant in sorted(POLLUTANTS.values()):
        a, b = indexed[(baseline, pollutant)], indexed[(post, pollutant)]
        e0, e1 = a['reported_emissions_kg'], b['reported_emissions_kg']
        g0, g1 = a['generation_mwh'], b['generation_mwh']
        i0, i1 = e0/g0, e1/g1
        # Exact sequential accounting identity, with baseline intensity held fixed.
        activity = (g1-g0)*i0
        intensity = g1*(i1-i0)
        if not math.isclose(activity + intensity, e1-e0, abs_tol=1e-7):
            raise ValueError('Decomposition does not reconcile')
        out.append(dict(baseline_year=baseline, post_year=post, pollutant=pollutant,
                        emissions_change_pct=100*(e1/e0-1), generation_change_pct=100*(g1/g0-1),
                        intensity_change_pct=100*(i1/i0-1), observed_change_kg=e1-e0,
                        activity_component_kg=activity, intensity_component_kg=intensity,
                        same_post_generation_baseline_intensity_kg=g1*i0,
                        attribution='descriptive_accounting_not_causal', approved_for_model=False))
    return out


def write_csv(name, rows):
    with (OUT/name).open('w', encoding='utf-8-sig', newline='') as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def write_json(name, value):
    (OUT/name).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+'\n', encoding='utf-8', newline='\n')


def build():
    text = {}
    for source in SOURCES[1:]:
        text[source['id']] = text_from_html(locked_bytes(RAW/source['filename'], source['sha256']).decode('utf-8'))
    event_text = text['kospo_bio_2014']
    if not all(token in event_text for token in ['14.6.27', '14.7.1', '100MW', '시험연소', '사용전 검사']):
        raise ValueError('Intervention milestones missing')
    emission_bytes = locked_bytes(EMISSIONS, EMISSIONS_HASH)
    original_row_count = len(list(csv.DictReader(emission_bytes.decode('cp949').splitlines())))
    emissions = normalize_emissions(emission_bytes)
    generation = extract_generation(text['kospo_2016_q3'], text['kepco_2014_q3'])
    annual = join_annual(emissions, generation)
    changes = compare(annual)
    sensitivity = compare(annual, baseline=2012)
    pretrend = compare(annual, baseline=2012, post=2013)
    OUT.mkdir(parents=True, exist_ok=True)
    for name, rows in [('emissions_unit_month.csv', emissions), ('generation_year.csv', generation),
                       ('annual_panel.csv', annual), ('comparison_2013_2015.csv', changes),
                       ('sensitivity_2012_2015.csv', sensitivity), ('pretrend_2012_2013.csv', pretrend)]:
        write_csv(name, rows)
    write_json('sources.json', SOURCES)
    write_json('intervention.json', dict(case_id='KR-NAMJEJU-BIO-2014', plant_id='namjeju_thermal',
        policy='B-C heavy oil to bio-heavy-oil pilot adoption', intervention_capacity_mw=100,
        analysis_scope='whole 200 MW thermal plant; reported units 1 and 2 pooled',
        physical_treated_unit_id=None, actual_unit_operation_date=None,
        milestones=[dict(date='2014-06-27', type='test_combustion_completed_by'),
                    dict(date='2014-07-01', type='pre_use_inspection_completed_by'),
                    dict(date='2014-07-10', type='operator_announcement')],
        source_id='kospo_bio_2014', primary_pre_year=2013, transition_year_excluded=2014, post_year=2015,
        fuel_share_by_unit_month=None, policy_effect_validated=False, approved_for_model=False))
    checks = dict(source_hashes_verified=4, original_emissions_rows=original_row_count,
        selected_unit_months=len(emissions)//3, selected_pollutant_rows=len(emissions),
        expected_months=48, observed_months=len({r['month'] for r in emissions}),
        reported_units=['1','2'], missing_unit_months=0, duplicate_unit_months=0,
        unresolved_zero_cells=0, generation_years=len(generation), annual_join_rows=len(annual),
        cross_filing_2013_generation_gwh=1312, transition_year_excluded_from_comparison=True,
        decomposition_residual_max_kg=max(abs(r['observed_change_kg']-r['activity_component_kg']-r['intensity_component_kg']) for r in changes),
        descriptive_replay_complete=True, causal_policy_effect_identified=False,
        intervention_day_resolution='completion milestones only; no unit-level operating log',
        approved_for_model=False)
    write_json('validation.json', checks)
    files = sorted(p for p in OUT.iterdir() if p.suffix in {'.csv','.json'} and p.name != 'manifest.json')
    write_json('manifest.json', {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in files})
    return dict(validation=checks, annual=annual, comparison=changes, sensitivity=sensitivity, pretrend=pretrend)


if __name__ == '__main__':
    print(json.dumps(build(), ensure_ascii=True, indent=2))
