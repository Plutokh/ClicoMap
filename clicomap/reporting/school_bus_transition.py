"""Render fiscal, activity and direct emission results from the same worked values."""

from decimal import Decimal

from clicomap.planning.school_bus_transition import (
    ARMS, CAPSS, CAPSS_DIESEL, EV_CEILING, EV_LARGE_MAX, EV_NOTICE, EV_PLAN, LPG_GRANT, LPG_NOTICE, LPG_PLAN,
    SCHOOL, SPECS, YEAR_GUIDANCE, assess, incheon,
)
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'school_bus_transition'
TITLE = '통학버스 LPG·전기차 교체 비교'
METHOD = '교체 대수와 대당 구매가·보조금을 각각 곱합니다. 직접 NOx 감축은 학교 운행거리와 교체 전후 배출계수의 차이로 계산합니다.'


def _number(value):
    literal = f'{Decimal(str(value)):,f}'
    return literal.rstrip('0').rstrip('.') if '.' in literal else literal


def _proof(fields,work):
    records = {}

    def add(key,label,value,unit,expression,basis):
        sign = '=' if value==round(value,6) and abs(value)>=1 or value==0 else '≈'
        records[key] = dict(label=label,value=value,unit=unit,expression=f'{expression} {sign} {n(value)} {unit}',basis=basis)

    travel = work['travel']
    factor_expressions = {}
    for key,value in work['factors'].items():
        if reference:=work['computed'].get(key):
            formula = f"{_number(reference['coefficient'])} × {_number(fields['speed'])}^({_number(reference['exponent'])})"
            factor_expressions[key] = f'({formula})'
            add(key+'_factor',SPECS[key][0]+' · CAPSS',value,'g/km',formula,'선택한 차종·연식과 사용자 평균차속')
        elif value is not None:
            factor_expressions[key] = _number(value)
    for key,arm in work['arms'].items():
        label = ARMS[key]
        if arm['count'] is None:
            continue
        count = n(arm['count'])
        if incheon(fields.get('place')):
            ceiling = LPG_PLAN if key=='lpg' else EV_PLAN
            if arm['count']>ceiling:
                add(key+'_gap',label+' 인천 공고 계획 대비 초과',arm['count']-ceiling,'대',f'{count} − {ceiling}',
                    '2026년 인천시 전체 공고 계획과 시나리오 비교')
        for metric,label_suffix,operand,basis in (('purchase','차량 구매 총액',arm['price'],'대당 구매가 × 교체 대수'),
                                                  ('subsidy','공공 보조금 합계',arm['grant'],arm['grant_basis'])):
            if arm[metric] is not None:
                add(key+'_'+metric,label+' '+label_suffix,arm[metric],'원',f'{count} × {n(operand)}',basis)
        if arm['out_of_pocket'] is not None:
            add(key+'_private',label+' 구매자 부담',arm['out_of_pocket'],'원',
                f"{n(arm['purchase'])} − {n(arm['subsidy'])}",'차량 구매에만 적용')
        if arm['balance'] is not None:
            cost = arm['subsidy'] if fields['budget_basis']=='public' else arm['purchase']
            basis = '공공 보조금 기준' if fields['budget_basis']=='public' else '차량 구매 총액 기준'
            add(key+'_balance',label+' 공통 예산 잔액',arm['balance'],'원',f"{n(fields['budget'])} − {n(cost)}",basis)
        for activity,unit_label in (('annual_km','연간'),('term_km','학기 중'),('vacation_km','방학')):
            value = arm['effects'][activity]
            if value is not None:
                suffix = '방학 제외 시 줄어드는 직접 NOx 감축량' if activity=='vacation_km' else unit_label+' 직접 NOx 감축'
                replacement = factor_expressions['lpg'] if key=='lpg' else '0'
                add(key+'_'+activity,label+' '+suffix,value,'kg/년',
                    f"{count} × {_number(travel[activity])} × ({factor_expressions['diesel']} − {replacement}) ÷ 1,000",
                    '교체 전후 같은 노선 거리 · 차량 배기관 NOx')
    if travel['annual_km'] is not None:
        equation = (_number(travel['annual_km']) if 'annual_km' in fields else
                    f"{_number(travel['term_km'])} + {_number(travel['vacation_km'])}")
        add('distance','확인한 대당 연간 주행거리',travel['annual_km'],'km/대·년',equation,
            '사용자가 학교 원장으로 명시한 거리' if fields.get('school_log') else '사용자가 입력한 거리')
    if travel['term_km'] is not None:
        equation = (_number(travel['term_km']) if 'term_km' in fields else
                    f"{_number(travel['annual_km'])} − {_number(travel['vacation_km'])}")
        add('term','방학 제외 대당 주행거리',travel['term_km'],'km/대·년',equation,'같은 해의 학교 주행거리 구분')
    preferred = {
        'compare': ('lpg_annual_km','ev_annual_km','lpg_balance','ev_balance','diesel_factor','lpg_factor','distance','lpg_gap','ev_gap'),
        'vacation': ('lpg_term_km','ev_term_km','lpg_vacation_km','ev_vacation_km','term','distance'),
        'costs': ('lpg_purchase','lpg_subsidy','ev_purchase','ev_subsidy','lpg_gap','ev_gap'),
        'year': (),
    }[fields['view']]
    return records,[records[key] for key in preferred if key in records][:4]


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess(fields)
    view = fields['view']
    inputs = [_input('대상 지역',fields['place'])] if fields.get('place') else []
    for key,(label,unit,_) in SPECS.items():
        if key in fields:
            basis = '사용자가 학교 원장으로 명시한 값' if fields.get('school_log') and key.endswith('_km') else '사용자 입력'
            inputs.append(_input(label,fields[key],unit,basis=basis))
    if fields.get('budget_basis'):
        inputs.append(_input('예산 비교 기준','공공 보조금' if fields['budget_basis']=='public' else '차량 구매 총액'))
    if work['computed']:
        size,table,category,*_ = CAPSS_DIESEL[fields['capss_class']]
        if 'diesel' in work['computed']:
            inputs.append(_input('교체 전 경유차 참고식',f'{size} 승합 · {category} · 2015년 이후 · 표 {table}',basis='선택한 CAPSS 대용식',source=CAPSS['url']))
        if 'lpg' in work['computed']:
            inputs.append(_input('교체 후 LPG차 참고식',f'{size} 승합 · {category} · 2006년 이후 · 표 3-7',basis='선택한 CAPSS 대용식',source=CAPSS['url']))
    sources = [CAPSS]
    if incheon(fields.get('place')):
        sources += [LPG_NOTICE,EV_NOTICE,SCHOOL]
        inputs += [_input('인천 LPG 공고 계획',LPG_PLAN,'대',basis='2026년 인천시 전체 공고',source=LPG_NOTICE['url']),
                   _input('인천 전기통학 공고 계획',EV_PLAN,'대',basis='2026년 인천시 전체 계획',source=EV_NOTICE['url'])]
    if fields.get('lpg_reference') and 'lpg_grant' not in fields:
        inputs.append(_input(SPECS['lpg_grant'][0],LPG_GRANT,'원',basis='공고 정액 참고값',source=LPG_NOTICE['url']))
    if fields.get('ev_ceiling') and 'ev_grant' not in fields:
        sources.append(EV_CEILING)
        inputs.append(_input(SPECS['ev_grant'][0],EV_LARGE_MAX,'원',basis='대형 차급 한도 가정',source=EV_CEILING['url']))
    rows,shown = _proof(fields,work)
    if view=='year' or work['year_conflict'] and view!='costs':
        summary = YEAR_GUIDANCE
    elif shown:
        summary = ' · '.join(f"{r['label']} {n(r['value'])} {r['unit']}" for r in shown)+'.'
    else:
        summary = METHOD
    if not work['year_conflict'] and 'diesel' in work['computed'] and {'manufacture_year','factor_year'}<=fields.keys():
        summary += ' 입력한 두 연도는 선택한 CAPSS의 2015년 이후 구간에 해당합니다.'
    if view=='costs' and all(arm['balance'] is not None for arm in work['arms'].values()):
        summary += ' '+ ' · '.join(f"{ARMS[key]} 입력 예산 {'이내' if arm['balance']>=0 else '초과'}" for key,arm in work['arms'].items())+'.'
    if view in ('compare','costs') and ('lpg_gap' in rows or 'ev_gap' in rows) and not any(row['label'].endswith('계획 대비 초과') for row in shown):
        summary += ' 교체 시나리오 중 인천시 전체 공고 계획을 넘는 안이 있습니다. 세부 표에서 계획 대수를 확인할 수 있습니다.'
    notes = [
        '공고 대수는 인천시 전체 사업 계획입니다. 미추홀구의 배정·잔여 물량과 집행 실적은 별도 확인이 필요합니다.',
        '학교 기록으로 지정한 값은 사용자가 제공한 동일한 연간 대당 주행거리입니다. 학교별 원장, 방학에 남은 실제 운행 및 서로 다른 노선은 별도 입력이 필요합니다.',
        '직접 NOx는 교체 전후 같은 주행에서의 배기관 배출만 비교합니다. 전기차 배기관 NOx는 0이고, 충전 전력의 발전 배출과 운행비는 이 비교 범위 밖입니다.',
        '대당 보조금과 총 구매가는 재정 지출과 사업 구매비를 각각 판단하는 값입니다. 보조금과 총 구매가를 더해 사업비로 합산하지 않습니다.',
    ]
    tables = {}
    if view in ('costs','compare'):
        tables['구매비와 보조금'] = [{'대안':ARMS[key],'대수':arm['count'],'차량 구매 총액(원)':arm['purchase'],
                                    '공공 보조금(원)':arm['subsidy'],'구매자 부담(원)':arm['out_of_pocket'],
                                    '공통 예산 잔액(원)':arm['balance']} for key,arm in work['arms'].items()]
    if rows:
        tables['수치 대입'] = [{'지표':r['label'],'대입식':r['expression'],'적용 근거':r['basis']} for r in rows.values()]
    if incheon(fields.get('place')):
        if EV_CEILING not in sources:
            sources.append(EV_CEILING)
        tables['인천 공고 범위'] = [{'대안':'LPG','시 전체 계획(대)':LPG_PLAN,'단가 의미':'대당 300만원 정액 공고'},
                                 {'대안':'전기차','시 전체 계획(대)':EV_PLAN,'단가 의미':'모델별 차등 · 대형 최대 1억 4,950만원'}]
    return _envelope(KIND,TITLE,summary,[_metric(r['label'],r['value'],r['unit'],r['basis']) for r in shown],[],inputs,
        dict(work=work,proof=shown,method=METHOD,scope_pending=not shown,source_snapshot={'sources':sources}),notes,
        adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if build(**result['adapter_request'])!=result:
        raise ValueError('통학버스 교체의 입력과 계산 기록이 일치하지 않습니다.')
    return result


def columns(result):
    view = result['adapter_request']['fields']['view']
    groups = {
        'compare': [('도입 대수와 지역',('대상 지역','LPG 교체 대수','전기차 교체 대수')),
                    ('공고 계획',('인천 LPG','인천 전기통학')),('운행거리와 계수',('대당 연간','대당 학기','대당 방학','교체 전','교체 후','같은 노선')),
                    ('공통 예산 기준',('공통 예산','예산 비교','LPG 대당','전기차 대당')),
                    ('제작·계수 연식',('기존 차량','기존 배출계수'))],
        'costs': [('도입 대수와 지역',('대상 지역','LPG 교체 대수','전기차 교체 대수')),
                  ('대당 구매가와 보조금',('LPG 대당','전기차 대당')),('공고 계획과 예산',('인천 LPG','인천 전기통학','공통 예산','예산 비교'))],
        'vacation': [('도입 대수',('대상 지역','LPG 교체 대수','전기차 교체 대수')),
                     ('주행거리',('대당 연간','대당 방학','대당 학기')),('교체 전후 NOx',('교체 전','교체 후','같은 노선'))],
        'year': [('대상과 연식',('대상 지역','기존 차량','기존 배출계수'))],
    }[view]
    applied = []
    for label,keys in groups:
        values = []
        for row in result['inputs']:
            if not row['label'].startswith(keys):
                continue
            value = row['value']
            if type(value) in (int,float):
                value = str(int(value)) if row['unit']=='년' else n(value)
            values.append(f"{row['label']} {value} {row['unit']}".strip())
        if values:
            applied.append(EquationValue(label,' · '.join(values)))
    shown = result['document']['proof']
    return (applied or [EquationValue('비교 대상',TITLE)],
            [EquationValue(r['label'],r['expression']) for r in shown] or [EquationValue('계산 규칙',YEAR_GUIDANCE if view=='year' else METHOD)],
            [EquationValue(r['label'],f"{n(r['value'])} {r['unit']}") for r in shown]
            or [EquationValue('검토 상태','계수표의 실적용연식과 인증을 대조' if view=='year' else '계산 조건 확인 중')])
