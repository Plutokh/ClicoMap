"""Expose the values and substitutions used for each bus alternative."""

from decimal import Decimal

from clicomap.planning.bus_lifecycle import (
    ARMS, BUDGET, CAPSS, CAPSS_ROWS, CERTIFICATION, NOTICE, PER_BUDGET, PLAN_COUNT, ROAD_MEASUREMENT, SPECS,
    assess, suncheon,
)
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'bus_lifecycle'
TITLE = '마을버스 교체·매연저감장치 비교'
METHOD = '차량군별 운행 개월 수에 대당 연간 PM10 감축량과 정비비를 각각 곱해 비교합니다.'
EVIDENCE = '장치 인증번호·차량번호와 부착 확인서, 튜닝검사 결과를 대조해 설치를 확인합니다. 실도로 PM10은 노선·속도·적재·장치 상태를 맞춘 전후 입자 질량 측정으로 검증합니다.'


def _operand(value):
    literal = f'{Decimal(str(value)):,f}'
    return literal.rstrip('0').rstrip('.') if '.' in literal else literal


def _proof(fields, work):
    rows = {}

    def add(key, label, value, unit, expression, basis):
        shown = n(value)
        sign = '=' if float(shown.replace(',','')) == value else '≈'
        rows[key] = dict(label=label, value=value, unit=unit, expression=f'{expression} {sign} {shown} {unit}', basis=basis)

    if suncheon(fields.get('place')):
        add('budget','순천시 DPF 지원 편성액',PLAN_COUNT*PER_BUDGET,'원',f'{n(PER_BUDGET)} × {PLAN_COUNT}',
            '2026년 1회 추경 예산서 · 집행 여부 및 부착비는 별도')
        count = fields.get('dpf_count')
        if count is not None and count>PLAN_COUNT:
            add('gap','장치안 공고 계획 대비 초과',count-PLAN_COUNT,'대',f'{count} − {PLAN_COUNT}','2026년 시 전체 계획 대비')
    factors = {key:_operand(value) for key,value in work['factors'].items() if value is not None}
    if work['reference_factor'] is not None and ('old_replace' not in fields or 'old_dpf' not in fields):
        year, coefficient, exponent = CAPSS_ROWS[fields['capss_class']]
        expression = f'{coefficient} × {_operand(fields["speed"])}^({exponent})'
        add('reference','기존 차량 CAPSS PM10 계수',work['reference_factor'],'g/km',expression,'시내 경유버스 '+year+' · 배기관 PM10')
        for key in ('old_replace','old_dpf'):
            if key not in fields:
                factors[key] = f'({expression})'

    for key, arm in work['arms'].items():
        label = ARMS[key]
        rate = work['rates'][key]
        if rate is not None:
            if key+'_rate' in fields:
                rate_expression = _operand(rate)
            elif key=='replace':
                rate_expression = f"{_operand(fields['replace_km'])} × ({factors['old_replace']} − {factors['new_replace']}) ÷ 1,000"
            else:
                rate_expression = f"{_operand(fields['dpf_km'])} × {factors['old_dpf']} × {_operand(fields['dpf_eff'])}% ÷ 1,000"
            if key+'_rate' not in fields:
                add(key+'_rate',label+' 대당 연간 PM10 감축',rate,'kg/대·년',rate_expression,'입력한 차량 활동과 배출계수')
        if arm['months'] is not None:
            stops = ' + '.join(f'{count} × {min(stop,fields["horizon"])}' for count,stop in work['groups'][key])
            add(key+'_months',label+' 차량군 합산 운행',arm['months'],'대·개월',stops,'각 차량군 대수 × 평가기간 안의 운행 기간')
        for metric, suffix, unit, factor in (('direct','누적 직접 PM10','kg',rate),
                                             ('maintenance','누적 정비비','원',fields.get(key+'_maint'))):
            if arm[metric] is not None:
                operand = f'({rate_expression})' if metric=='direct' and key+'_rate' not in fields else _operand(factor)
                add(key+'_'+metric,label+' '+suffix,arm[metric],unit,f"{n(arm['months'])} × {operand} ÷ 12",
                    '차량군 합산 운행 개월 × 대당 연간 값 ÷ 12')
        if arm['capital'] is not None:
            add(key+'_capital',label+' 초기 구매·설치비',arm['capital'],'원',f"{arm['count']} × {n(fields[key+'_install'])}",
                '구매·부착 시 전액 지출하는 가정')

    if book:=work['book']:
        life, cost = fields['life'], fields['dpf_install']
        for key, group, label in (('before','planned','당초'), ('after','groups','변경')):
            terms = ' + '.join(f'{count} × {n(cost)} × max({life} − {stop}, 0) ÷ {life}' for count,stop in work[group]['dpf'])
            add('book_'+key,label+' 폐차 시 장부 미상각액',book[key],'원',terms,'균등배분 잔여액 · 구매·설치 때의 현금지출 별도')
        add('book_gap','미상각액 증가',book['difference'],'원',f"{n(book['after'])} − {n(book['before'])}",'당초와 변경 일정의 장부 미상각액 차이')
    if grant:=work['grant']:
        terms = ' + '.join(f"{count} × {n(fields['grant_received'])} × {rate}%" for count,_,rate in grant['rows'])
        add('grant','장치안 보조금 회수 추정',grant['amount'],'원',terms,'시 공고의 사용기간별 회수율 · 차량별 실제 지급 단가와 회수 대상이라는 조건')

    for i, change in enumerate(work['switches']):
        start, left, end, right = change['segment']
        month, through = change['month'], change['through']
        formula = (f'{start} + ({end} − {start}) × {n(abs(left))} ÷ ({n(abs(left))} + {n(abs(right))})'
                   if end-start==1 else f'{start} + 1')
        basis = f"이후 {ARMS[change['leader']]} 우세" + (f' · {n(through)}개월까지 동률' if through>month else '')
        add(f'cross_{i}','누적 감축량 교차 시작' if through>month else '누적 감축량 교차',month,'개월',formula,basis)

    preferred = {
        'compare': ('replace_direct','dpf_direct','replace_maintenance','dpf_maintenance','reference','replace_months','dpf_months','gap','budget'),
        'retirement': ('book_before','book_after','book_gap','grant','dpf_capital','budget'),
        'cross': (*[key for key in rows if key.startswith('cross_')],'replace_direct','dpf_direct','gap','budget'),
        'evidence': ('budget','gap'),
    }[fields['view']]
    return rows,[rows[key] for key in preferred if key in rows][:4]


def build(fields, question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess(fields)
    view = fields['view']
    inputs = [_input('대상 지역',fields['place'])] if fields.get('place') else []
    inputs += [_input(label,fields[key],unit) for key,(label,unit,_) in SPECS.items() if key in fields]
    if fields.get('operate_to_end') and 'horizon' in fields:
        inputs.append(_input('별도 일정이 없는 차량의 운행 기간',fields['horizon'],'개월',basis='사용자가 평가 종료까지로 선택'))
    if 'advance' in fields and work['scope']:
        inputs.append(_input('조기폐차 변경 범위','장치안 전체' if work['scope']=='all' else '먼저 폐차할 장치 차량',
                             basis='사용자 선택' if fields.get('advance_scope') else '분리한 차량군이 없어 장치안 전체 적용'))
    sources = [CERTIFICATION,ROAD_MEASUREMENT]
    if fields.get('capss_class'):
        year = CAPSS_ROWS[fields['capss_class']][0]
        sources.append(CAPSS)
        inputs.append(_input('기존 차량 CAPSS 구간',f'시내 경유버스 · {year}',basis='사용자 선택 · CAPSS 대용식',source=CAPSS['url']))
        for key in ('old_replace','old_dpf'):
            if key not in fields and work['reference_factor'] is not None:
                inputs.append(_input(SPECS[key][0],work['reference_factor'],'g/km',basis='사용자 차속으로 계산한 CAPSS 대용값',source=CAPSS['url']))
    if fields.get('electric') and 'new_replace' not in fields:
        inputs.append(_input(SPECS['new_replace'][0],0,'g/km',basis='사용자 선택 · 전기버스 배기관'))
    if suncheon(fields.get('place')):
        sources = [NOTICE,BUDGET,*sources]
        inputs += [_input('순천시 DPF 공고 계획',PLAN_COUNT,'대',basis='공고의 시 전체 계획',source=NOTICE['url']),
                   _input('순천시 DPF 편성 단가',PER_BUDGET,'원/대',basis='1회 추경 예산 편성 단가',source=BUDGET['url'])]
    if work['grant'] is not None:
        terms = ' · '.join(f'{count}대: {stop}개월, 회수율 {rate}%' for count,stop,rate in work['grant']['rows'])
        inputs.append(_input('회수율 적용',terms,basis='공고 첨부 참고 2',source=NOTICE['url']))

    rows,shown = _proof(fields,work)
    summary = EVIDENCE if view=='evidence' else ' · '.join(f"{r['label']} {n(r['value'])} {r['unit']}" for r in shown)+'.' if shown else METHOD
    if view=='cross' and work['monthly'] and not work['switches']:
        summary = '입력한 평가 기간에 누적 감축량의 우세 방향이 바뀌지 않습니다. '+summary
    if view=='retirement' and fields.get('grant_terms') and not work['grant']:
        summary += ' 보조금 회수는 실제 지급액과 회수 대상 여부를 확인해 따로 계산합니다.'
    if view=='retirement' and suncheon(fields.get('place')) and not fields.get('grant_terms'):
        summary += ' 순천시 공고는 지원 차량에 2년 의무운행과 조기 말소 시 회수 기준을 둡니다.'
    if view=='compare' and 'gap' in rows and rows['gap'] not in shown:
        summary += ' 장치안 대수는 순천시 공고의 전체 계획보다 많습니다.'
    notes = [
        '감축량은 운행 기간에 고르게 쌓인다고 가정한 배기관 직접 PM10입니다. 도로 재비산먼지, PM2.5 농도, 건강 효과에는 별도 근거가 필요합니다.',
        '정비비는 운행 기간에만 발생하는 명목액입니다. 설치비의 장부 미상각액과 실제 지급 보조금의 회수 추정을 따로 표시합니다.',
        '인증 및 부착 자료만으로 실도로 감축량을 확인하기 어렵습니다. 질량 측정 방식과 전후 조건, 필터 재생·정비 기록을 함께 확인하세요.',
    ]
    if suncheon(fields.get('place')):
        notes.append('순천시 공고와 추경은 시 전체 지원 계획과 편성 단가입니다. 차량별 지원 대상, 실제 지급액과 설치·정비비는 별도입니다. 회수율 사용기간은 검사 완료일부터 규정상 신청일 기준으로 산정합니다.')
        notes.append('공고상 1종 DPF 필터 청소 지원은 연 1회, 3년입니다. 실제 청소 단가와 해당 차량의 나머지 정비비는 확인이 필요합니다.')
    if fields.get('capss_class'):
        notes.append('CAPSS 배출계수는 같은 차종과 실적용연식의 대용값입니다. 교체 전·장치 부착 전 차량군의 차종과 속도가 다르면 각각의 계수를 입력합니다.')

    tables = {}
    if rows:
        tables['수치 대입'] = [{'지표':r['label'],'대입식':r['expression'],'적용 근거':r['basis']} for r in rows.values()]
    schedules = [{'대안':ARMS[key],'대수':count,'당초 운행(개월)':old,'적용 운행(개월)':stop}
                 for key in ARMS for (count,old),(_,stop) in zip(work['planned'][key],work['groups'][key],strict=True)]
    if schedules:
        tables['차량군 일정'] = schedules
    if view=='evidence':
        tables['설치·실도로 확인'] = [
            {'확인 대상':'인증·설치','자료':'장치 인증·부착 확인서, 차량 등록, 튜닝·성능유지 검사'},
            {'확인 대상':'실도로 직접 PM10','자료':'입자 질량의 전후 시험, 비교 노선·차속·적재·유지관리 기록'},
        ]
    return _envelope(KIND,TITLE,summary,[_metric(r['label'],r['value'],r['unit'],r['basis']) for r in shown],[],inputs,
        dict(work=work,proof=shown,method=METHOD,scope_pending=not shown,source_snapshot={'sources':sources}),notes,
        adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if build(**result['adapter_request'])!=result:
        raise ValueError('마을버스 비교 입력과 계산 기록이 일치하지 않습니다.')
    return result


def columns(result):
    view = result['adapter_request']['fields']['view']
    groups = (
        ('차량과 평가 기간',('대상 지역','교체 대수','장치 부착 대수','공통 평가 기간')),
        ('운행 일정',('먼저 폐차','장치 차량의 기본','교체안의 감축 대상','별도 일정','폐차를 앞당기는','조기폐차 변경')),
        ('대당 감축·정비비',('교체 대당 연간','장치 대당 연간','교체 차량 대당','장치 차량 대당','교체 전 차량','교체 후 차량','장치 부착 전','장치 실도로','기존 차량')),
        ('설치비·지원 조건',('교체 대당 구매가','장치 대당 설치비','장치 설치비 배분','장치 대당 실제','회수율','순천시 DPF')),
    )
    if view=='retirement':
        groups = (groups[0],groups[1],('설치비·지원 조건',('장치 대당 설치비','장치 설치비 배분','장치 대당 실제','회수율','순천시 DPF')))
    elif view=='evidence':
        groups = (groups[0],groups[3])
    applied = []
    for label, keys in groups:
        values = []
        for row in result['inputs']:
            if row['label'].startswith(keys):
                value = n(row['value']) if type(row['value']) in (int,float) else row['value']
                values.append(f"{row['label']} {value} {row['unit']}".strip())
        if values:
            applied.append(EquationValue(label,' · '.join(values)))
    shown = result['document']['proof']
    return (applied or [EquationValue('검토 대상',TITLE)],
            [EquationValue(row['label'],row['expression']) for row in shown] or [EquationValue('계산 규칙',METHOD)],
            [EquationValue(row['label'],f"{n(row['value'])} {row['unit']}") for row in shown]
            or [EquationValue('검토 상태',EVIDENCE if result['adapter_request']['fields']['view']=='evidence' else '계산 조건 확인 중')])
