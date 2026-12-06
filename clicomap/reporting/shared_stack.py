"""Keep the site scenario, counterfactual diagnostics, and method sources replayable."""

from copy import deepcopy
from math import isclose

from clicomap.planning.documents import fingerprint
from clicomap.planning.shared_stack import LABELS,NAMES,OPERATIONS,ORDERS,assess


KIND='shared_stack'
TITLE='같은 배출원에 적용한 두 조치'
METHOD='기준 배출을 공통·조치별 단독·대상 밖으로 나눕니다. 공통 대상에서 두 번째 조치는 첫 조치가 남긴 배출에 적용합니다.'
SOURCES=(
    dict(title='EPA · 직렬로 적용하는 조치의 결합 효율식(부록 A)',url='https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=2000MMNE.TXT'),
    dict(title='EPA · 직렬 구성에서 현장 운전 조건이 효율에 미치는 영향',url='https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=2000WVYF.TXT'),
    dict(title='한국환경공단 · 굴뚝 원격감시의 측정물질과 유량',url='https://www.keco.or.kr/group07/lay1/S302T844C847/contents.do'),
    dict(title='국가법령정보센터 · 굴뚝 원격감시체계 관제센터 기능 및 운영',url='https://www.law.go.kr/LSW/admRulLsInfoP.do?admRulSeq=2100000270230'),
)
EVIDENCE=(
    '같은 배출구·물질·평가기간의 굴뚝 관측과 조업 기록을 확인합니다. 같은 기준의 농도와 적산 유량으로 기간 질량을 산정합니다. 일반 먼지 관측을 PM10으로 활용하려면 입경 자료가 필요합니다.',
    '상한이 허가 문서의 배출한도인지, 관측에서 확인된 최대치인지, 설비 용량에서 산정한 상한인지 구분합니다. 농도 한도를 질량으로 바꾸려면 같은 기준의 유량과 유효 가동시간이 필요합니다.',
    '장치 입출구에서 관측한 동일 입경·부하의 효율과 연료 규격·연소 조건을 확인합니다. 시설 경계를 넘는 배출계수는 지역 참고값으로만 볼 수 있습니다.',
)
LIMITS=(
    '이 계산에 들어가는 배출량·대상 비중·감축률은 입력 시나리오입니다. 사용자가 제시한 자료는 원문을 확인하기 전까지 현장 실적으로 판단하지 않습니다.',
    '기준과 대안의 원료 처리량이 같아야 합니다. 연료 전환 감축률은 같은 생산량에서 선택 물질의 질량을 얼마나 줄이는지로 입력합니다.',
    '겹치는 배출에는 남은 질량을 사용합니다. 후속 감축률을 입력하지 않으면 해당 조치의 단독 감축률을 그대로 적용합니다. 실제 부하·연료가 달라지면 조건별 실측이 필요합니다.',
    '상한만 입력하면 기준 배출이 그 상한일 때의 감축 최대치를 계산합니다. 파악된 상한을 실측 배출량으로 간주하지 않습니다.',
    '교대 운전은 서로 겹치지 않는 시간대의 기준 배출량 비중을 사용합니다. 각 시간대의 배출원 구성과 장치 효율은 일정하다고 두며, 결과는 입력 물질의 직접 배출에 한정합니다.',
)


def num(value):
    return '확인 필요' if value is None else f'{value:,.6f}'.rstrip('0').rstrip('.')


def period(fields):
    return '연간 합계' if fields.get('scope')=='annual' else f"{num(fields['days'])}일 합계" if 'days' in fields else '기간 확인 중'


def _result_summary(fields,work):
    if not work['computed']:
        return '공통 배출에 순차 감축을 적용할 재료를 확인하고 있습니다.'
    mode=work['operation']
    total=work['applied']
    species=fields['species']
    if total is None:
        a,b=(num(work['standalone'][key]) for key in NAMES)
        qualifier='단독 감축 상한' if work['cap_only'] else '단독 감축'
        return f'{species} {qualifier}은 방지시설 **{a}kg**, 연료 전환 **{b}kg**입니다. 운영 방식을 확인하면 적용할 조합을 계산할 수 있습니다.'
    qualifier='감축 상한' if work['cap_only'] else '감축량'
    text=f'{species} {qualifier}은 **{num(total)}kg**입니다. {work["selection"]} 기준입니다.'
    if mode=='joint' and not fields.get('compare_orders'):
        pair=work['joint'][work['order']]
        delta=pair['difference_from_sum']
        if not isclose(delta,0,rel_tol=0,abs_tol=1e-10):
            text+=f' 단독 효과를 더한 값보다 {num(abs(delta))}kg {"작습니다" if delta>0 else "큽니다"}.'
    if fields.get('compare_orders'):
        a,b=work['joint'].values()
        if isclose(a['removed'],b['removed'],rel_tol=1e-12,abs_tol=1e-10):
            text+=' 두 순서의 총감축은 같고 조치별 기여는 달라질 수 있습니다.'
        else:
            text+=f' 후속 감축률에 따른 총감축 차이는 {num(abs(a["removed"]-b["removed"]))}kg입니다.'
    return text


def build(fields,question,*,work=None):
    work=assess(fields) if work is None else work
    summary=_result_summary(fields,work)
    inputs=[]
    for key,(title,unit) in LABELS.items():
        if key not in fields:
            continue
        source_key=('baseline_source' if key=='baseline' else 'upper_source' if key=='upper' else 'efficiency_source'
                    if key in ('a_eff','b_eff','a_after_b','b_after_a') else '')
        source=fields.get(source_key)
        inputs.append(dict(label=title,value=fields[key],unit=unit,basis='사용자 제시 · 원문 미검증' if source else '사용자 시나리오',
                           source=source or '대화 입력'))
    if 'species' in fields:
        inputs.append(dict(label='직접 배출 물질',value=fields['species'],unit='',basis='사용자 지정',source='대화 입력'))
    for label,value in (('대상 지역',fields.get('region_name')),('공통 기간',period(fields)),
                        ('운영 방식',OPERATIONS[fields.get('operation','joint')]),
                        ('원료 처리량', '동일' if fields.get('same_throughput') else None)):
        if value is not None:
            inputs.append(dict(label=label,value=value,unit='',basis='사용자 비교 조건',source='대화'))
    comparisons,orders,segments,metrics=[],[],[],[]
    if work['computed']:
        mass=work['baseline']
        mode=work['operation']
        qualifier='상한 사용 시 감축(kg)' if work['cap_only'] else '감축량(kg)'
        residual='상한 사용 시 잔여(kg)' if work['cap_only'] else '잔여 배출(kg)'
        comparisons.extend({'비교 방식':NAMES[key]+'만','운영 조건':'단독 기준','방지시설 기여(kg)':value if key=='a' else 0,
                            '연료 전환 기여(kg)':value if key=='b' else 0,qualifier:value,residual:max(0.,mass-value)}
                           for key,value in work['standalone'].items())
        if mode=='joint':
            row=work['joint'][work['order']]
            comparisons.append({'비교 방식':ORDERS[work['order']],'운영 조건':'병행 적용','방지시설 기여(kg)':row['attributed']['a'],
                                '연료 전환 기여(kg)':row['attributed']['b'],qualifier:row['removed'],residual:row['remaining']})
        elif mode in ('single','alternating') and work['applied'] is not None:
            values=work['attributed'] or {}
            comparisons.append({'비교 방식':work['selection'],'운영 조건':OPERATIONS[mode],'방지시설 기여(kg)':values.get('a'),
                                '연료 전환 기여(kg)':values.get('b'),qualifier:work['applied'],residual:work['remaining']})
        orders.extend({'처리 순서':ORDERS[key],'운영 조건':'병행 조건' if mode=='joint' else '병행 가능하다고 둔 참고',
                       '첫 조치 후 공통 잔여(kg)':row['remaining_shared'],'후속 감축률(%)':100*row['second_rate'],
                       '방지시설 기여(kg)':row['attributed']['a'],'연료 전환 기여(kg)':row['attributed']['b'],
                       qualifier:row['removed'],'단독 합−병행(kg)':row['difference_from_sum']}
                      for key,row in work['joint'].items())
        names={'shared':'공통 대상','a':'방지시설만','b':'연료 전환만','unaffected':'대상 밖'}
        segments.extend({'대상 구분':names[key],'기준 배출 비중(%)':share*100,'적용 전(kg)':work['segments'][key]}
                        for key,share in work['shares'].items())
        if work['applied'] is not None:
            metrics.append(dict(label=work['selection']+' '+qualifier.split('(')[0],value=work['applied'],unit='kg',basis=fields['species']+' · '+period(fields)))
        for key,value in work['standalone'].items():
            metrics.append(dict(label=NAMES[key]+' 단독 '+qualifier.split('(')[0],value=value,unit='kg',basis=fields['species']+' · '+period(fields)))
    tables={'운영별 감축 비교':comparisons,'두 순서의 공통 배출 계산':orders,'기준 배출의 네 갈래':segments}
    doc=dict(version='shared-stack-v1',method=METHOD,source_snapshot={'sources':list(SOURCES)},work=work)
    result=dict(kind=KIND,title=TITLE,summary=summary,metrics=metrics,inputs=inputs,rows=[],tables=tables,limitations=list(LIMITS),
                document=doc,adapter_request=dict(fields=deepcopy(fields),question=question))
    result['seal']=fingerprint(result)
    return result


def validate_result(result):
    request=result['adapter_request']
    if build(request['fields'],request['question'])!=result:
        raise ValueError('같은 배출원에 대한 조건과 저장된 배출 계산이 일치하지 않습니다.')
