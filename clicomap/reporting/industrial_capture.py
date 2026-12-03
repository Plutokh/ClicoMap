"""Connect the hood and filter mass ledger to result, proof, and evidence."""

from copy import deepcopy

from clicomap.assistant.conversation_models import _envelope, _input, _metric
from clicomap.planning.industrial_capture import INPUTS, KIND, RATE_KEYS, assess, missing
from clicomap.reporting.calculation_record import EquationValue


EPA = dict(title='미국 EPA · 산업 비산입자 포집·집진 6.3절',
           url='https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=9101R1P5.TXT')
SCENARIOS = {'baseline':'기준', 'hood':'후드만 개선', 'joint':'후드·집진기 동시 개선'}
PARTS = {'uncaptured':'후드 미포집', 'collected':'집진기 제거', 'outlet':'집진기 통과'}
THRESHOLD = '미제거량이 같은 집진기 제거율'
MEASURED = {'inlet':'장치 입구 질량유량','outlet':'장치 출구 질량유량','efficiency':'입·출구 질량유량 기준 제거율'}
MASS_BASIS = {'same':'기준과 대안의 발생량 동일', 'proportional':'원료 톤당 발생량을 유지해 이송량 비율로 환산'}
METHOD = '후드가 포집한 먼지만 집진기로 전달합니다. 미포집 질량과 집진기 통과 질량을 더하면 공정의 미제거 질량입니다.'
MEASUREMENT = ('입·출구 농도만으로 후드에서 놓친 먼지는 확인할 수 없습니다. 같은 입경·시간대·건조 표준 조건의 '
               '농도와 유량을 각각 곱하면 집진기 내부 경로의 질량유량을 비교할 수 있습니다. '
               '미포집 경로는 같은 기간의 공정 물질수지 또는 별도 포집·측정이 필요합니다.')


def n(value):
    return f'{0 if abs(value)<0.0000005 else value:,.6f}'.rstrip('0').rstrip('.')


def _direction(proof):
    lower,upper = proof['endpoints']
    if abs(lower)<1e-10 and abs(upper)<1e-10:
        return '공통 제거율 0~100%에서 두 조건의 미제거량이 같습니다.'
    if lower>=-1e-10 and upper>=-1e-10:
        return '공통 제거율 0~100%에서 대안이 기준보다 적어지는 구간이 없습니다.'
    if lower<=1e-10 and upper<=1e-10:
        return '공통 제거율 0~100%에서 대안이 기준보다 늘어나는 구간이 없습니다.'
    direction = '높으면' if proof['slope']>0 else '낮으면'
    return f"집진기 제거율이 {proof['crossing']:.2f}%{('보다 '+direction)} 미제거량이 줄어듭니다."


def build(fields,question):
    fields = deepcopy(fields)
    work = assess(fields)
    measurement = fields['mode']=='measurement'
    inputs = [_input(label,fields[key],unit,fields.get('basis_'+key,'사용자 입력(미검증)'))
              for key,(label,unit,_,_) in INPUTS.items() if key in fields and (key.endswith(('_conc','_flow'))==measurement)]
    if 'place' in fields:
        inputs.insert(0,_input('대상 지역',fields['place']['name'],'','사용자 지정 범위'))
    if 'species' in fields:
        inputs.insert(0,_input('먼지 입경',fields['species'],'','사용자 지정 입경'))
    if not measurement and fields.get('mass_basis'):
        inputs.append(_input('기준·대안 발생량 관계',MASS_BASIS[fields['mass_basis']], '', '사용자가 선택한 시나리오 가정'))
    if measurement and fields.get('matched'):
        inputs.append(_input('입·출구 측정 기준 일치','같은 입경·동시간·건조 표준 조건','','사용자가 확인한 계측 범위'))
    metrics, rows, series = [],[],[]
    summary = MEASUREMENT if measurement else METHOD
    if measurement:
        for key,label in MEASURED.items():
            if key in work:
                metrics.append(_metric(label,work[key],'%' if key=='efficiency' else 'kg/h','사용자가 맞춘 장치 경계'))
        if 'efficiency' in work:
            summary = f"입구 {n(work['inlet'])} → 출구 {n(work['outlet'])}kg/h, 장치 경계 제거율 {n(work['efficiency'])}%입니다. "+MEASUREMENT
        if work.get('efficiency',0)<0:
            summary += ' 출구 질량유량이 입구보다 큽니다. 두 지점의 측정과 추가 유입을 확인해 주세요.'
        if work.get('inlet')==0 and 'outlet' in work:
            summary += ' 입구 질량유량이 0이라 상대 제거율은 정의되지 않습니다.'
    else:
        scenarios = work['scenarios']
        baseline = scenarios.get('baseline',{}).get('residual')
        for key,side in scenarios.items():
            label = SCENARIOS[key]
            metrics.append(_metric(label+' 미제거 먼지',side['residual'],'kg/년','같은 공정 경계의 입력 조건'))
            rows.append({'대안':label,'방지 전 발생량 (kg/년)':side['generated'],
                         '후드 미포집 (kg/년)':side['uncaptured'],'집진기 제거 (kg/년)':side['collected'],
                         '집진기 통과 (kg/년)':side['outlet'],'미제거 합계 (kg/년)':side['residual'],
                         '기준 대비 (kg/년)':side['residual']-baseline if baseline is not None else None})
            series.extend({'대안':label,'경로':part,'kg/년':side[name]} for name,part in PARTS.items())
        if len(scenarios)>1:
            summary = '공정 미제거 먼지 '+', '.join(f"{SCENARIOS[key]} {n(side['residual'])}kg/년" for key,side in scenarios.items())+'.'
            if baseline is not None:
                key = 'joint' if 'joint' in scenarios else 'hood'
                change = scenarios[key]['residual']-baseline
                direction = '감소' if change<0 else '증가'
                summary += (f' 기준 대비 {SCENARIOS[key]}에서 {n(abs(change))}kg/년 {direction}합니다.'
                            if abs(change)>1e-9 else f' 기준과 {SCENARIOS[key]}의 미제거량이 같습니다.')
        elif proof:=work.get('threshold'):
            summary = '원료 톤당 발생량과 양쪽 집진기 제거율을 같게 둔 조건이라면 '+_direction(proof)
            if 0<=proof.get('crossing',-1)<=100:
                metrics.append(_metric(THRESHOLD,proof['crossing'],'%','같은 원료 톤당 발생량·집진기 제거율의 조건부 경계'))
    limitations = [
        '미제거 질량은 포집되지 않은 먼지와 집진기 통과분의 합입니다. 각각의 실외 유출 비율이 있어야 실외 방출로 환산할 수 있습니다.',
        '같은 입경·공정·기간의 질량을 사용합니다. 농도 제거율은 입·출구 유량이 확인돼야 질량 제거율로 해석할 수 있습니다.',
        '장치 비교는 포집된 질량이 별도 덕트 손실·우회를 거치지 않고 집진기로 들어가는 조건입니다.',
        '설계값과 사용자가 실측이라고 밝힌 수치는 근거 항목으로 표시합니다. EPA 자료는 물질수지 구조의 근거로 쓰며 수치를 대체하지 않습니다.',
    ]
    return _envelope(KIND,'후드 포집·집진기 질량유량' if measurement else '산업 공정 후드·집진기 비교',
                     summary,metrics,[],inputs,dict(method=MEASUREMENT if measurement else METHOD,work=work,
                     source_snapshot={'sources':[EPA]},flow_chart=series),limitations,
                     adapter_request={'fields':fields,'question':question},tables={'먼지 질량 흐름':rows} if rows else {})


def validate_result(result):
    raw = result['adapter_request']
    if build(raw['fields'],raw['question'])!=result:
        raise ValueError('산업 후드·집진기 계산 기록이 입력과 일치하지 않습니다.')


def columns(result):
    fields = result['adapter_request']['fields']
    work = result['document']['work']
    rows = []

    def add(label,given,formula,result):
        rows.append((EquationValue(label,given),EquationValue(label,formula),EquationValue(label,result)))

    if fields['mode']=='measurement':
        for side in ('inlet','outlet'):
            if side in work:
                c,q = n(fields[side+'_conc']),n(fields[side+'_flow'])
                value = f'{n(work[side])} kg/h'
                add(MEASURED[side],f'{c} mg/Sm³ · {q} Sm³/h',f'{c} × {q} ÷ 1,000,000 = {value}',value)
        if 'efficiency' in work:
            value = f"{n(work['efficiency'])}%"
            add(MEASURED['efficiency'],'같은 입경·동시간·건조 표준 조건',
                f"[1 − ({n(work['outlet'])} ÷ {n(work['inlet'])})] × 100 = {value}",value)
    else:
        scenarios = work['scenarios']
        for key,side in scenarios.items():
            c_key = 'base_capture' if key=='baseline' else 'alt_capture'
            e_key = 'alt_filter' if key=='joint' else 'base_filter'
            c = f"{n(side['capture_pct'])}%"
            e = f"{n(side['filter_pct'])}%"
            g = n(side['generated'])
            value = f"{n(side['residual'])} kg/년"
            basis = ' · '+MASS_BASIS[fields['mass_basis']] if key!='baseline' and fields.get('mass_basis') else ''
            conditions = (f"포집 {c}" + (f" ({fields['basis_'+c_key]})" if 'basis_'+c_key in fields else '') +
                          f" · 제거 {e}" + (f" ({fields['basis_'+e_key]})" if 'basis_'+e_key in fields else ''))
            add(SCENARIOS[key]+' 미제거 먼지',f'발생 {g}kg/년 · {conditions}{basis}',
                f'{g} × (1 − {c}) + {g} × {c} × (1 − {e}) = {value}',value)
        if proof:=work.get('threshold'):
            m,c0,c1 = n(proof['multiplier']),n(fields['base_capture']),n(fields['alt_capture'])
            value = f"{n(proof['crossing'])}%" if 0<=proof.get('crossing',-1)<=100 else _direction(proof)
            formula = (f'100 × ({m} − 1) ÷ ({m} × {c1}% − {c0}%) = {value}' if value.endswith('%') else
                       f'변화/기준 발생량 = ({m} − 1) − ({m} × {c1}% − {c0}%) × 공통 제거율')
            add(THRESHOLD,f'발생량 {m}배 가정 · 후드 포집 {c0}% → {c1}% · 공통 집진기 제거율',formula,value)
        if fields.get('mass_basis')=='proportional' and 'base_g' in fields and 'growth' in fields:
            mass = fields['base_g']*(1+fields['growth']/100)
            value = f'{n(mass)} kg/년'
            add('대안 방지 전 먼지 발생량','사용자가 선택한 원료 톤당 발생량 동일 조건',
                f"{n(fields['base_g'])} × (1 + {n(fields['growth'])}%) = {value}",value)
        for key,side in scenarios.items():
            label = SCENARIOS[key]
            add(label+' 질량 경로',f"발생 {n(side['generated'])}kg/년",
                f"{n(side['uncaptured'])} + {n(side['collected'])} + {n(side['outlet'])} = {n(side['generated'])} kg/년",
                f"미포집 {n(side['uncaptured'])} · 제거 {n(side['collected'])} · 통과 {n(side['outlet'])} kg/년")
    if (prompt:=missing(fields)[1]) or not rows:
        add('추가 입력' if prompt else '공정 경계',
            ' · '.join(f"{x['label']} {x['value']}{x['unit']}" for x in result['inputs']) or '같은 공정과 같은 입경',
            '농도 × 유량 ÷ 1,000,000' if fields['mode']=='measurement' else '미포집 + 집진기 통과 = 방지 전 발생량 × (1 − 포집률 × 제거율)',
            prompt or result['summary'])
    return tuple(list(col) for col in zip(*rows))


def summary_columns(result,record):
    return tuple(column[:4] for column in record)
