"""Frozen operation evidence and hindcast records for Samcheonpo."""

from csv import DictReader
from datetime import date, timedelta
from hashlib import sha256
import json
from math import isclose, isfinite
from statistics import fmean

from .paths import REPOSITORY


BUNDLE = REPOSITORY / 'data/coal_shutdown/2018-03-samcheonpo'
CASE_ID = 'samcheonpo-shutdown'
TITLE = '삼천포화력 1·2호기 가동중단'
QUESTION = '2018년 보령과 삼천포화력 가동중단의 풍향별 관측과 정책 효과를 비교 검증해줘.'
CHRONOLOGY_VERSION = 'shutdown-2018-pre-policy-baseline-v1'
PRE_POLICY_MONTHS = [['2018-01-01', '2018-01-31'], ['2018-02-01', '2018-02-28']]


def _read(name):
    return (BUNDLE / name).read_bytes().replace(b'\r\n', b'\n')


def load_monthly_stack():
    """Read the operator's group-level concentration means for context only."""
    report = json.loads(_read('operator-stack-monthly.json'))
    rows = report['rows']
    expected = {(f'2018-{month:02}', group) for month in range(3, 7) for group in ('1~4호기', '5~6호기')}
    if (report['grain'] != 'generator_group_monthly_mean_stack_concentration' or len(rows) != len(expected)
            or {(row['month'], row['unit_group']) for row in rows} != expected):
        raise ValueError('삼천포 월별 굴뚝 농도 원장의 집계 단위 또는 기간이 일치하지 않습니다.')
    return report


def load_dispatch_audit():
    """Load a separate proxy ledger without changing the sealed concentration results."""
    report = json.loads(_read('dispatch-audit.json'))
    contents = _read('dispatch-audit.csv')
    if (report['classification'] != 'inferred_anonymous_code_match_not_operator_daily_metering'
            or sha256(contents).hexdigest() != report['daily_proxy_sha256']):
        raise ValueError('삼천포 전력 출력 대조 원장의 출처 또는 식별값이 일치하지 않습니다.')
    rows = {row['date']: row for row in DictReader(contents.decode('utf-8').splitlines())}
    if len(rows) != report['policy_days']:
        raise ValueError('삼천포 전력 출력 대조 원장의 날짜 수가 일치하지 않습니다.')
    return report, rows


def load_chronology(samcheonpo, boryeong, spec):
    report = json.loads(_read('pre-policy-baseline.json'))
    sources = boryeong['source_sha256']
    expected = {
        'boryeong': {'daily': sources['original_daily_inputs'], 'hourly_era5': sources['era5_hourly'],
                    'pairs': boryeong['ledgers']['wind-pairs.csv']},
        'samcheonpo': {'daily': samcheonpo['ledgers']['inputs.csv'], 'hourly_era5': samcheonpo['hashes']['hourly_era5'],
                       'pairs': samcheonpo['ledgers']['pairs.csv']},
    }
    if (report['version'] != CHRONOLOGY_VERSION
            or any(report[key] != spec[key] for key in ('applied_fit', 'applied_holdout'))
            or report['baseline_fit'] != PRE_POLICY_MONTHS
            or PRE_POLICY_MONTHS[-1][-1] >= spec['policy'][0]
            or {key: row['input_sha256'] for key, row in report['cases'].items()} != expected
            or any(report['cases'][key]['holdout']['days'] != source['daily']['holdout']['days']
                   for key, source in (('boryeong', boryeong), ('samcheonpo', samcheonpo)))):
        raise ValueError('시행 전 기준 날짜 또는 가동중단 검증 원장 식별값이 일치하지 않습니다.')
    return report


def load_chronology_daily(report, spec, **originals):
    """Check each replayed series against the same dates, observations and archived MAE."""
    evidence = json.loads(_read('pre-policy-daily.json'))
    cases = evidence['cases']
    if (evidence['summary_sha256'] != sha256(_read('pre-policy-baseline.json')).hexdigest()
            or set(cases) != set(report['cases']) or set(cases) != set(originals)):
        raise ValueError('시행 전 기준 시계열의 비교 원장 또는 출처가 일치하지 않습니다.')
    start, end = spec['policy']
    holdout_start, holdout_end = spec['applied_holdout']
    fields = ('without', 'fixed', 'wind_adjusted')
    for key, rows in cases.items():
        same_period = [row for row in originals[key] if start <= row['date'] <= end]
        if [row['date'] for row in rows] != [row['date'] for row in same_period]:
            raise ValueError('시행 전 기준 시계열의 날짜가 기존 원장과 일치하지 않습니다.')
        for row, source in zip(rows, same_period, strict=True):
            if any(value is not None and (not isfinite(value) or value < 0)
                   for value in (row['observed'], *(row[field] for field in fields))):
                raise ValueError('시행 전 기준 시계열의 농도가 유효하지 않습니다.')
            matches = (row['observed'] is not None and isclose(row['observed'], float(source['observed']), abs_tol=1e-8)
                       if source['observed'] else row['observed'] is None)
            if not matches:
                raise ValueError('시행 전 기준 시계열의 관측이 기존 원장과 일치하지 않습니다.')
        eligible = [row for row in rows if holdout_start <= row['date'] <= holdout_end
                    and all(row[field] is not None for field in ('observed', *fields))]
        scores = report['cases'][key]['holdout']
        if len(eligible) != scores['days'] or any(
            not isclose(fmean(abs(row[field] - row['observed']) for row in eligible), scores['mae'][field], abs_tol=1e-8)
            for field in fields
        ):
            raise ValueError('시행 전 기준 시계열의 오차가 보관한 검증 결과와 일치하지 않습니다.')
    return cases


def load():
    protocol = _read('protocol.json')
    spec = json.loads(protocol)
    fact = json.loads(_read('published.json'))
    report = json.loads(_read('results.json'))
    raw = {name: _read(name) for name in ('inputs.csv', 'daily.csv', 'pairs.csv')}
    if (spec['version'] != report['version'] or sha256(protocol).hexdigest() != report['protocol_sha256']
            or spec['policy'] != fact['government_reported_shutdown']
            or report['ledgers'] != {name: sha256(content).hexdigest() for name, content in raw.items()}):
        raise ValueError('삼천포 검증 원장의 기간 또는 식별값이 일치하지 않습니다.')
    daily, pairs = (list(DictReader(raw[name].decode('utf-8').splitlines())) for name in ('daily.csv', 'pairs.csv'))
    dates = [(date(2018, 1, 1) + timedelta(days=offset)).isoformat() for offset in range(365)]
    if [row['date'] for row in daily] != dates:
        raise ValueError('삼천포 검증 원장 날짜가 일치하지 않습니다.')
    holdout_start, holdout_end = spec['applied_holdout']
    scored = [row for row in daily if holdout_start <= row['date'] <= holdout_end
              and all(row[field] for field in ('observed', 'without', 'fixed', 'wind_adjusted'))]
    if len(scored) != report['daily']['holdout']['days']:
        raise ValueError('삼천포 독립 검증 날짜 수가 일치하지 않습니다.')
    return spec, fact, report, daily, pairs
