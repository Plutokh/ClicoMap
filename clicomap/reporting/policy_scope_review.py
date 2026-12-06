"""Put source boundaries, financing perspectives and incremental calculations together."""

from clicomap.planning.policy_scope_review import CONSTRAINTS, COST, DIRECT, HARBOR, UPSTREAM, evaluate, review_result

from .worked_model import EquationValue, _n


KIND = 'policy_scope_review'
VERSION = 'policy_scope_review_v1'
SCOPE = '정책과 배출원 범위'
FUNDING = '공공 집행·민간 부담'
CHANGES = '하역 추가 영향'
EVIDENCE = '과거 관측·정책 예상 출처'
RANKING = '순위 전 확인 조건'
TABS = {'scope':SCOPE,'funding':FUNDING,'change':CHANGES,'sources':EVIDENCE,'ranking':RANKING}
SOURCES = [
    dict(title='국가미세먼지정보센터 CAPSS · 배출목록의 범위',url='https://capss.air.go.kr/contents/view.do?contentsId=1&menuId=24'),
    dict(title='에어코리아 · 측정소 최종확정자료 조회',url='https://www.airkorea.or.kr/web/last_amb_hour_data?pMENU_NO=123'),
    dict(title='미국 EPA · 항만 배출량 지침 및 하역장비',url='https://www.epa.gov/state-and-local-transportation/port-emissions-inventory-guidance'),
]
RESULTS = {'onsite':'하역장비 현장 배출 감축','supply':'소비 전력의 추가 배출','net':'하역 추가의 순감축'}


def empty():
    return dict(intent='scope',region=None,window=None,species=None,harbor_species=None,harbor_added=False,
                fixed_power=False,same_work=False,harbor={},cost={},price_year=None)


def _scope_rows(fields,prior,work):
    rows = []
    for row in prior['rows'] if prior else ():
        rows.append({'정책 후보':row['name'],'배출원':' · '.join(row['sources']),'대상 물질':' · '.join(row['pollutants']) or '구성 확인 필요',
                     '평가·시행 기간':' ~ '.join(row['window'])+(f" · {row['active_days']}일" if row['active_days'] is not None else ''),
                     '구분':'원래 계산에 포함'})
    if fields['harbor_added']:
        if fields['fixed_power'] and not prior:
            rows.append({'정책 후보':'기존 발전소 정책','배출원':'기준 결과 원장 필요','대상 물질':'원래 기록 확인 필요',
                         '평가·시행 기간':'원래 기록 확인 필요','구분':'사용자가 실행안 유지 요청'})
        rows.append({'정책 후보':'항만 하역장비 전동화','배출원':DIRECT+' · '+UPSTREAM,'대상 물질':work['species'] or '물질 확인 필요',
                     '평가·시행 기간':' ~ '.join(work['window']) if work['window'] else '시작·종료일 필요','구분':'추가 검토'})
    if not rows:
        rows.append({'정책 후보':'원래 계산 기록 필요','배출원':'시설·활동 확인 필요','대상 물질':work['species'] or '확인 필요',
                     '평가·시행 기간':' ~ '.join(work['window']) if work['window'] else '확인 필요','구분':'검토 요청만 확인'})
    return rows


def _source_rows(prior):
    rows = [dict(항목='과거 대기농도',자료_성격='측정소 관측의 조회 경로',
                 확인처='에어코리아 · 측정소·물질·날짜·확정 여부 확인')]
    for row in prior['sources'] if prior else ():
        rows.append(dict(항목=row['name'],자료_성격=row['basis'],확인처=row['detail']))
    if not prior:
        rows.append(dict(항목='정책 예상',자료_성격='누가 어떤 조건에서 계산했는지 확인 필요',
                         확인처='원래 계산 기록 · 배출 목록·기준연도·정책 입력·모형 버전'))
    for row in prior['rows'] if prior else ():
        if row.get('effect_source'):
            rows.append(dict(항목=row['name']+' 효과 근거',자료_성격='저장 계산의 효과 입력',확인처=row['effect_source']))
    return rows


def _ranking_rows(fields,prior,work):
    statuses = dict(prior['constraints']) if prior else {}
    if fields['harbor_added']:
        statuses.update(scope='기존 원장과 하역장비의 범위·기간·물질 대조 필요',
                        overlap='하역장비와 기존 비도로 부문 또는 발전단 배출의 중복 확인 필요',
                        execution='동일 하역 작업량·장비 가용량·충전 용량·일정 확인 필요',
                        effect=f"별도 하역 {work['species']} 순감축 산출 · 공동효과 검토 필요" if work['net'] is not None else '하역의 직접·전력 공급 효과 확인 필요')
        statuses['budget'] = '하역 비용을 포함할 총지출 상한과 가격 기준 확인 필요'
    return [dict(조건=label,상태=statuses.get(key,'원장 또는 제약값 확인 필요')) for key,label in CONSTRAINTS.items()]


def _summary(fields,prior,record,work):
    intent = fields['intent']
    if intent=='scope':
        if prior:
            return f"계산 기록 #{record['revision']}에서 후보 {len(prior['rows'])}건의 배출원·대상 물질·기간을 가져왔습니다."
        return '정책 후보·배출원·물질·기간을 확인할 계산 기록을 열어 주세요. 외부 자료라면 이 네 항목이 있는 줄을 알려주세요.'
    if intent=='funding':
        if not fields['cost']:
            return '공공 집행비와 민간 순부담을 따로 확인합니다. 원래 자료에 비용 구분이 있으면 두 금액과 가격연도를 알려주세요.'
        costs = ' · '.join(f"{COST[key][0]} **{_n(fields['cost'][key],0)}원**" for key in COST if key in fields['cost'])
        return costs+'입니다. 같은 지원금이 양쪽에 잡히는지 확인할 수 있도록 부담 관점별로 표시합니다.'
    if intent=='sources':
        return '과거 관측은 측정소와 대상 날짜를, 정책 예상은 계산 기록의 기준자료·시행 조건을 각각 확인합니다.'
    if intent=='ranking':
        if prior and prior['ranked'] and not any(fields[key] for key in ('harbor_added','window','species','cost','price_year')):
            return '원래 조건에서 추천된 후보는 '+', '.join(prior['ranked'])+'입니다. 순위 판단 전에 비용·대상 물질과 별도 제약을 확인하세요.'
        return '후보의 순위를 결정하려면 범위·중복 감축·비용·목표 물질·실행 여력을 먼저 확인하세요. 변경한 조건의 순위는 검토를 보류합니다.'
    opening = '발전소 실행안을 고정하고 하역 추가분을 따로 검토합니다. ' if fields['fixed_power'] else '하역장비 추가분을 따로 검토합니다. '
    if work['net'] is not None:
        value = _n(abs(work['net']),5)
        effect = '순감축 '+value+'kg' if work['net']>=0 else '순증가 '+value+'kg'
        return opening+f"같은 작업량 조건의 하역 추가 효과는 **{work['species']} {effect}**입니다. 기존 발전소 결과까지 합치려면 전력 공급 배출의 중복 여부를 확인하세요."
    missing = [label for key,(label,_) in HARBOR.items() if key not in fields['harbor']]
    if not work['species']:
        return opening+'먼저 계산할 직접 배출 물질을 알려주세요. 예: NOx.'
    if not work['window']:
        return opening+'같은 작업량 조건을 비교할 평가 시작일과 종료일을 알려주세요.'
    if missing:
        return opening+'계산에 더 필요한 입력은 '+', '.join(missing)+'입니다.'
    return opening+'기준과 대안의 하역 작업량이 같은지, 계수 물질이 평가 물질과 같은지 확인해 주세요.'


def build(fields,question,record=None):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    if (set(fields)!=set(empty()) or fields['intent'] not in TABS or set(fields['harbor'])-HARBOR.keys()
            or set(fields['cost'])-COST.keys() or any(type(fields[key]) is not bool for key in ('harbor_added','same_work','fixed_power'))):
        raise ValueError('비교 범위·비용 입력을 확인해 주세요.')
    prior = review_result(record['result']) if record else None
    if record and not prior:
        raise ValueError('저장된 후보의 배출원·기간을 확인할 수 없습니다.')
    work = evaluate(fields,prior)
    inputs = [_input('검토 지역',fields['region']['name'] if fields['region'] else '미지정'),
              _input('대상 물질',work['species'] or '미지정'),
              _input('평가 기간',' ~ '.join(work['window']) if work['window'] else '미지정')]
    if record:
        inputs.append(_input('검토한 계산 기록',record['revision'],'','저장된 계산','봉인 지문 '+record['result']['seal']))
    for key,(label,unit) in HARBOR.items():
        if key in fields['harbor']:
            inputs.append(_input(label,fields['harbor'][key],unit,'하역 추가 시나리오 입력'))
    for key,(label,unit) in COST.items():
        if key in fields['cost']:
            inputs.append(_input(label,fields['cost'][key],unit,'부담 범위를 구분한 사용자 금액'))
    if fields['price_year'] is not None:
        inputs.append(_input('가격연도',fields['price_year'],'년'))
    metrics = [_metric(label,work[key],'kg','하역 추가분 · 입력 가정') for key,label in RESULTS.items() if work[key] is not None]
    if fields['intent']=='funding':
        metrics = [_metric(label,fields['cost'][key],unit,'부담 주체별 입력 금액')
                   for key,(label,unit) in COST.items() if key in fields['cost']]
    limits = ['CAPSS 배출목록 추정과 에어코리아 농도 관측의 단위와 자료 역할을 구분합니다.',
              '하역장비와 전력 배출의 계산은 명시한 기간·물질·작업량의 별도 시나리오입니다. 공동 감축을 비교하려면 배출원 중복과 전력의 공급 경계를 확인합니다.',
              '공공 집행비와 민간 순부담에서 같은 지원금·이전금이 잡히는 경우, 지출 관점을 맞춘 뒤 사업비나 사회적 비용을 계산합니다.']
    power_note = ('고정 요청의 직접 배출·운전 조건은 원래 기록을 사용합니다.' if fields['fixed_power'] else
                  '비교 범위에 발전소가 들어 있으면 기존 운전 조건이 바뀌는지 확인합니다.')
    change_rows = [dict(항목=label,확인할_내용=detail) for label,detail in (
        ('기존 발전소',power_note+' 하역 전력 추가에 따른 공급 배출은 별도로 계산합니다.'),
        ('항만 하역','같은 작업량에서 줄어드는 경유와 늘어나는 전력에 해당 물질의 계수를 각각 적용합니다.'),
        ('공동 대기·건강','두 정책의 공동 배출로 바뀐 경우 동일 기상·지역의 모의, 노출·건강·비용을 다시 검토합니다.'))]
    for key,label in RESULTS.items():
        if work[key] is not None:
            change_rows.append(dict(항목=label,확인할_내용=f"{_n(work[key],5)} kg · {work['species']}"))
    tables = {SCOPE:_scope_rows(fields,prior,work),FUNDING:[dict(비용_관점=label,금액_원=fields['cost'].get(key),
        가격연도=fields['price_year'],근거='사용자 입력' if key in fields['cost'] else '별도 금액의 근거 필요') for key,(label,_) in COST.items()],
        CHANGES:change_rows,EVIDENCE:_source_rows(prior),RANKING:_ranking_rows(fields,prior,work)}
    doc = dict(model=VERSION,request=fields,work=work,prior=prior,
               region_name=fields['region']['name'] if fields['region'] else None,source_snapshot={'sources':SOURCES})
    return _envelope(KIND,'정책 평가 범위와 재계산 항목',_summary(fields,prior,record,work),metrics,[],inputs,doc,limits,
                     adapter_request=dict(fields=fields,question=question,record=record),tables=tables)


def validate_result(result):
    if result.get('document',{}).get('model')!=VERSION or build(**result['adapter_request'])!=result:
        raise ValueError('저장된 정책 범위가 입력·원래 계산과 일치하지 않습니다.')
    return result


def columns(result):
    doc = result['document']
    fields,work = doc['request'],doc['work']
    given = [EquationValue('검토 범위',' · '.join(str(item['value']) for item in result['inputs'][:3]))]
    steps,outputs = [],[]
    if fields['intent']=='funding' and fields['cost']:
        for key,(label,unit) in COST.items():
            if key in fields['cost']:
                value = _n(fields['cost'][key],0)+' '+unit
                given.append(EquationValue(label,value))
                steps.append(EquationValue(label,value+' · 입력 금액 조회'))
                outputs.append(EquationValue(label,value))
        return given,steps,outputs
    values = fields['harbor']
    for key,quantity,factor in [('onsite','fuel_l','fuel_factor'),('supply','grid_kwh','grid_factor')]:
        if work[key] is not None:
            label = RESULTS[key]
            a,b = _n(values[quantity],5),_n(values[factor],5)
            given.append(EquationValue(label,f'{a} {HARBOR[quantity][1]} · {b} {HARBOR[factor][1]}'))
            steps.append(EquationValue(label,f'{a} × {b} ÷ 1,000 = {_n(work[key],5)} kg'))
            outputs.append(EquationValue(label,_n(work[key],5)+' kg'))
    if work['net'] is not None:
        steps.append(EquationValue(RESULTS['net'],f"{_n(work['onsite'],5)} − {_n(work['supply'],5)} = {_n(work['net'],5)} kg"))
        outputs.append(EquationValue(RESULTS['net'],_n(work['net'],5)+' kg'))
    if not steps and doc['prior'] and fields['intent']=='scope':
        for row in doc['prior']['rows'][:2]:
            if 'before' in row and row['reduction'] is not None:
                label = row['name']+' '+row['primary']
                before,after,delta = (_n(row[key],8) for key in ('before','after','reduction'))
                given.append(EquationValue(label,f"원래 기준 {before} · 대안 {after} {row['unit']}"))
                steps.append(EquationValue(label,f"{before} − {after} ≈ {delta} {row['unit']}"))
                outputs.append(EquationValue(label,f"{delta} {row['unit']} · 저장 계산"))
        original = result['adapter_request']['record']['result']
        if original['kind']=='pathway':
            from .calculation_record import build as saved_columns
            from .pathway_selection import explain_pathway

            trace = explain_pathway(original['document'],include_local_comparison=False)
            if trace:
                applied,equations,analysis = saved_columns(original,pathway=trace)
                return [*given,*applied[:3]],equations[:4],analysis[:4]
    if not steps:
        steps.append(EquationValue('수치 계산 보류','기록의 정책·배출원·평가기간과 같은 기준의 입력을 확인합니다.'))
        outputs.append(EquationValue('현재 검토 범위',TABS[fields['intent']]))
    return given,steps,outputs
