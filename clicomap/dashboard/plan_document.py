"""Portable planning documents and immutable calculation snapshots (no UI state)."""
from copy import deepcopy
from datetime import date, datetime, timezone
from hashlib import sha256
from html import escape
import json
import math

from clicomap.scenarios.regional import PolicyScenario, POLLUTANTS
from clicomap.scenarios.policy_catalog import validate_project_policy

SCHEMA_VERSION = 5
PLAN_KEYS = ('reference', 'A', 'B')
RESEARCH_PERIOD = 'source_model_representative_four_months'


def fingerprint(value):
    return sha256(dumps(value).encode('utf-8')).hexdigest()


def dumps(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def new_draft(workflow, region, base_year=2023, project_kind=None):
    year = min(max(date.today().year, base_year + 1), base_year + 5)
    kind = project_kind or ('research' if workflow == 'research' else 'legacy')
    draft = dict(name='우리 지역 저감대책 비교', workflow=workflow, region=region,
                project_kind=kind, end_year=year,
                reference_mode='none', plans={key: [] for key in PLAN_KEYS},
                reductions={key: 0.0 for key in PLAN_KEYS}, b_enabled=False,
                year=min(max(date.today().year, base_year + 1), base_year + 5),
                period_mode='annual', start=f'{base_year + 1}-01-01', end=f'{base_year + 1}-12-31',
                base_year=base_year, pollutant='NOx', activity=0.0, factor=0.0,
                background='공통 외부 조건 · 국외 유입량 미추정',
                max_km=180.0, decay_km=70.0, spill=0.35, sensitivity=None,
                input_note='', example=False)
    if kind == 'long_term':
        draft.update(name='우리 지역 장기 저감 계획', period_mode='multi_year', end_year=min(year + 2, base_year + 5))
    elif kind == 'short_term':
        draft.update(name='우리 지역 단기 저감 실행', period_mode='custom', start=f'{year}-01-01', end=f'{year}-01-07')
    return draft


def document_mode(draft):
    kind = draft.get('project_kind', 'legacy')
    return kind if kind in ('long_term', 'short_term') else draft['workflow']


def evaluation_window(draft):
    if draft['period_mode'] == 'multi_year':
        return f"{draft['year']}-01-01", f"{draft['end_year']}-12-31"
    if draft['period_mode'] == 'annual':
        return f"{draft['year']}-01-01", f"{draft['year']}-12-31"
    return draft['start'], draft['end']


def period_label(draft):
    if draft['workflow'] == 'research':
        return '공개 모형 대표 4개월 평균'
    start, end = evaluation_window(draft)
    if draft.get('project_kind') in ('long_term', 'short_term'):
        return f'{start} ~ {end} 누적' if draft['project_kind'] == 'long_term' else f'{start} ~ {end} 시행기간'
    return f"{draft['year']}년 연평균" if draft['period_mode'] == 'annual' else f'{start} ~ {end} 평균'


def _number(value, low, high, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'{label}: {low}~{high} 범위의 숫자가 필요합니다.')


def validate_draft(draft, codes, receptor_ids):
    if not isinstance(draft, dict) or draft.get('workflow') not in ('research', 'emissions'):
        raise ValueError('지원하지 않는 비교 유형입니다.')
    expected = set(new_draft(draft['workflow'], ''))
    # Original v3/v4 drafts and calculation inputs keep their exact signed shape.
    if 'project_kind' not in draft and 'end_year' not in draft:
        expected -= {'project_kind', 'end_year'}
    if set(draft) != expected:
        raise ValueError('계획의 필수 항목이 없거나 알 수 없는 항목이 있습니다.')
    kind = draft.get('project_kind', 'legacy')
    if kind not in ('research', 'legacy', 'long_term', 'short_term') or (kind in ('long_term', 'short_term') and draft['workflow'] != 'emissions'):
        raise ValueError('프로젝트 유형을 확인해 주세요.')
    if not isinstance(draft['name'], str) or not 1 <= len(draft['name'].strip()) <= 120:
        raise ValueError('계획 이름은 1~120자로 입력해 주세요.')
    for key in ('input_note', 'background'):
        if not isinstance(draft[key], str) or len(draft[key]) > 4000:
            raise ValueError(f'{key}: 설명이 너무 길거나 올바른 문자가 아닙니다.')
    if not draft['background'].strip():
        raise ValueError('공통 외부 조건의 이름을 입력해 주세요.')
    if draft['reference_mode'] not in ('none', 'planned') or type(draft['b_enabled']) is not bool or type(draft['example']) is not bool:
        raise ValueError('기준 또는 대안 상태를 확인해 주세요.')
    if draft['region'] not in (receptor_ids if draft['workflow'] == 'research' else codes):
        raise ValueError('이 파일의 결과 지역은 현재 지원 범위에 없습니다.')
    if not isinstance(draft['reductions'], dict) or set(draft['reductions']) != set(PLAN_KEYS):
        raise ValueError('기준/A/B의 감축률이 모두 필요합니다.')
    for value in draft['reductions'].values():
        _number(value, 0, 30, '충남 산업부문 감축률 (%)')
    if not isinstance(draft['plans'], dict) or set(draft['plans']) != set(PLAN_KEYS):
        raise ValueError('기준/A/B의 정책 목록이 모두 필요합니다.')
    for records in draft['plans'].values():
        if not isinstance(records, list) or len(records) > 100:
            raise ValueError('각 계획에는 최대 100개 정책을 저장할 수 있습니다.')
        for record in records:
            if not isinstance(record, dict):
                raise ValueError('정책 항목의 형식이 올바르지 않습니다.')
            policy = PolicyScenario(**record)
            policy.validate(codes)
            validate_project_policy(kind, policy)
    for key in ('year', 'base_year'):
        if type(draft[key]) is not int or not 2000 <= draft[key] <= 2100:
            raise ValueError('평가연도 또는 기준연도를 확인해 주세요.')
    if 'end_year' in draft and (type(draft['end_year']) is not int or not 2000 <= draft['end_year'] <= 2100):
        raise ValueError('평가 종료연도를 확인해 주세요.')
    if draft['pollutant'] not in POLLUTANTS or draft['period_mode'] not in ('annual', 'custom', 'multi_year'):
        raise ValueError('배출물질 또는 기간 단위를 확인해 주세요.')
    if ((kind == 'long_term' and draft['period_mode'] != 'multi_year')
            or (kind == 'short_term' and draft['period_mode'] != 'custom')
            or (draft['period_mode'] == 'multi_year' and kind != 'long_term')):
        raise ValueError('프로젝트 유형과 평가기간 단위가 다릅니다.')
    for key, low, high in [('activity', -30, 30), ('factor', -30, 30), ('max_km', 10, 500),
                           ('decay_km', 10, 200), ('spill', 0, 1)]:
        _number(draft[key], low, high, key)
    sensitivity = draft['sensitivity']
    if sensitivity is not None:
        if not isinstance(sensitivity, list) or len(sensitivity) != 3:
            raise ValueError('수동 계수는 낮음·기준·높음 세 값이 필요합니다.')
        for value in sensitivity:
            _number(value, 0, 1e6, '수동 계수')
        if sensitivity != sorted(sensitivity):
            raise ValueError('수동 계수를 낮음 ≤ 기준 ≤ 높음 순서로 입력해 주세요.')
    for value in (draft['start'], draft['end']):
        if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
            raise ValueError('날짜는 YYYY-MM-DD 형식이어야 합니다.')
    if draft['workflow'] == 'emissions':
        start, end = map(date.fromisoformat, evaluation_window(draft))
        limit = 30 if kind == 'short_term' else 366
        if start > end or (kind != 'long_term' and (end - start).days >= limit):
            raise ValueError(f'평가기간은 시작일 이후 최대 {limit}일까지 선택해 주세요.')
        if not draft['base_year'] < start.year <= end.year <= draft['base_year'] + 5:
            raise ValueError('평가기간은 배출 기준연도 다음 해부터 5년 이내여야 합니다.')
    return deepcopy(draft)


def make_document(draft, calculation=None, created_at=None):
    return dict(schema_version=SCHEMA_VERSION, application='ClicoMap',
                created_at=created_at or now(), saved_at=now(),
                draft=deepcopy(draft), calculation=deepcopy(calculation))


def migrate_v3(old, codes):
    """Keep legacy complete packages, dates and manual assumptions, without inventing results."""
    required = {'policies', 'reference_policies', 'base_year', 'evaluation_date', 'pollutant'}
    if not required <= set(old):
        raise ValueError('이전 형식 파일에 정책·기준연도·평가일·물질이 필요합니다.')
    targets = [c for p in old['policies'] for c in p['targets']]
    d = new_draft('emissions', targets[0] if targets else codes[0], old['base_year'])
    d['plans'].update(A=deepcopy(old['policies']), reference=deepcopy(old['reference_policies']))
    d['reference_mode'] = 'planned' if old['reference_policies'] else 'none'
    d['year'] = date.fromisoformat(old['evaluation_date']).year
    window = old.get('evaluation_period') or {'start': old['evaluation_date'], 'end': old['evaluation_date']}
    d.update(period_mode='custom', start=window['start'], end=window['end'])
    pathway = old.get('reference_pathway', {})
    d.update(activity=pathway.get('activity_growth_pct', 0.), factor=pathway.get('emission_factor_growth_pct', 0.))
    for old_key, key in [('pollutant', 'pollutant'), ('sensitivity', 'sensitivity'),
                         ('spillover_ratio', 'spill'), ('max_km', 'max_km'), ('decay_km', 'decay_km'),
                         ('background_case', 'background')]:
        if old_key in old:
            d[key] = old[old_key]
    return make_document(d)


def parse_document(raw, codes, receptor_ids):
    if len(raw) > 8_000_000:
        raise ValueError('계획 파일은 8MB 이하로 선택해 주세요.')
    try:
        document = json.loads(raw)
        if not isinstance(document, dict):
            raise ValueError('계획 JSON의 최상위 항목은 객체여야 합니다.')
        legacy = document.get('schema_version') == 3
        if legacy:
            document = migrate_v3(document, codes)
        elif document.get('schema_version') not in (4, SCHEMA_VERSION) or document.get('application') != 'ClicoMap':
            raise ValueError('지원하지 않는 파일 버전입니다. ClicoMap 계획 JSON(v5/v4) 또는 이전 설정 JSON(v3)을 선택해 주세요.')
        for key in ('created_at', 'saved_at'):
            datetime.fromisoformat(document[key])
        validate_draft(document['draft'], codes, receptor_ids)
        calculation = document.get('calculation')
        if calculation is not None:
            validate_draft(calculation['input'], codes, receptor_ids)
            if calculation['input']['workflow'] != document['draft']['workflow']:
                raise ValueError('저장된 결과와 계획의 비교 유형이 다릅니다.')
            if not isinstance(calculation['versions'], dict) or not isinstance(calculation['records'], list):
                raise ValueError('저장된 결과의 자료 버전 또는 표가 올바르지 않습니다.')
            if not isinstance(calculation['versions'].get('response_model'), str):
                raise ValueError('저장된 결과의 모델 버전이 없습니다.')
            if not isinstance(calculation.get('conditions'), list) or any(not isinstance(c, str) for c in calculation['conditions']):
                raise ValueError('저장된 결과의 적용 조건을 확인해 주세요.')
            if len(calculation['records']) > 2500 or not isinstance(calculation['calculated_at'], str):
                raise ValueError('저장된 결과의 크기 또는 계산 시각이 올바르지 않습니다.')
            if datetime.fromisoformat(calculation['calculated_at']).tzinfo is None:
                raise ValueError('계산 시각에 시간대 정보가 필요합니다.')
            for row in calculation['records']:
                if not isinstance(row, dict) or row.get('plan') not in ('A', 'B') or row.get('region') not in (receptor_ids if document['draft']['workflow'] == 'research' else codes):
                    raise ValueError('저장된 결과의 대안 또는 지역이 올바르지 않습니다.')
                required = ('delta_pm25', 'guard') if document['draft']['workflow'] == 'research' else ('delta_emission_tpy', 'reference_emission_tpy', 'scenario_emission_tpy', 'neighbor_emission_exposure_tpy', 'weather_fallback_fraction')
                for key in required:
                    if key not in row or (row[key] is not None and (type(row[key]) not in (int, float) or not math.isfinite(row[key]))):
                        raise ValueError('저장된 결과에 필요한 숫자·단위가 없거나 올바르지 않습니다.')
                if document['draft']['workflow'] == 'research' and (row['delta_pm25'] is None or row['guard'] is None or row['guard'] <= 0):
                    raise ValueError('농도 결과와 설계상 차이 기준을 확인해 주세요.')
                if document['draft']['workflow'] == 'emissions' and (type(row.get('targeted')) is not bool or row['weather_fallback_fraction'] is None or not 0 <= row['weather_fallback_fraction'] <= 1 or row['neighbor_emission_exposure_tpy'] is None):
                    raise ValueError('주변 영향 또는 기상 대체 기록을 확인해 주세요.')
            pairs = [(r['plan'], r['region']) for r in calculation['records']]
            expected_plans = ('A', 'B') if calculation['input']['b_enabled'] else ('A',)
            for plan in expected_plans:
                if (plan, calculation['input']['region']) not in pairs:
                    raise ValueError('저장된 내 지역 결과가 누락되었습니다.')
            if len(pairs) != len(set(pairs)) or set(p for p, _ in pairs) != set(expected_plans):
                raise ValueError('저장된 결과에 대안·지역이 중복되거나 계획과 다릅니다.')
            if calculation['input_hash'] != fingerprint(calculation['input']):
                raise ValueError('계산 입력과 저장된 기록이 일치하지 않습니다.')
            if calculation['input'].get('project_kind') in ('long_term', 'short_term'):
                from .project_document import validate_project_results
                validate_project_results(calculation, evaluation_window(calculation['input']))
        dumps(document)  # Reject NaN and Infinity, including inside imported metadata.
        return document, legacy
    except (KeyError, TypeError, OverflowError, RecursionError, json.JSONDecodeError) as exc:
        raise ValueError('계획 파일 형식을 읽을 수 없습니다. 원래 JSON 파일을 선택해 주세요.') from exc


def active_reference(draft):
    return draft['plans']['reference'] if draft['reference_mode'] == 'planned' else []


def research_comparisons(draft, curve):
    reference = draft['reductions']['reference'] if draft['reference_mode'] == 'planned' else 0.
    records = []
    for plan in ('A', 'B') if draft['b_enabled'] else ('A',):
        compared = curve.compare(reference / 100, draft['reductions'][plan] / 100)
        for row in compared['results']:
            records.append(dict(plan=plan, region=row['receptor_id'], delta_pm25=row['delta_ug_m3'],
                                guard=row['decision_difference_guard_ug_m3'],
                                interpolation_error=row['max_heldout_interpolation_error_ug_m3'],
                                delta_emission_tpy=None, emission_status='물질별 배출량 환산 미지원',
                                result_status='research_interpolation_checked',
                                policy_effect_validated=False))
    return records


def snapshot(draft, versions, records, conditions, series=None):
    result = dict(input=deepcopy(draft), input_hash=fingerprint(draft), versions=deepcopy(versions),
                calculated_at=now(), records=deepcopy(records), conditions=list(conditions),
                concentration_unit='µg/m³', emission_unit='t/년 상당',
                sign='alternative_minus_reference', policy_effect_validated=False)
    if series is not None:
        result.update(series=deepcopy(series), emission_unit='t over evaluation period',
                      series_resolution='annual' if draft['project_kind'] == 'long_term' else 'daily')
    return result


def is_stale(calculation, draft, versions):
    return bool(calculation and (calculation['input_hash'] != fingerprint(draft) or calculation['versions'] != versions))


def report_html(calculation, names):
    """Escape all user/file text; report exactly the last calculated inputs and results."""
    d = calculation['input']
    local = [r for r in calculation['records'] if r['region'] == d['region']]
    research = d['workflow'] == 'research'
    project = d.get('project_kind') in ('long_term', 'short_term')
    unit = 'µg/m³' if research else f"{d['pollutant']} " + ('t' if project else 't/년 상당')
    key = 'delta_pm25' if research else ('delta_emission_tonnes' if project else 'delta_emission_tpy')
    rows = ''.join(f'<tr><th>{escape(r["plan"])}안</th><td>{"미산출" if r[key] is None else format(r[key], "+.6g")} {escape(unit)}</td></tr>' for r in local)
    conditions = ''.join(f'<li>{escape(str(c))}</li>' for c in calculation['conditions'])
    if research:
        reference = d['reductions']['reference'] if d['reference_mode'] == 'planned' else 0.
        inputs = f'충남 Industry 감축률(원모형 재고 대비): 기준 {reference:g}% · A안 {d["reductions"]["A"]:g}%'
        if d['b_enabled']:
            inputs += f' · B안 {d["reductions"]["B"]:g}%'
    else:
        inputs = f'등록된 대책: 기준 {len(active_reference(d))}개 · A안 {len(d["plans"]["A"])}개'
        if d['b_enabled']:
            inputs += f' · B안 {len(d["plans"]["B"])}개'
    interpretation = ''
    if len(local) == 2 and all(r[key] is not None for r in local):
        difference = local[1][key] - local[0][key]
        interpretation = f'B안 − A안: {difference:+.6g} {unit}.'
        if research:
            guard = max(r['guard'] for r in local)
            interpretation += (f' 설계상 차이 구별 기준 {guard:g} µg/m³보다 작아 우열 판단이 어렵습니다.' if abs(difference) < guard else
                               f' 설계상 차이 구별 기준 {guard:g} µg/m³를 넘지만 실제 정책 우열을 검증한 것은 아닙니다.')
    return f'''<!doctype html><html lang="ko"><meta charset="utf-8"><title>{escape(d['name'])}</title>
<style>body{{font:15px/1.6 system-ui,sans-serif;max-width:880px;margin:32px auto;padding:0 24px;color:#18333d}}h1{{line-height:1.3}}h2{{font-size:18px}}table{{border-collapse:collapse;width:100%}}td,th{{border-bottom:1px solid #cbd5da;padding:10px;text-align:left}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;font:12px/1.6 system-ui}}.muted{{color:#536775;overflow-wrap:anywhere}}@media print{{body{{margin:0;max-width:none;font-size:12px}}details{{display:none}}}}</style>
<p class="muted">ClicoMap · {'연구용 조건부 농도 비교' if research else '가정 기반 배출 비교'}</p>
<h1>{escape(d['name'])}</h1><p>{escape(names.get(d['region'], d['region']))} · {escape(period_label(d))}<br>
비교 기준: {'추가 대책 없음' if d['reference_mode']=='none' else '예정 계획 유지'} · 계산 {escape(calculation['calculated_at'])}</p>
<table><tr><th>대안</th><th>내 지역의 기준 대비 변화</th></tr>{rows}</table>
<p>{escape(inputs)}<br>{escape(interpretation)}</p>
<p>음수는 감소, 양수는 증가입니다. 실제 정책효과 검증 결과가 아닙니다.</p>
<p>{'물질별 톤수·완전한 연평균·미래 절대농도는 제공하지 않습니다. 대안 차이가 설계 기준보다 작으면 우열 판단을 보류합니다.' if research else ('일별 배출 질량의 평가기간 합계입니다. 연간 자료를 균등 배분한 가정 기반 결과입니다.' if project else '연간 배출률의 평가기간 평균입니다.') + ' 농도 미산출은 변화 0을 뜻하지 않습니다. 주변 영향지표는 이동 질량이나 농도가 아닙니다.'}</p>
<h2>주요 조건</h2><ul>{conditions}</ul><p>{escape(d['input_note'])}</p>
<p class="muted">모델: {escape(calculation['versions']['response_model'])}<br>입력 기록: {escape(calculation['input_hash'])}</p>
<details><summary>입력과 자료 버전 전체 보기</summary><pre>{escape(dumps(d))}\n{escape(dumps(calculation['versions']))}</pre></details></html>'''
