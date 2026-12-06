"""Present the same two investment cases and trace the two air boundaries."""

from clicomap.planning.forklift_priority import ARMS, CAPSS, CHANGWON_PLAN, MINISTRY, NOTICE, OSH, PEMS, PUBLIC_COST, SPECS, ZONES, assess
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'forklift_priority'
TITLE = '지게차 실내·야외 전동화 비교'
METHOD = '같은 예산에서 실내 한정안과 야외 우선안을 비교합니다. 야외 우선안은 야외에 먼저 쓰고 남은 예산으로 실내 장비를 바꿉니다.'
POWER = '동일한 작업의 실측 평균 엔진 축출력을 우선 사용합니다. 정격출력만 확인되면 실제 엔진 부하율을 곱해 평균 축출력을 추정합니다.'
BOUNDARY = '작업장 농도는 실내 발생량과 환기 자료로, 도시 직접배출량은 야외 발생량과 실내에서 외부로 나가는 질량으로 따로 평가합니다.'


def _proof(fields,work):
    rows = {}

    def add(key,label,value,unit,formula,basis):
        output = n(value)
        sign = '=' if float(output.replace(',',''))==value else '≈'
        rows[key] = dict(label=label,value=value,unit=unit,expression=f'{formula} {sign} {output} {unit}',basis=basis)

    portfolio = work['portfolio']
    def fuel_formula(arm, index):
        endpoint = arm['endpoints'][index]
        terms = []
        for zone,ratio in zip(ZONES,endpoint['ratios'],strict=True):
            if ratio:
                allocation = n(endpoint[zone])
                terms.append(allocation if ratio==1 else f"{allocation} × {arm['picks'][zone]}/{portfolio['counts'][zone]}")
        return ' + '.join(terms) or '0'

    for key,total in portfolio['counts'].items():
        other = 'outdoor' if key=='indoor' else 'indoor'
        if key not in fields and total is not None:
            add('count_'+key,ZONES[key]+' 대상 풀',total,'대',f"{n(fields['fleet'])} − {n(fields[other])}",'같은 장비군에서 실내·야외가 겹치지 않음')
    for arm,data in portfolio['arms'].items():
        cap = fields['budget']
        costs,counts = portfolio['costs'],portfolio['counts']
        i,o = (data['picks'][key] for key in ZONES)
        formula = (f"min({counts['indoor']}, ⌊{n(cap)} ÷ {n(costs['indoor'])}⌋)" if arm=='indoor' else
                   f"{o} + min({counts['indoor']}, ⌊({n(cap)} − {o} × {n(costs['outdoor'])}) ÷ {n(costs['indoor'])}⌋)")
        add(arm+'_count',ARMS[arm]+' 전환',i+o,'대',formula,
            f'실내 {i}대·야외 {o}대 · 기기별 개조비와 예산 상한')
        add(arm+'_used',ARMS[arm]+' 개조비',data['used'],'원',f"{i} × {n(costs['indoor'])} + {o} × {n(costs['outdoor'])}",'대수 × 공통 범위의 대당 개조비')
        if data['fuel'] is not None:
            low,high = data['fuel']
            if low==high:
                add(arm+'_fuel',ARMS[arm]+' 대체 연료',high,'L/년',fuel_formula(data,1),'확인한 연료 범위와 대상 비중')
            if data['kg'] is not None:
                for index,(bound,value) in enumerate(zip(('lo','hi'),data['kg'],strict=True)):
                    if bound=='lo' and data['kg'][0]==data['kg'][1]:
                        continue
                    suffix = ' 하한' if bound=='lo' else ' 상한' if data['kg'][0]!=data['kg'][1] else ''
                    add(arm+'_'+bound,ARMS[arm]+' 직접 '+fields['species']+suffix,value,'kg/년',
                        f"({fuel_formula(data,index)}) × {n(fields['fuel_factor'])} ÷ 1,000",'대체 가능한 연료량에 같은 직접 배출계수 적용')

    activity = work['activity']
    if activity['power'] is not None:
        applied = n(fields['average']) if 'average' in fields else f"{n(fields['rated'])} × {n(activity['load'])}%"
        add('power','계산에 사용한 평균 엔진 축출력',activity['power'],'kW',applied,'실측 평균 우선' if 'average' in fields else '정격출력과 대표 엔진 부하율로 추정')
        if activity['proxy'] is not None and 'average' in fields:
            add('nameplate','정격×부하 기준 비교값',activity['proxy'],'kW',f"{n(fields['rated'])} × {n(activity['load'])}%",'실측과 대조할 참고값')
    if activity['ratio'] is not None:
        add('ratio','가동 변화에 따른 감축 배율',activity['ratio'],'배',
            f"{n(fields['after_h'])} ÷ {n(fields['before_h'])}",'같은 연간 가동일·장비·부하·축일 계수')
    for key,label in (('before','변경 전'),('after','변경 후')):
        if activity['direct'][key] is not None:
            add(key,label+' 연간 직접 '+fields['species']+' 감축',activity['direct'][key],'kg/년',
                f"{n(activity['power'])} × {n(fields[key+'_h'])} × {n(fields['affected'])} × {n(fields['days'])} × {n(activity['factor'])} ÷ 1,000",
                '평균 축출력 × 하루 가동 × 대수 × 가동일 × 직접 배출계수')
    if None not in (activity['direct']['before'],activity['direct']['after']):
        before,after = activity['direct'].values()
        add('delta','가동 변경에 따른 감축량 차이',after-before,'kg/년',f'{n(after)} − {n(before)}','변경 후에서 변경 전의 연간 직접 감축을 차감')

    limits = work['boundaries']
    if limits['flow'] is not None:
        add('flow','실외공기 환기량',limits['flow'],'m³/h',f"{n(fields['room_volume'])} × {n(fields['ach'])}",'작업장 체적 × 외기교환율')
    if limits['concentration'] is not None:
        add('room','작업장 평균 농도 감소 추정',limits['concentration'],'µg/m³',f"{n(fields['room_rate'])} × 1,000,000 ÷ {n(limits['flow'])}",
            '같은 환기에서 완전혼합 정상상태 · 개인 노출은 별도')
    if limits['exported'] is not None:
        add('exported','실내에서 외부로 나가는 배출의 감축',limits['exported'],'kg/년',f"{n(fields['indoor_mass'])} × {n(fields['release'])}%",'연간 실내 발생 감축 × 실외 유출률')
    if limits['city'] is not None:
        add('city','도시 배출원 직접 배출 감축',limits['city'],'kg/년',f"{n(fields['outdoor_mass'])} + {n(limits['exported'])}",'야외의 직접 배출과 실내에서 밖으로 빠져나온 배출')
    prefer = {
        'portfolio': ('indoor_lo','indoor_hi','outdoor_lo','outdoor_hi','indoor_count','outdoor_count','indoor_used','outdoor_used','count_indoor','count_outdoor'),
        'hours': ('before','after','delta','ratio','power'),
        'power': ('power','nameplate'),
        'boundaries': ('room','city','exported','flow'),
    }[fields['view']]
    return rows,[rows[key] for key in prefer if key in rows][:4]


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess(fields)
    view = fields['view']
    portfolio = work['portfolio']
    rows,shown = _proof(fields,work)
    sources = [PEMS,MINISTRY]
    if '창원시' in fields.get('place',''):
        sources.append(NOTICE)
    if view=='boundaries':
        sources.append(OSH)
    inputs = [_input('대상 지역',fields['place'])] if fields.get('place') else []
    inputs += [_input(label,fields[key],unit) for key,(label,unit,_) in SPECS.items() if key in fields]
    if 'species' in fields:
        inputs.append(_input('대상 물질',fields['species']))
    activity = work['activity']
    if view in ('hours','power') and fields.get('capss_load') and 'load' not in fields:
        sources.append(CAPSS)
        inputs.append(_input(SPECS['load'][0],activity['load'],'%',basis='CAPSS 건설장비 대표 부하율 대용값',source=CAPSS['url']))
    if view in ('hours','power') and (reference:=activity['reference']):
        if CAPSS not in sources:
            sources.append(CAPSS)
        lower,upper,value = reference
        inputs.append(_input(SPECS['shaft_factor'][0],value,'g/kWh축',basis=f"CAPSS {fields['tier']} · 정격 {lower} 이상 {upper} 미만 kW",source=CAPSS['url']))
    if view=='portfolio':
        for key,count in portfolio['counts'].items():
            if count is not None and key not in fields:
                inputs.append(_input(SPECS[key][0],count,'대',basis='전체 대수에서 다른 구역 대수를 차감'))
            if fields.get('public_cost') and key+'_cost' not in fields:
                inputs.append(_input(SPECS[key+'_cost'][0],PUBLIC_COST,'원',basis='2톤급 리튬이온 공표 장치가격 참고값',source=MINISTRY['url']))
        if fields.get('pooled_fuel') or fields.get('fuel_only'):
            inputs.append(_input('연료 원장 범위','부서 총량 · 대상 지게차 전용 확인' if fields.get('fuel_only') else '부서 총량만 확인',basis='사용자 응답'))
        if fields.get('uniform'):
            inputs.append(_input('구역 내 연료 배분','대당 균등',basis='사용자 선택 가정'))
    if view=='hours' and fields.get('same_duty'):
        inputs.append(_input('변경 조건','같은 장비·부하·가동일',basis='사용자 확인'))
    if view=='boundaries' and fields.get('same_room'):
        inputs.append(_input('실내 모형','같은 환기의 완전혼합 정상상태',basis='사용자 선택 가정'))

    summary = ' · '.join(f"{r['label']} {n(r['value'])} {r['unit']}" for r in shown)+'.' if shown else {'portfolio':METHOD,'hours':POWER,'power':POWER,'boundaries':BOUNDARY}[view]
    if view=='portfolio':
        if fields.get('pooled_fuel') and not fields.get('fuel_only'):
            summary += ' 부서 총량은 확인했습니다. 먼저 비교 대상 지게차에 쓰인 연료 범위를 확인합니다.'
        arms = portfolio['arms']
        if len(arms)==2 and all(row['kg'] is not None for row in arms.values()):
            i,o = (row['kg'] for row in arms.values())
            if i[0]>o[1] or o[0]>i[1]:
                summary += ' 입력한 범위에서 '+ARMS['indoor' if i[0]>o[1] else 'outdoor']+'의 직접 감축량이 더 큽니다.'
            elif i[0]!=i[1] or o[0]!=o[1]:
                summary += ' 두 안의 감축 범위가 겹칩니다. 장비별 급유 기록이나 구역별 배분 근거를 확보하면 범위를 좁힐 수 있습니다.'
    if view=='power' and shown:
        summary += ' '+POWER
    if view=='boundaries' and shown:
        summary += ' 작업자 개인 노출은 체류시간·호흡영역 측정, 도시 농도는 확산 모의로 평가합니다.'
    if view=='boundaries' and fields.get('same_room') and work['boundaries']['concentration'] is None:
        summary += ' 같은 환기의 완전혼합 정상상태를 적용합니다.'
    limitations = [
        '공통 예산 비교는 구역별 단일 개조 단가와 정수 대수로 계산합니다. 충전기, 공사와 운영 비용은 이 개조비에 따로 포함해야 합니다.',
        '공개 장치가격은 지정된 2톤급 개조 규격의 참고값입니다. 개별 장비 적격, 고시상 총 물량과 승인 금액은 공고와 계약을 확인합니다.',
        '직접 배기관 감축량은 동일 작업을 수행하는 전기 지게차로 교체하는 조건입니다. 충전 전력의 발전 배출은 별도입니다.',
        '개별 급유 기록이 빠지면 부서 총량을 선택 장비의 실적으로 바꾸기 어렵습니다. 같은 구역 대당 균등 가정을 선택하면 그 조건을 표시합니다.',
        '실내 모형은 완전혼합 정상상태와 같은 외기환기를 가정합니다. 개인위해·준수 판정과 도시 대기농도는 별도 계측·모의가 필요합니다.',
    ]
    if NOTICE in sources:
        limitations.append(f'창원시 2026-374호 공고의 2톤급 전동화 예정은 시 전체 {CHANGWON_PLAN}대입니다. 계획과 기업별 선정·계약 금액을 구분합니다.')
    if CAPSS in sources:
        limitations.append('CAPSS 계수와 대표 부하율은 환경부 배출목록의 참고값입니다. 실측 엔진 부하와 현장 감축 자료에 따라 대체할 수 있습니다.')
    tables = {}
    if rows:
        tables['수치 대입'] = [{'지표':row['label'],'대입식':row['expression'],'적용 근거':row['basis']} for row in rows.values()]
    if view=='portfolio' and portfolio['arms']:
        tables['안별 대수·예산·연료 범위'] = [
            {'대안':ARMS[key],'실내(대)':data['picks']['indoor'],'야외(대)':data['picks']['outdoor'],'개조비(원)':data['used'],'잔액(원)':data['left'],
             '연료 범위(L/년)':'–'.join(n(x) for x in data['fuel']) if data['fuel'] is not None else '원장 범위 확인'} for key,data in portfolio['arms'].items()]
    if view=='portfolio' and NOTICE in sources:
        tables['창원 공고 범위'] = [{'항목':'2톤급 지게차 전동화','시 전체 예정(대)':CHANGWON_PLAN,'비용 기준':'지정 규격에 따른 장치가격 · 기업별 선정은 별도'}]
    if view=='boundaries':
        tables['계산 경계'] = [
            {'대상':'작업장 공간 평균','필요 자료':'실내 시간당 배출, 체적, 외기 환기량'},
            {'대상':'개인 노출','필요 자료':'호흡영역 시료·체류시간·작업 상세'},
            {'대상':'도시 직접배출량','필요 자료':'연간 야외량, 실내 발생량과 실외 유출률'},
            {'대상':'도시 대기농도','필요 자료':'배출 위치, 기상, 확산·화학 모의'},
        ]
    return _envelope(KIND,TITLE,summary,[_metric(r['label'],r['value'],r['unit'],r['basis']) for r in shown],[],inputs,
        dict(work=work,proof=shown,method=METHOD,scope_pending=not shown,source_snapshot={'sources':sources}),limitations,
        adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if build(**result['adapter_request'])!=result:
        raise ValueError('지게차 비교 기록과 계산 입력이 일치하지 않습니다.')
    return result


def columns(result):
    groups = {
        'portfolio': (('같은 장비군과 예산',('대상 지역','비교할 경유','두 안의','실내 지게차','야외 지게차')),('대당 비용',('실내 대당','야외 대당')),('연료와 배출계수',('대상 물질','부서 연간','연료 원장','실내 지게차 연료','구역 내','경유 사용량'))),
        'hours': (('변경 범위',('대상','변경','가동시간이','연간 가동일')),('엔진 계수',('기존 엔진','평균 엔진','실측 평균','엔진 축일'))),
        'power': (('엔진과 계측',('대상 지역','기존 엔진','평균 엔진','실측 평균')),),
        'boundaries': (('작업장',('대상','실내 발생 감소량','작업장 체적','시간당','실내 모형')),('도시 질량',('실내 연간','야외 연간','실내 발생의'))),
    }[result['adapter_request']['fields']['view']]
    applied = []
    for label,prefixes in groups:
        values = [f"{r['label']} {n(r['value']) if type(r['value']) in (int,float) else r['value']} {r['unit']}".strip()
                  for r in result['inputs'] if r['label'].startswith(prefixes)
                  and not (label=='같은 장비군과 예산' and r['unit']=='%')]
        if values:
            applied.append(EquationValue(label,' · '.join(values)))
    shown = result['document']['proof']
    return (applied or [EquationValue('평가 대상',TITLE)],
            [EquationValue(r['label'],r['expression']) for r in shown] or [EquationValue('계산 규칙',result['summary'])],
            [EquationValue(r['label'],f"{n(r['value'])} {r['unit']}") for r in shown] or [EquationValue('검토 상태','계산 조건 확인 중')])
