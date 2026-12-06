"""Substitute the actual directions, costs and archived count cells into the model."""

from math import fsum

from clicomap.planning.boundary_traffic import CASES, DIRECTIONS, day_label

from .boundary_traffic import n, signed
from .worked_model import EquationValue, _matched


def _row(label, equation, computed, saved, unit):
    match=_matched(label,equation,computed,saved,unit,4)
    return EquationValue(label,equation+' = '+match.analysis_value)


def _observation(observed):
    if not observed['rows']:
        return [EquationValue('요청 관측일',observed['date'])], [EquationValue('확인 범위',observed['scope'])], [
            EquationValue('관측값','같은 날짜와 지점에서 이용 가능한 자료 없음')]
    complete=[row for row in observed['rows'] if row['complete_day_count'] is not None]
    row=next(iter(complete),observed['rows'][0])
    title=row['station_id']+' '+row['direction']
    inputs=[EquationValue('관측일',observed['date']),EquationValue('검지기와 방향',title+' · '+row['movement']),
            EquationValue('원문 위치',f"{row['source_sheet']} · {row['source_row']}행")]
    valid=row['valid_hours']
    equations=[EquationValue('24시간 완비 확인',f'{valid} / 24시간')]
    if row['complete_day_count'] is not None:
        groups=[sum(row['hourly_counts'][i:i+6]) for i in range(0,24,6)]
        equations.append(_row('6시간 통과량 합계',' + '.join(n(g) for g in groups),sum(groups),row['complete_day_count'],'대'))
    results=[EquationValue(title,n(row['complete_day_count'])+('대' if row['complete_day_count'] is not None else '')),
             EquationValue('선택 지점·방향',f"{len(complete)} / {len(observed['rows'])}개 일합계 확인")]
    return inputs,equations,results


def options(result):
    work=result['document']['work']
    fields=result['adapter_request']['fields']
    choices={key:day_label(fields,key) for key in CASES if key in work['plans']}
    if result['document']['source_snapshot']['observed']:
        choices['observed']='공개 검지기 관측'
    return choices


def default_case(result):
    work=result['document']['work']
    fields=result['adapter_request']['fields']
    if 'observed' in options(result) and (not work['plans'] or fields.get('intent') in ('observation','dedup')):
        return 'observed'
    return work['focus']


def columns(result, case=None):
    fields=result['adapter_request']['fields']
    work=result['document']['work']
    case=case or default_case(result)
    if case=='observed':
        return _observation(result['document']['source_snapshot']['observed'])
    plan=work['plans'][case]
    first,second=(fields[key]['short'] for key in ('a','b'))
    continuing='b' if fields.get('pause_area')=='a' else 'a'
    operating=[key for key in (('both',continuing) if case=='pause' else (case,)) if plan['schedule'][key]]
    inputs=[EquationValue('평가 범위',f"{first} · {second} · {n(fields['days'])}일 · {fields['species']}"),
            EquationValue('시행 일정',' · '.join(day_label(fields,key)+' '+str(plan['schedule'][key])+'일' for key in operating)),
            EquationValue('일일 대상 통행',' · '.join(DIRECTIONS[key]+' '+n(fields[key+':flow'])+'대' for key in DIRECTIONS))]
    inputs.append(EquationValue('정방향 배출계수',f"기존 {n(fields['forward:base_factor'])}g/km · 우회 {n(fields['forward:detour_factor'])}g/km"))
    equations=[]
    for direction,title in DIRECTIONS.items():
        volume=fields[direction+':flow']
        terms=[f"{n(volume)} × {n(fields.get(direction+':'+key+':shift',0))}% × {plan['schedule'][key]}" for key in operating]
        saved=plan['directions'][direction]['rerouted']
        computed=fsum(work['daily'][key][direction]['rerouted']*plan['schedule'][key] for key in operating)
        equations.append(_row(title+' 우회 통행',' + '.join(terms),computed,saved,'대'))
    day=operating[-1]
    line=work['daily'][day]['forward']
    old_km=fields['forward:base_a']+fields['forward:base_b']
    alt_km=fields['forward:detour_a']+fields['forward:detour_b']
    old_factor=fields['forward:base_factor']
    alt_factor=fields['forward:detour_factor']
    inputs.append(EquationValue('정방향 두 지역 합계 거리',f'기존 {n(old_km)}km · 우회 {n(alt_km)}km'))
    equation=f"({n(line['retained'])} × {n(old_km)} × {n(old_factor)} + {n(line['rerouted'])} × {n(alt_km)} × {n(alt_factor)}) ÷ 1,000"
    emissions=(line['retained']*old_km*old_factor+line['rerouted']*alt_km*alt_factor)/1000
    equations.append(_row(day_label(fields,day)+' 정방향 1일 배출',equation,emissions,line['kg'],'kg'))
    before=work['plans']['base']['kg']
    equations.append(_row('두 지역 직접 배출 순감축',f"{n(before)} − {n(plan['kg'])}",before-plan['kg'],plan['reduction'],'kg'))
    total=plan['cost']['total']
    if total is not None:
        direct=plan['cost']['direct']
        spent=[direct['a'],direct['b'],plan['cost']['shared']]
        equations.append(_row('전체 지출 · 공동비 한 번',' + '.join(n(x) for x in spent),sum(spent),total,'원'))
    outputs=[EquationValue('광역 직접 순감축',signed(plan['reduction'])+'kg'),
             EquationValue('지역별 순감축',f"{first} {signed(plan['areas']['a']['reduction'])}kg · {second} {signed(plan['areas']['b']['reduction'])}kg")]
    if case=='pause':
        gain=fsum(row['reroute_gain'] for row in plan['directions'].values())
        outputs.append(EquationValue('공동 유지 대비 우회',signed(gain)+'대'))
        outputs.append(EquationValue(fields[continuing]['short']+' 통과 우회 변화',signed(plan['areas'][continuing]['detour_gain'])+'대'))
    if total is not None:
        a,b=(plan['cost']['total_by_area'][key] for key in ('a','b'))
        amounts=(first+' '+n(a)+'원 · '+second+' '+n(b)+'원' if a is not None and b is not None else '지역별 공동비 분담 미확보')
        outputs.append(EquationValue('지출',n(total)+'원 · '+amounts))
    return inputs,equations,outputs
