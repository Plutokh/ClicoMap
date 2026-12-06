"""Audit a saved policy's boundaries and calculate a distinct cargo-handling change."""

from calendar import monthrange
from datetime import date
from math import isfinite

from clicomap.scenarios.emission_inventory import SPECIES


DIRECT = '현장 직접 배출'
UPSTREAM = '전력 공급 배출'
CONSTRAINTS = {
    'scope':'시설·활동·물질·기간', 'overlap':'공동 배출원·중복 감축',
    'budget':'공공 예산 상한과 가격 기준', 'private':'민간 부담 상한',
    'effect':'우선 물질·최소 감축량', 'execution':'실행 물량·일정·충전 여력',
}
HARBOR = {
    'fuel_l':('줄어드는 경유','L'), 'grid_kwh':('늘어나는 소비단 전력','kWh'),
    'fuel_factor':('장비의 경유 배출계수','g/L'), 'grid_factor':('소비단 전력 배출계수','g/kWh'),
}
COST = {'public':('공공 집행비','원'), 'private':('민간 순부담','원')}


def _month_end(month):
    year, part = (int(token) for token in month.split('-'))
    return date(year,part,monthrange(year,part)[1]).isoformat()


def _comparison_state(doc):
    from .integrated_policy import operating_dates, window
    from .policy_demo import SERVICES
    from clicomap.scenarios.regional import POLICY_SECTORS

    request = doc['request']
    dates = [day.isoformat() for day in window(request)]
    primary = doc['primary_pollutant']
    candidates = {item['id']:item for item in doc['candidates']}
    rows = []
    for raw in request['candidates']:
        if raw['id']=='baseline':
            continue
        candidate = candidates[raw['id']]
        sectors = POLICY_SECTORS[SERVICES[raw['policy']]['engine']]
        applied = operating_dates(request,raw)
        scope = dict(name=raw['name'],sources=sectors,window=[applied[0].date().isoformat(),applied[-1].date().isoformat()],
                     active_days=len(applied),pollutants=candidate['assessed_species'],primary=primary,
                     reduction=candidate['reductions'][primary],unit='t',basis=request['boundary_note'])
        ledger = next((row for row in doc['species_ledger'] if row['candidate_id']==raw['id'] and row['pollutant']==primary),None)
        if ledger:
            scope['effect_source'] = ledger['source']
            if ledger['method']=='activity_factors':
                flows = raw['effects'][primary]['flows']
                scope['sources'] = [f"{row['location']} · {row['id']} · "+(DIRECT if row['scope']=='onsite' else '상류 배출') for row in flows]
            if ledger['reference_tonnes'] is not None and ledger['scenario_tonnes'] is not None:
                scope['before'],scope['after'] = ledger['reference_tonnes'],ledger['scenario_tonnes']
        rows.append(scope)
    sources = [dict(name='정책 산정',basis='저장된 조건부 예상값',detail=request['source_note']),
               dict(name='기준 배출 목록',basis=f"{request['base_year']}년 입력 재고 · 추정 통계",detail=request['boundary_note'])]
    if doc.get('baseline') and (inventory:=doc['versions'].get('integrated_inventory')):
        sources[-1]['detail'] = f"{inventory.get('year',request['base_year'])} · "+str(inventory.get('source','공개 재고 원장'))
    constraints = {
        'scope':'저장된 지역·기간·물질과 부문 범위를 대조했습니다.',
        'budget':f"저장 기준 {request['budget_million']:g}백만원 · {request['price_year']}년 가격 · 총지출 한도" if request['budget_million'] is not None else '저장 계산의 상한 미지정',
        'effect':'최소 목표 '+', '.join(f'{name} {value:g}t' for name,value in request['minimum_tonnes_by_pollutant'].items()) if request.get('minimum_tonnes_by_pollutant') else f'대표 물질 {primary} · 최소 목표 미지정',
    }
    ranked = [item['name'] for item in doc['candidates'] if item['id'] in doc['best_ids']]
    return dict(rows=rows,dates=dates,primary=primary,constraints=constraints,ranked=ranked,sources=sources,
                price_year=request['price_year'])


def _pathway_state(result):
    doc = result['document']
    request = doc['request']
    dates = [request['start']+'-01',_month_end(doc['monthly'][-1]['month'])]
    sources = [dict(name='정책 산정',basis='저장된 기간별 조건부 예상값',detail=result['title'])]
    if context:=result.get('observation_context'):
        month_rows = [row for row in context['monthly'] if row['valid_days']>0]
        if month_rows:
            source = context['source']
            coverage = f"{month_rows[0]['month']}~{month_rows[-1]['month']} · 유효일 {sum(row['valid_days'] for row in month_rows)}일"
            detail = ' · '.join(part for part in (coverage,source.get('dataset'),source.get('basis')) if part)
            sources.append(dict(name='지역 과거 PM2.5',basis='저장된 관측 집계',detail=detail))
        else:
            sources.append(dict(name='지역 과거 PM2.5',basis='저장 원장에서 관측 집계 확인 필요',detail=context['reason']))
    for entry in request.get('observations',[]):
        basis = '관측으로 저장된 입력' if entry['basis']=='observed' else '시나리오로 저장된 입력'
        sources.append(dict(name=entry['indicator'],basis=basis,detail=entry['source']))
    rows = []
    for raw in request['policies']:
        cases = [set(case) for case in raw['effects_annual_kg'].values()]
        pollutants = set.intersection(*cases) if cases else set()
        rows.append(dict(name=raw['name'],sources=[raw.get('domain','상세 배출원 확인 필요')],window=dates,
                         active_days=None,pollutants=sorted(pollutants),primary=request['goal'],reduction=None,unit='kg',
                         basis='기록의 계획 평가창 · 실제 가동은 월별 원장',effect_source=raw.get('effect_basis','')))
    return dict(rows=rows,dates=dates,primary=request['goal'],constraints={'scope':'저장된 월별 계획 평가창'},ranked=[],sources=sources,price_year=None)


def can_review(result):
    return bool(result and (result.get('kind')=='comparison' and result.get('document',{}).get('kind')=='integrated_policy_comparison'
                            or result.get('kind')=='pathway' and result.get('document',{}).get('model') in
                            ('monthly_policy_pathways_v1','monthly_policy_pathways_v2')))


def review_result(result):
    from clicomap.assistant.conversation_models import validate_result

    if not can_review(result):
        return None
    validate_result(result)
    return _comparison_state(result['document']) if result['kind']=='comparison' else _pathway_state(result)


def evaluate(fields, prior):
    window = fields.get('window')
    if window:
        try:
            start,end = map(date.fromisoformat,window)
        except ValueError:
            raise ValueError('시작일과 종료일을 실제 달력 날짜로 입력해 주세요.') from None
        if start>end:
            raise ValueError('평가 종료일이 시작일보다 빠릅니다.')
    else:
        window = prior['dates'] if prior else None
    if fields.get('species') and fields['species'] not in SPECIES:
        raise ValueError('직접 배출 물질을 확인해 주세요.')
    species = fields['species'] or fields['harbor_species'] or (prior['primary'] if prior else None)
    values = fields['harbor']
    for value in [*values.values(),*fields['cost'].values()]:
        if type(value) not in (float,int) or not isfinite(value) or not 0<=value<=1e15:
            raise ValueError('항만 활동량·비용·배출계수에는 0 이상의 수치와 단위가 필요합니다.')
    def component(first,second):
        return values[first]*values[second]/1000 if {first,second}<=values.keys() and fields['harbor_species']==species else None

    onsite = component('fuel_l','fuel_factor')
    supply = component('grid_kwh','grid_factor')
    net = onsite-supply if fields['harbor_added'] and fields['same_work'] and window and None not in (onsite,supply) else None
    return dict(window=window,species=species,onsite=onsite,supply=supply,net=net)
