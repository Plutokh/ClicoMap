"""Separate source-backed target absence, zero inventory, and missing inventory."""
import math
import numbers
from datetime import date
from urllib.parse import urlparse
from clicomap.scenarios.regional import POLICY_SECTORS, POLLUTANTS
from clicomap.scenarios.emission_inventory import complete_inventory


def _absence(e, code, year, policy_type, sectors):
    try:
        host = urlparse(e['source_url']).hostname or ''
        return (e.get('region') == code and type(e.get('year')) is int and e['year'] == year
            and e.get('policy_type') == policy_type and e.get('population') == 'all_policy_sources'
            and e.get('coverage_complete') is True and type(e.get('count')) is int and e['count'] == 0
            and set(e.get('sectors', [])) >= set(sectors)
            and date.fromisoformat(e['valid_from']) <= date(year, 1, 1)
            and date.fromisoformat(e['valid_to']) >= date(year, 12, 31)
            and (host.endswith('.go.kr') or host in ('kicox.or.kr', 'www.kicox.or.kr', 'kosis.kr'))
            and e['source_url'].startswith('https://')
            and len(e.get('source_sha256', '')) == 64 and all(c in '0123456789abcdef' for c in e['source_sha256']))
    except (ValueError, KeyError, TypeError):
        return False


def assess_targets(capss, targets, year, policy_type, pollutant, context=None):
    sectors, column = POLICY_SECTORS[policy_type], POLLUTANTS[pollutant]
    context = context or {}
    registry = {r['region']: r for r in context.get('regions', [])}
    reports = []
    for code in targets:
        stock = capss.loc[capss.year.eq(year)] if capss is not None and 'year' in capss else None
        rows = stock.loc[stock.sgg_code.eq(code) & stock.sector.isin(sectors)] if stock is not None and {'sgg_code', 'sector'} <= set(stock) else None
        invalid = rows is not None and (rows.sector.duplicated().any() or column in rows and any(
            isinstance(v, bool) or not isinstance(v, numbers.Real) or not math.isfinite(v) or v < 0
            for v in rows[column].dropna()))
        complete = stock is not None and complete_inventory(stock, [code], sectors, column)
        positive = rows is not None and column in rows and any(
            isinstance(v, numbers.Real) and not isinstance(v, bool) and math.isfinite(v) and v > 0
            for v in rows[column].dropna())
        source_present = rows is not None and any(
            isinstance(v, numbers.Real) and not isinstance(v, bool) and math.isfinite(v) and v > 0
            for c in POLLUTANTS.values() if c in rows for v in rows[c].dropna())
        evidence = [e for e in context.get('absence_evidence', []) if _absence(e, code, year, policy_type, sectors)]
        if evidence and rows is not None:
            invalid = invalid or any(isinstance(v, bool) or not isinstance(v, numbers.Real)
                or not math.isfinite(v) or v < 0
                for c in POLLUTANTS.values() if c in rows for v in rows[c].dropna())
        status = ('invalid' if invalid else 'conflict' if evidence and source_present else 'absent' if evidence
                  else 'zero_emissions' if complete and not positive else 'ready' if complete else 'missing')
        record = registry.get(code, {}) if policy_type == 'industrial_control' else {}
        missing = [s for s in sectors if stock is None or not complete_inventory(stock, [code], [s], column)]
        reports.append(dict(region=code, status=status, missing_sectors=missing,
            target_presence='absent' if status == 'absent' else 'present' if source_present else 'unknown',
            registry=record, evidence=evidence[0] if status == 'absent' else None))
    return reports


def readiness_message(report, year, pollutant):
    status = report['status']
    if status == 'absent':
        return f'{year}년 공식 자료에서 정책 대상 없음이 확인되어 배출 저감효과를 0으로 계산합니다.'
    if status == 'zero_emissions':
        return f'{year}년 {pollutant} 대상 부문의 보고 배출량이 모두 0이므로 배출 저감효과는 0입니다.'
    if status == 'invalid':
        return '대상 부문 배출자료에 중복 또는 잘못된 값이 있습니다. 대상 없음으로 처리하지 않습니다.'
    if status == 'conflict':
        return '대상 없음 근거와 양수 배출자료가 충돌합니다. 출처·기간·대상 범위를 확인해야 합니다.'
    if status == 'ready':
        return f'{year}년 {pollutant} 대상 부문 배출자료가 준비되어 있습니다.'
    found = report['target_presence'] == 'present'
    prefix = '배출 대상은 확인됐지만' if found else '정책 대상 없음이 확인되지 않았으며'
    return f'{prefix} {year}년 {pollutant} 배출자료가 부족합니다: ' + ', '.join(report['missing_sectors']) + '.'


def all_absent(reports):
    return bool(reports) and all(r['status'] == 'absent' for r in reports)


def absence_signature(reports):
    import hashlib
    import json
    evidence = sorted({json.dumps(r['evidence'], ensure_ascii=False, sort_keys=True) for r in reports})
    return hashlib.sha256(json.dumps(evidence, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()


def validate_automatic_claims(draft, capss, context):
    from .policy_actions import AUTO_NO_TARGET
    for plan, policies in draft['plans'].items():
        if plan == 'B' and not draft['b_enabled'] or plan == 'reference' and draft['reference_mode'] != 'planned':
            continue
        for p in policies:
            if p.get('assumption_note', '').startswith(AUTO_NO_TARGET):
                reports = assess_targets(capss, p['targets'], draft['base_year'], p['policy_type'], draft['pollutant'], context)
                if not all_absent(reports) or absence_signature(reports) not in p['assumption_note']:
                    raise ValueError('공식 대상 없음 자동 판별 근거가 현재 자료와 일치하지 않습니다. 정책을 다시 확인·저장하세요.')
