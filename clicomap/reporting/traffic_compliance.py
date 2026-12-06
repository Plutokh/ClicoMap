"""Replay an equal-scope comparison of vehicle-restriction compliance scenarios."""

from calendar import isleap
from collections import Counter
from datetime import date
from math import isfinite

import pandas as pd

from clicomap.assistant.traffic_intake import active_schedule, calendar_label, compliance_activity_pct
from clicomap.data_access.capss_reference import select_reference
from clicomap.planning.integrated_policy import assess
from clicomap.scenarios.emission_inventory import SPECIES
from clicomap.scenarios.regional import POLICY_SECTORS

from .worked_model import EquationValue, _matched, _n as shown


KIND = 'traffic_compliance'
SCHEMES = {'plate': '같은 2부제 조건으로 비교', 'custom': '제한 비중을 직접 입력'}
WEEKS = {'weekdays': '평일만 시행', 'all': '매일 시행'}
PHYSICAL = {
    'traffic_coverage_pct': '도로배출 중 규제 대상 비중',
    'traffic_exempt_pct': '대상 중 면제 비중',
    'traffic_response_pct': '제한 차량 순주행 감소율',
}
CAPSS_URL = 'https://capss.air.go.kr/capss/emission/search.do?menuId=33'
PLATES_URL = 'https://www.air.go.kr/article/view.do?articleId=573&boardId=4&menuId=62'
SECTORS = POLICY_SECTORS['vehicle_restriction']
METHOD = '지역의 CAPSS 연간 배출을 실제 시행 날짜에 배분하고, 같은 규제 설계에서 준수율별 활동 감소를 곱합니다.'


def inventory_reference(resources, region, year=None, *, as_of_year=None):
    """Prefer matching official detail and retain the chosen source for report replay."""
    return select_reference(resources,region,SECTORS,year,as_of_year=as_of_year)


def assess_scenarios(fields, reference):
    rates = fields.get('rates',[])
    if len(rates)!=2 or len(set(rates))!=2 or any(not isfinite(rate) or not 0<=rate<=100 for rate in rates):
        raise ValueError('서로 다른 준수율 두 개를 0~100% 범위로 알려주세요.')
    if any(not isfinite(fields[key]) or not 0<=fields[key]<=100 for key in (*PHYSICAL,'restricted') if key in fields):
        raise ValueError('규제 대상·면제·제한 비중과 순주행 감소율은 0~100% 사이여야 합니다.')
    if fields.get('days',1) not in range(1,367) or fields.get('traffic_months',1) not in range(1,13):
        raise ValueError('시행 기간은 1~366일 또는 1~12개월로 알려주세요.')
    if any(not isfinite(fields[k]) or fields[k]<0 for k in ('budget','spend') if k in fields):
        raise ValueError('공통 예산과 지출은 0원 이상으로 알려주세요.')

    start, week = fields.get('start'),fields.get('traffic_week')
    scheme = fields.get('scheme')
    restricted = 50 if scheme=='plate' else fields.get('restricted') if scheme=='custom' else None
    if scheme=='plate' and fields.get('restricted') not in (None,50):
        raise ValueError('홀짝 2부제는 번호판 기준 제한 몫을 50%로 둡니다. 다른 비중은 직접 입력 방식으로 비교해 주세요.')
    activities = None
    if restricted is not None and all(key in fields for key in PHYSICAL):
        coverage, exempt, response = (fields[key] for key in PHYSICAL)
        activities = [compliance_activity_pct(restricted,coverage,exempt,rate,response) for rate in rates]
    schedule = None
    rule = fields.get('traffic_calendar')
    schedule_issue = None
    if start and (week or rule) and ('days' in fields or 'traffic_months' in fields) and not fields.get('traffic_recheck'):
        try:
            schedule = active_schedule(start,fields.get('days'),fields.get('traffic_months'),week,rule)
        except ValueError as error:
            if rule is None:
                raise
            schedule_issue = str(error)

    primary = fields.get('pollutant','NOx')
    work = dict(restricted=restricted,activities=activities,schedule=schedule,primary=primary,
                rows=[],calendar={},year=reference['year'],delta=None)
    if schedule_issue:
        work['schedule_issue'] = schedule_issue
    if not (activities is not None and schedule and reference['baseline']):
        return work
    calendar = Counter('366' if isleap(int(day[:4])) else '365'
                       for day in schedule['active_dates'])
    work['calendar'] = dict(sorted(calendar.items()))
    source = '동일 규제 대상·면제와 순주행 반응을 고정한 준수율 민감도.'
    candidates = [
        dict(id=str(index),name=f'준수율 {shown(rate)}%',policy='vehicle_restriction',source=source,
             active_days=len(schedule['active_dates']),active_dates=schedule['active_dates'],
             investment=None,operating=None,savings=None,
             effects={species:dict(method='shared_activity',reduction_pct=pct,source=source) for species in SPECIES})
        for index,(rate,pct) in enumerate(zip(rates,activities))
    ]
    request = dict(question='같은 차량 운행규제에서 준수율 두 가지 비교',region=fields['region'],region_name=fields['region_name'],
                   source_note='CAPSS 도로이동오염원 공표 소계',boundary_note=source,group='short',objective='max_reduction',
                   schedule_version='explicit_active_dates_v1',days=schedule['days'],years=1,start=start,
                   discount_pct=0,base_year=reference['year'],price_year=date.fromisoformat(start).year,
                   budget_million=None,primary_pollutant=primary,minimum_tonnes_by_pollutant={},confirmed=True,candidates=candidates)
    evaluated = assess(pd.DataFrame(reference['baseline']),request)
    ledgers = [{row['pollutant']:row for row in evaluated['species_ledger'] if row['candidate_id']==str(i)} for i in range(2)]
    for species in SPECIES:
        a,b = (ledger[species] for ledger in ledgers)
        reduced = [None if row['reduction_tonnes'] is None else row['reduction_tonnes']*1000 for row in (a,b)]
        change = None if None in reduced else reduced[1]-reduced[0]
        work['rows'].append(dict(species=species,annual=a['inventory_tpy'],reduced=reduced,delta=change))
        if species==primary:
            work['delta'] = change
    return work


START_PROMPT = '시행 시작일의 연·월·일을 알려주세요. 예를 들어 2027-01-04부터 7일 동안입니다.'


def missing(fields, work, reference):
    if not fields.get('scheme'):
        return ['scheme'],'어떤 운행규제를 비교할까요? 2부제 또는 규제 대상 중 제한하는 비중을 직접 정할 수 있습니다.',list(SCHEMES.values())
    required = [*(('restricted',) if work['restricted'] is None else ()),*PHYSICAL]
    if keys:=[key for key in required if key not in fields]:
        labels = dict(PHYSICAL,restricted='제한 비중')
        return keys,'두 경우에 공통으로 적용할 비율을 알려주세요. '+', '.join(labels[key] for key in keys)+'입니다.',[]
    if not fields.get('region'):
        return ['region'],'어느 시군구에서 시행하나요?',[]
    if fields.get('traffic_recheck'):
        return ['traffic_week'],'현재 일정의 요일·휴일 예외·시간대 조건을 이 산식에 적용할 수 없습니다. 평일 전체나 매일로 바꿔도 되는지 확인해 주세요.',list(WEEKS.values())
    has_duration = 'days' in fields or 'traffic_months' in fields
    if not fields.get('start') and not has_duration:
        return ['start','days'],'시행 시작일과 달력 기간을 알려주세요. 예를 들어 2027-01-04부터 7일 동안입니다.',[]
    if not fields.get('start'):
        return ['start'],START_PROMPT,[]
    if not has_duration:
        return ['days'],'시행할 달력 기간을 알려주세요. 예를 들어 7일 또는 한 달입니다.',[]
    if work.get('schedule_issue'):
        return ['traffic_week'],work['schedule_issue'],list(WEEKS.values())
    if not (fields.get('traffic_week') or fields.get('traffic_calendar')):
        return ['traffic_week'],'평일에만 시행할까요, 주말을 포함해 매일 시행할까요?',list(WEEKS.values())
    if not reference['baseline']:
        years = ', '.join(str(year) for year in reference['years'])
        if years and reference['year'] is None:
            return ['year'],f'시행 시작 연도 이전에 해당하는 도로배출 자료가 없습니다. 보유 기준연도는 {years}년입니다. 이 중 명시적으로 적용할 연도를 알려주세요.',[]
        return ['year'],('선택한 연도의 지역 도로배출 자료가 없습니다. 보유 배출 기준연도는 '+years+'년입니다.'
                         if years else '이 지역의 도로배출 기준자료를 불러오면 시행기간의 감축량을 계산할 수 있습니다.'),[]
    return [],None,[]


def build(fields, question, reference):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess_scenarios(fields,reference)
    rates = fields['rates']
    primary, activities = work['primary'],work['activities']
    inputs = [_input('비교 준수율',' · '.join(shown(rate)+'%' for rate in rates),'','사용자 시나리오')]
    for key,label in PHYSICAL.items():
        if key in fields:
            inputs.append(_input(label,fields[key],'%','사용자 시나리오'))
    if work['restricted'] is not None:
        inputs.append(_input('규제 대상 중 제한 비중',work['restricted'],'%',
            '공개 제도 설계 참고' if fields['scheme']=='plate' else '사용자 시나리오',
            '홀짝 번호판의 명목상 절반. 대상 차량이나 배출의 실제 제한 비중은 별도 조건.'))
    if fields.get('region'):
        inputs.append(_input('지역',fields['region_name'],'','사용자 입력'))
    if reference['baseline']:
        inputs.append(_input('도로이동오염원 배출 기준연도',reference['year'],'년','CAPSS 공표 산정값',
                             '사용자가 고른 기준연도' if 'year' in fields else '시행 시작 연도까지 보유 자료 중 최신 기준연도'))
        annual = next((row.get(SPECIES[primary]) for row in reference['baseline']),None)
        if annual is not None:
            inputs.append(_input(primary+' 연간 기준 배출량',annual,'t/년','CAPSS 공표 산정 소계',
                                 '도로이동오염원 · 도로 재비산먼지 제외'))
    if work['schedule']:
        rule = fields.get('traffic_calendar')
        detail = (calendar_label(rule,fields.get('traffic_week'),max_dates=366) if rule is not None
                  else '요일만 반영하며, 별도의 공휴일 제외를 적용하지 않은 달력')
        inputs.append(_input('실제 시행일수',len(work['schedule']['active_dates']),'일','시행 조건 환산',
                             detail))
    for key,label in (('budget','공통 예산 한도'),('spend','대안별 공통 지출 가정')):
        if key in fields:
            inputs.append(_input(label,fields[key],'원','사용자 시나리오'))

    metrics, table = [],[]
    summary = (f'준수율 {shown(rates[0])}%와 {shown(rates[1])}%를 비교합니다. '
               '같은 규제 범위와 날짜를 기준으로 준수율에 따른 배출량 차이를 계산합니다.')
    if activities is not None:
        description = f'두 경우의 도로부문 활동 감소율은 각각 {shown(activities[0])}%와 {shown(activities[1])}%입니다.'
        summary = description
        metrics.extend(_metric(f'준수율 {shown(rate)}%의 활동 감소율',activity,'%','같은 규제 조건에서의 추정')
                       for rate,activity in zip(rates,activities))
    for row in work['rows']:
        table.append({'물질':row['species'],'CAPSS 연간 소계(t/년)':row['annual'],
                      **{f'준수율 {shown(rate)}% 감축(kg)':value for rate,value in zip(rates,row['reduced'])},
                      '추가 감축(kg)':row['delta'],
                      '공표 상세 빈칸 수':reference['baseline'][0].get(SPECIES[row['species']]+'_blank_cells'),
                      '근거 상태':'공표 소계 × 활동 가정' if row['annual'] is not None else '해당 물질 공개 원장 미확보'})
        if row['species']==primary and row['delta'] is not None:
            lo,hi = row['reduced']
            summary = (f'{primary} 감축량은 준수율 {shown(rates[0])}%에서 {shown(lo)}kg, '
                       f'{shown(rates[1])}%에서 {shown(hi)}kg으로, 차이는 {shown(row["delta"])}kg입니다.')
            metrics = [_metric(f'{primary} 추가 감축',row['delta'],'kg','CAPSS 공표 배출 소계 × 준수율 시나리오'),
                       *(_metric(f'준수율 {shown(rate)}%의 {primary} 감축',value,'kg','같은 기간의 조건부 감축')
                         for rate,value in zip(rates,row['reduced']))]
    if work['rows'] and work['delta'] is None:
        summary += f' {primary}의 공개 소계가 비어 있어 해당 감축량은 보류했습니다. 확보된 물질은 표에서 볼 수 있습니다.'
    if 'budget' in fields:
        summary += f' 공통 예산 한도는 {shown(fields["budget"])}원입니다.'
        if 'spend' not in fields:
            summary += ' 실제 지출은 확인이 필요합니다.'
    if 'spend' in fields:
        summary += f' 각 대안의 지출은 {shown(fields["spend"])}원으로 가정합니다.'
        if 'budget' in fields:
            summary += ' 이 지출 가정은 예산 한도를 '+('충족합니다.' if fields['spend']<=fields['budget'] else '초과합니다.')
    sources = [{'title':'CAPSS 공식 도로이동오염원 통계','url':reference['version'].get('source_url') or CAPSS_URL}]
    if fields.get('scheme')=='plate':
        sources.append({'title':'국가미세먼지정보센터 공공 차량 2부제 안내','url':PLATES_URL})
    return _envelope(KIND,'차량 운행규제 준수율 비교',summary,metrics,[],inputs,
                     dict(method=METHOD,work=work,source_snapshot={'sources':sources}),
                     ['CAPSS 도로이동오염원 보고 소계에 연중 균등 배출을 적용한 예비 비교입니다. 도로 재비산먼지는 별도 부문입니다.',
                      '오염물질별 활동당 배출을 고정합니다. 우회·차량 대체·시간대별 배출·농도·건강편익은 별도 자료가 필요합니다.',
                      '예산 한도와 공통 지출 가정은 별개입니다. 준수율을 높이는 단속·홍보에 드는 비용은 이 계산에 반영되지 않습니다.'],
                     adapter_request=dict(fields=fields,question=question,reference=reference),
                     tables={'물질별 공표 배출과 감축량':table} if table else {})


def validate_result(result):
    request = result['adapter_request']
    if build(**request)!=result:
        raise ValueError('준수율 시나리오와 계산 기록이 일치하지 않습니다.')


def columns(result):
    fields,reference = (result['adapter_request'][key] for key in ('fields','reference'))
    work = result['document']['work']
    rates = fields['rates']
    decisions = ' · '.join(shown(rate)+'%' for rate in rates)
    inputs = [EquationValue('지역과 준수율',f"{fields.get('region_name','지역 확인 전')} · {decisions}")]
    if reference['baseline']:
        primary = work['primary']
        annual = reference['baseline'][0].get(SPECIES[primary])
        suffix = f' · {primary} {shown(annual)}t/년' if annual is not None else f' · {primary} 소계 미확보'
        inputs.append(EquationValue('공개 배출 기준',f"CAPSS {reference['year']}년 도로이동오염원"+suffix))
    if work['schedule']:
        schedule = work['schedule']
        detail = f"{fields['start']} ~ {schedule['end']} · 달력 {schedule['days']}일 · 실제 시행 {len(schedule['active_dates'])}일"
        if rule:=fields.get('traffic_calendar'):
            detail += ' · '+calendar_label(rule,fields.get('traffic_week'))
        inputs.append(EquationValue('시행 일정',detail))
    elif 'days' in fields or 'traffic_months' in fields:
        duration = f"{fields['days']}일" if 'days' in fields else f"{fields['traffic_months']}개월"
        inputs.append(EquationValue('시행 일정',f'달력 기간 {duration} · '+('시작일 '+fields['start'] if 'start' in fields else '시작일 확인 필요')))
    if work['restricted'] is not None:
        values = [f"{shown(work['restricted'])}% 제한"+(' · 2부제 공개 설계' if fields['scheme']=='plate' else '')]
        values.extend(f"{name} {shown(fields[key])}%" for key,name in zip(PHYSICAL,('대상','면제','순주행 감소')) if key in fields)
        inputs.append(EquationValue('같은 규제 조건',' · '.join(values)))
    if 'budget' in fields or 'spend' in fields:
        amounts = [f'{label} {shown(fields[key])}원' for key,label in (('budget','한도'),('spend','지출 가정')) if key in fields]
        inputs.append(EquationValue('공통 예산과 비용',' · '.join(amounts)))
    equations = []
    if work['activities'] is not None:
        coverage,exempt,response = (fields[key] for key in PHYSICAL)
        for rate,activity in zip(rates,work['activities']):
            factors = ' × '.join(shown(value/100) for value in (work['restricted'],coverage,100-exempt,rate,response))
            equations.append(EquationValue(f'준수율 {shown(rate)}% 활동 감소율',f'{factors} × 100% ≈ {shown(activity)}%'))
    if work['delta'] is not None:
        row = next(row for row in work['rows'] if row['species']==work['primary'])
        fraction = ' + '.join(f'{count}/{days}' for days,count in work['calendar'].items())
        difference = (work['activities'][1]-work['activities'][0])/100
        equations.append(EquationValue(work['primary']+' 감축량 차이',
             f"{shown(row['annual'])}t/년 × ({fraction}) × {difference:.8g} × 1,000 ≈ {shown(row['delta'])}kg"))
    outputs = [EquationValue(row['label'],f"{shown(row['value'])} {row['unit']}") for row in result['metrics']]
    if prompt:=missing(fields,work,reference)[1]:
        outputs.append(EquationValue('추가 입력',prompt))
    return inputs,equations or [EquationValue('공통 활동 감소율','제한 비중 × 대상 비중 × (1 − 면제율) × 준수율 × 순주행 감소율')],outputs


def summary_columns(result,full):
    """Put each saved compliance result beside its numeric substitution."""
    fields = result['adapter_request']['fields']
    work = result['document']['work']
    rates,activity = fields['rates'],work['activities']
    if work['delta'] is None or activity is None:
        return full
    metrics = result['metrics']
    row = next(item for item in work['rows'] if item['species']==work['primary'])
    annual = row['annual']
    fractions = list(work['calendar'].items())
    share = sum(count/int(length) for length,count in fractions)
    fraction = ' + '.join(f'{count}/{length}' for length,count in fractions) or '0'
    schedule = work['schedule']
    period = f"{fields['start']}~{schedule['end']} · 실제 시행 {len(schedule['active_dates'])}일"
    baseline = f"CAPSS {work['year']}년 {shown(annual)}t/년"
    operands = [f'{period} · {baseline} · 활동 감소율 {shown(activity[0])}% / {shown(activity[1])}%']
    coverage,exempt,response = (fields[key] for key in PHYSICAL)
    for rate,percent in zip(rates,activity,strict=True):
        factors = ' × '.join(shown(value/100,6) for value in (work['restricted'],coverage,100-exempt,rate,response))
        operands.append(f'{factors} = {shown(percent)}% · '+baseline)
    coeffs = [activity[1]-activity[0],*activity]
    inputs,equations,outputs = [],[],[]
    for metric,basis,coefficient in zip(metrics,operands,coeffs,strict=True):
        label = metric['label']
        expression = f'{shown(annual)} × ({fraction}) × {shown(coefficient,8)} ÷ 100 × 1,000'
        checked = _matched(label,expression,annual*share*coefficient/100*1000,metric['value'],metric['unit'],3)
        inputs.append(EquationValue(label,basis))
        equations.append(EquationValue(label,checked.expression+' ≈ '+checked.analysis_value))
        outputs.append(EquationValue(label,checked.analysis_value))
    return inputs,equations,outputs
