"""Show the same budget and emission arithmetic in the first model view."""

from math import fsum

from clicomap.planning.shared_asset import AREAS, OPTIONS

from .shared_asset import areas, n
from .worked_model import EquationValue, _matched


def _row(label, expression, computed, saved, unit):
    check=_matched(label,expression,computed,saved,unit,4)
    return EquationValue(label,expression+' = '+check.analysis_value)


def _add(values):
    return ' + '.join(n(value) for value in values)


def options(result):
    fields=result['adapter_request']['fields']
    work=result['document']['work']
    result_options={key:OPTIONS[key] for key in OPTIONS if key in work['cases']}
    if fields.get('intent')=='source':
        result_options['source']='공개 근거'
    return result_options


def default_case(result):
    fields=result['adapter_request']['fields']
    return 'source' if fields.get('intent')=='source' else result['document']['work']['focus']


def columns(result, choice=None):
    fields=result['adapter_request']['fields']
    choice=choice or default_case(result)
    work=result['document']['work']
    names=areas(fields)
    inputs=[EquationValue('공동사업 참여 지역',names['a']+' · '+names['b'])]
    if choice=='source':
        source=result['document']['source_snapshot']['sources'][0]
        inputs.append(EquationValue('공개 원문',source['title']))
        published=result['document']['source_snapshot']['sources']
        return (inputs,[EquationValue('공표값 조회' if row==source else row['title'],row['value']) for row in published],
                [EquationValue('확인 범위',source['limit']),EquationValue('사업별 확인 자료','비식별 운행일지 · 공동협약 · 지급 자료')])
    case=work['cases'][choice]
    cost=case['cost']
    days=fields.get('days')
    if days is not None:
        inputs.append(EquationValue('운영 일수',n(days)+'일'))
    inputs.append(EquationValue('차고지 조건',OPTIONS[choice]+' · '+names.get(case['depot'],'소재 도시 확인 중')))
    if 'share_a' in fields:
        share=fields['share_a']
        inputs.append(EquationValue('공동비 분담',f"{names['a']} {n(share)}% · {names['b']} {n(100-share)}%"))
    equations,outputs=[],[]
    rows=case['area']
    if case['travel_km_total'] is not None:
        distances=[rows[key]['travel_km'] for key in AREAS]
        inputs.append(EquationValue('공차 왕복(km/일)',' · '.join(names[k]+' '+n(rows[k]['travel_km']) for k in AREAS)))
        distance,factor=case['travel_km_total'],fields.get('travel_factor')
        if case['travel_emissions'] is not None:
            expression=f'({_add(distances)}) × {n(factor if factor is not None else 0)} × {n(days)} ÷ 1,000'
            equations.append(_row('공차 이동 PM10 배출',expression,distance*(factor or 0)*days/1000,case['travel_emissions'],'kg'))
            outputs.append(EquationValue('공차 이동 PM10 배출',n(case['travel_emissions'])+'kg'))
    if case['net'] is not None:
        terms=[fsum(row[key] for row in rows.values()) for key in ('avoided','work_emissions','travel_emissions')]
        work=[rows[key]['work_km'] for key in ('a','b')]
        factors=[fields.get('avoided_'+key) for key in ('a','b')]
        contributions=[km*(factor or 0) for km,factor in zip(work,factors,strict=True)]
        inputs.append(EquationValue('청소거리(km/일)',f"{names['a']} {n(work[0])} · {names['b']} {n(work[1])}"))
        inputs.append(EquationValue('PM10 회피(kg/km)',f"{names['a']} {n(factors[0])} · {names['b']} {n(factors[1])}"))
        avoided=' + '.join(f'{n(km)} × {n(factor)}' for km,factor in zip(work,factors,strict=True) if km>0) or '0'
        equations.append(_row('청소로 회피한 PM10',f'({avoided}) × {n(days)}',fsum(contributions)*days,terms[0],'kg'))
        work_factor=fields.get('work_factor')
        if work_factor is not None:
            equations.append(_row('청소 중 장비 PM10 배출',f'({_add(work)}) × {n(work_factor)} × {n(days)} ÷ 1,000',
                                  fsum(work)*work_factor*days/1000,terms[1],'kg'))
        equation=' − '.join(n(v) for v in terms)
        equations.append(_row('사업 전체 PM10 순감축',equation,terms[0]-terms[1]-terms[2],case['net'],'kg'))
        outputs.append(EquationValue('사업 전체 PM10 순감축',n(case['net'])+'kg'))
    elif case['participating_net'] is not None:
        parts=[rows[key]['net'] for key in ('a','b')]
        equations.append(_row('두 도시 구간 PM10 순감축',_add(parts),sum(parts),case['participating_net'],'kg'))
        outputs.append(EquationValue('두 도시 구간 PM10 순감축',n(case['participating_net'])+'kg · 관할 밖 미확인'))
    if cost['local_base'] is not None:
        daily=[fields[key] for key in ('common','direct_a','direct_b')]
        inputs.append(EquationValue('하루 기본비(원)','공동 '+n(daily[0])+' · '+names['a']+' '+n(daily[1])+' · '+names['b']+' '+n(daily[2])))
        if cost['total'] is not None:
            if fields.get('travel_mode')=='incremental' and case['travel_km_total'] is not None:
                distance,rate=case['travel_km_total'],fields['travel_rate']
                equations.append(_row('별도 이동비',f'{n(distance)} × {n(rate)} × {n(days)}',distance*rate*days,cost['travel'],'원'))
            expression=f'({_add(daily)}) × {n(days)} + {n(cost["travel"])}'
            total=sum(daily)*days+cost['travel']
            equations.append(_row('사업 운영 지출',expression,total,cost['total'],'원'))
            outputs.append(EquationValue('사업 운영 지출',n(cost['total'])+'원'))
        else:
            equations.append(_row('공동비·직접비 소계',f'({_add(daily)}) × {n(days)}',sum(daily)*days,cost['local_base'],'원'))
            outputs.append(EquationValue('확인한 운영비 소계',n(cost['local_base'])+'원 · 별도 이동비 확인 중'))
        a,b=(cost['by_city'][key] for key in ('a','b'))
        if a is not None and b is not None:
            if cost['total'] is not None:
                for key,saved in (('a',a),('b',b)):
                    shared=cost['shared_by_city'][key]
                    direct=cost['direct'][key]
                    extra=cost['travel'] if cost['payer']==key else 0
                    parts=(direct,shared,extra) if extra else (direct,shared)
                    equations.append(_row(names[key]+' 지출 · 직접비와 공동비 배분',_add(parts),fsum(parts),saved,'원'))
            outputs.append(EquationValue('도시별 부담',f"{names['a']} {n(a)}원 · {names['b']} {n(b)}원"))
        elif cost['total'] is not None:
            outputs.append(EquationValue('도시별 부담','공동비 분담률 또는 이동비 부담 주체 확인 중'))
    if not equations:
        if case['travel_km_total'] is not None:
            distances=[rows[k]['travel_km'] for k in AREAS]
            equations.append(_row('공차 왕복 거리',_add(distances),sum(distances),case['travel_km_total'],'km/일'))
            outputs.append(EquationValue('공차 왕복 거리',n(case['travel_km_total'])+'km/일'))
        else:
            equations.append(EquationValue('수치 계산 보류','이 차고지의 공차 거리나 비용을 확인해 주세요.'))
            outputs.append(EquationValue('계산 상태','대안 조건을 확인 중입니다.'))
    return inputs,equations,outputs
