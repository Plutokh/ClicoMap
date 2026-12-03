"""Expose observation denominators and the same wind comparison seen in Analysis."""

from clicomap.planning.neighbor_pm import CITIES, DIRECTIONS, GROUPS, HALF_WIDTH, MIN_HOURS, MIN_WIND

from .neighbor_pm import UNIT, number
from .worked_model import EquationValue, _matched


def options(result):
    choices={key:GROUPS[key][0] for key in result['document']['work']['groups']}
    return {'sources':'자료 연결', **choices} if result['adapter_request']['fields'].get('intent')=='sources' else choices


def columns(result, choice=None):
    document=result['document']
    work=document['work']
    sources=document['source_snapshot']
    choice=choice or next(iter(options(result)))
    if choice=='sources':
        return ([EquationValue('자료와 시간 기준','에어코리아 PM2.5 종료시각 · ERA5 한국 날짜')],
                [EquationValue('공표값 조회 범위',row['label']+' · '+row['coverage']) for row in sources['references'][:3]],
                [EquationValue('같은 날짜 연결','측정소 PM과 지역 바람 비교'),
                 EquationValue('사업장 효과에 필요한 자료','시설별 가동·유량·배출과 배출원별 대기모의')])
    name, a, b=GROUPS[choice]
    group=work['groups'][choice]
    sites=sources['stations']
    inputs=[EquationValue('비교 측정소 · '+name,f"서산 {sites[a]['name']} ({a}) · 당진 {sites[b]['name']} ({b})"),
            EquationValue('한국 날짜 기간',' ~ '.join(work['period']) if work['period'] else '기간 확인 중'),
            EquationValue('표본 기준',f"측정소마다 유효 {MIN_HOURS}시간 이상 · 두 곳 모두 있는 날짜")]
    overall=group['overall']; rows=group['rows']
    sample=next((row for row in rows if row['paired']),None)
    if sample is None:
        return inputs,[EquationValue('공통일 확인',f'{work["days"]}일 중 유효 자료가 겹친 날짜 0일')],[EquationValue('관측 비교','공통일 평균 산정 보류')]
    one=sample['stations']['seosan']
    _matched('서산 일평균','',one['total']/one['hours'],one['mean'],UNIT,2)
    equations=[EquationValue('서산 '+sample['date']+' 일평균',f"{number(one['total'])} ÷ {one['hours']} ≈ {number(one['mean'])} {UNIT}")]
    outputs=[]
    if wind:=work['excluded_direction']:
        inputs.append(EquationValue('바람 제외 기준',f"{CITIES[work['wind_city']]} ERA5 · {wind} {DIRECTIONS[wind]}° ±{HALF_WIDTH}° · {MIN_WIND}m/s 이상"))
        before,after=group['before'],group['after']
        equations.append(EquationValue('표본 수 대조',f"{overall['days']} − {group['unknown']} (방향 미확인) − {group['excluded']} (방향 제외) = {after['days']}일"))
        outputs.append(EquationValue('공통일 · 방향 확인 · 제외 후',f"{overall['days']}일 · {before['days']}일 · {after['days']}일"))
        for label, estimate in (('제외 전',before),('제외 후',after)):
            if estimate['days']:
                a,b=estimate['totals']; n=estimate['days']
                _matched(label,'',(b-a)/n,estimate['gap'],UNIT,2)
                equations.append(EquationValue('당진−서산 · '+label,f"({number(b)} − {number(a)}) ÷ {n} ≈ {number(estimate['gap'])} {UNIT}"))
                outputs.append(EquationValue('당진−서산 · '+label,number(estimate['gap'])+' '+UNIT))
        if group['change'] is not None:
            equations.append(EquationValue('바람 제외에 따른 차이 변화',f"{number(after['gap'],4)} − ({number(before['gap'],4)}) ≈ {number(group['change'])} {UNIT}"))
            outputs.append(EquationValue('관측 표본의 평균 차이 변화',number(group['change'])+' '+UNIT))
        else:
            outputs.append(EquationValue('제외 후 비교','방향을 확인한 공통일 부족' if not before['days'] else '선택 바람 제외 후 남은 공통일 없음'))
    else:
        for index,side,label in ((0,'seosan','서산'),(1,'dangjin','당진')):
            total,n=overall['totals'][index],overall['days']
            _matched(label,'',total/n,overall[side],UNIT,2)
            equations.append(EquationValue(label+'의 공통일 평균',f"{number(total)} ÷ {n} ≈ {number(overall[side])} {UNIT}"))
            outputs.append(EquationValue(label+'의 공통일 평균',number(overall[side])+' '+UNIT))
        equations.append(EquationValue('공통일의 당진−서산',f"{number(overall['dangjin'],4)} − {number(overall['seosan'],4)} ≈ {number(overall['gap'])} {UNIT}"))
        outputs.append(EquationValue('공통일의 당진−서산',number(overall['gap'])+' '+UNIT))
    return inputs,equations,outputs
