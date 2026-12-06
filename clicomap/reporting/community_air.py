"""Show measured inputs, per-room calculations and separate historic filter prices."""

from clicomap.planning.community_air import FIELDS, KIND, assess
from clicomap.planning.documents import fingerprint
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KCA=dict(title='한국소비자원 2023년 공기청정기 시험평가 · 붙임 2',url='https://www.kca.go.kr/kca/sub.do?menukey=5293&mode=view&no=1003587016&page=42')
SIZE=dict(title='Eom 외 · 외기 유입과 실내 발생을 나눈 청정기 용량 연구',url='https://doi.org/10.1016/j.jobe.2025.113955')
AGE=dict(title='Pei 외 · 실험·현장의 필터 부하와 CADR 변화',url='https://www.sciencedirect.com/science/article/pii/S0360132320304753')
METHOD='같은 운전단의 유효 CADR과 소비전력을 대조합니다. 농도는 창호로 들어오는 입자, 실내 발생, 침착과 정화를 합쳐 계산합니다.'


def _row(label,value,unit,expr,basis):
    return dict(label=label,value=value,unit=unit,expression=f'{expr} = {n(value)} {unit}',basis=basis)


def _means(w,arm,label):
    a=w['arms'][arm]
    h=w['fields']['hours']
    return _row(label,a['mean'],'µg/m³',f"{n(a['integral'])} ÷ {n(h)}",'가동 조건을 적용한 이용시간의 평균')


def _threshold(w,arm,label):
    a=w['arms'][arm]
    if a['high'] is None:
        return None
    times=[f"{row['high']:.6f}".rstrip('0').rstrip('.') for row in a['rows']]
    return _row(label,a['high'],'시간/일',' + '.join(times),
                '단조 구간의 교차 시점을 풀어 더한 시간')


def _cost(w,reference):
    f=w['fields']
    total=w['filter_cost']
    if total is None:
        return None
    if {'filter_price','filter_count'}<=f.keys():
        return _row('입력 교체 횟수의 필터 비용',total,'원',f"{n(f['filter_price'])} × {n(f['filter_count'])}",
                    '입력한 평가 기간의 교체비')
    return _row('연간 필터 비용 · 2023년 참고',total,'원/년',f"공표 시험표 {reference['model']}의 연 교체비 {n(total)}",
                '한국소비자원 역사 참고 · 현재 계약비 별도')


def _energy(w):
    f=w['fields']
    energy=w['energy']
    rows=[]
    for key,x in energy.items():
        if x['efficiency'] is not None:
            rows.append(_row(key.upper()+'안 에너지당 청정공기',x['efficiency'],'m³/kWh',
                             f"1,000 × {n(f['cadr_'+key])} ÷ {n(f['watts_'+key])}",'같은 운전단의 유효 CADR과 소비전력'))
    if {'a','b'}<=energy.keys() and all(x['kwh'] is not None for x in energy.values()):
        a,b=(energy[key]['kwh'] for key in ('a','b'))
        h=f['hours']
        if 'tariff' in f:
            rows.append(_row('하루 전력량 요금 절감 · A−B',(a-b)*f['tariff'],'원/일',
                             f"(({n(f['watts_a'])} − {n(f['watts_b'])}) × {n(h)} ÷ 1,000) × {n(f['tariff'])}",
                             '양수이면 B안 전력량 요금이 낮음'))
        else:
            rows.append(_row('하루 전력 절감 · A−B',a-b,'kWh/일',
                             f"({n(f['watts_a'])} − {n(f['watts_b'])}) × {n(h)} ÷ 1,000",
                             '같은 이용시간 장치 가동, 양수이면 B안 절감'))
    return rows


def _delay(w):
    a,b=(w['arms'][key] for key in ('a','b'))
    f=w['fields']
    diff=b['mean']-a['mean']
    rows=[_row('평균 PM2.5 변화 · 지연−계획',diff,'µg/m³',f"{n(b['mean'])} − {n(a['mean'])}",
               '같은 창호와 이용시간, 신품 대비 입력 지연 필터 유효 CADR')]
    if 'days' in f:
        rows.append(_row('지연 기간 추가 농도×시간',(b['integral']-a['integral'])*f['days'],'µg·h/m³',
                         f"({n(b['integral'])} − {n(a['integral'])}) × {n(f['days'])}",
                         '같은 조건과 시작 농도를 갖는 이용일만 합산'))
    if b['high'] is not None:
        rows.append(_row('필터 지연의 추가 고농도 시간',b['high']-a['high'],'시간/일',
                         f"{n(b['high'])} − {n(a['high'])}",f"입력 기준 {n(f['threshold'])}µg/m³를 초과하는 시간 차이"))
    return rows+[_means(w,'a','계획 교체의 이용시간 평균'),_means(w,'b','지연 교체의 이용시간 평균')]


def _sources(w,key):
    c=w['arms'][key]['contribution']
    h=w['fields']['hours']
    room=('평소 실내 발생','청소','조리')
    return [
        _row('외기 유입의 평균 기여',c['외기 유입']/h,'µg/m³',f"{n(c['외기 유입'])} ÷ {n(h)}",'외기에서 유입된 입자'),
        _row('실내 발생의 평균 기여',sum(c[x] for x in room)/h,'µg/m³',
             f"({' + '.join(n(c[x]) for x in room)}) ÷ {n(h)}",'평소 실내 발생과 청소·조리 구간'),
        _row('시작 농도의 평균 잔류',c['시작 농도']/h,'µg/m³',f"{n(c['시작 농도'])} ÷ {n(h)}",'이용 시작 전의 출처 미귀속 농도'),
    ]


def build(fields,question,pending,reference):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    w=assess(fields,reference)
    f=w['fields']
    mode=fields.get('mode','compare')
    arms=w['arms']
    key='b' if 'b' in arms else 'a'
    names={'a':'계획 교체','b':'지연 교체'} if mode=='delay' else {'a':'A안','b':'B안'}
    sources=[SIZE]
    tables={}
    details=[]
    cost=_cost(w,reference)
    energy=_energy(w)
    selected=_means(w,key,names[key]+' 이용시간 평균 PM2.5') if arms else None
    limit=_threshold(w,key,names[key]+' 고농도 시간') if arms else None
    if mode=='delay':
        sources.append(AGE)
        details=_delay(w) if len(arms)==2 else []
    elif mode=='sources' and arms:
        details=_sources(w,key)
    elif mode=='joint':
        details=[r for r in (selected,limit,cost) if r]
    elif mode=='events' and arms:
        base=arms[key]
        h=f['hours']
        details=[_row(name+'의 재실 평균 기여',base['contribution'][name]/h,'µg/m³',
                      f"{n(base['contribution'][name])} ÷ {n(h)}",'입력한 발생 시작·지속·추가 배출률')
                 for name in ('청소','조리') if any(name in row['active'] for row in base['rows'])]
        details+=([selected] if selected else [])
    elif mode=='compare':
        details=energy
    if mode=='events':
        tables['청소·조리 관측 기록']=[
            {'기록':'시각과 지속시간','확인':'청소기·쓸기·조리 시작과 종료를 센서와 같은 시계로 기록'},
            {'기록':'외기와 출입','확인':'창문·문 열림과 실내외 PM2.5를 같이 기록해 외기 유입과 비교'},
            {'기록':'정화장치와 재실','확인':'운전 모드, 필터 사용 이력, 주로 머무른 위치를 기록'},
            {'기록':'발생과 잔류','확인':'행동 종료 직후에도 농도가 남으므로 회복 구간까지 기록'}]
    if arms:
        tables['운영안별 이용시간 지표']=[
            {'운전안':names[arm],'평균 PM2.5(µg/m³)':data['mean'],'기준초과 시간(h)':data['high'],
             '농도×시간(µg·h/m³)':data['integral'],'유효 CADR(m³/h)':data['cadr'],
             '외기교환(회/h)':data['air'],'입자 통과율(%)':100*data['penetration']} for arm,data in arms.items()]
        tables['구간별 외기 유입·실내 발생']=[
            {'운전안':names[arm],'시작(h)':row['start'],'길이(h)':row['hours'],
             '구간 활동':', '.join(row['active']),'외기 유입(µg/m³/h)':row['outside_force'],
             '실내 발생(µg/m³/h)':row['source_force'],'제거율(1/h)':row['loss'],
             '시작 농도(µg/m³)':row['initial'],'종료 농도(µg/m³)':row['end'],'기준초과 시간(h)':row['high']}
            for arm,data in arms.items() for row in data['rows']]
        tables['출처별 농도×시간']=[
            {'운전안':names[arm],'원인':name,'농도×시간(µg·h/m³)':value}
            for arm,data in arms.items() for name,value in data['contribution'].items()]
    if reference:
        sources.append(KCA)
        tables['공표 장비·필터 비용']=[{'장비':reference['model'],'연 필터 비용(원)':reference['annual'],
                                    '권장 교체주기(개월)':reference['months'],'원문 위치':reference['locator'],
                                    '당시 확인 사항':', '.join(reference['flags']) or '별도 표시 없음',
                                    '2023년 단종 표기':reference['discontinued']}]
    fields_inputs=[]
    for name,(label,unit) in FIELDS.items():
        if name not in f or mode=='delay' and name in {'watts_b','cadr_b'}:
            continue
        source='질문·후속 응답' if name in fields else '사용자가 명시한 동일 조건'
        fields_inputs.append(_input(label,f[name],unit,'사용자 입력 또는 선언한 조건',source))
    if arms and mode=='delay':
        a=arms['a']
        fields_inputs.append(_input('계획·지연 창호 공통',f"{n(a['air'])}회/h · {n(100*a['penetration'])}%",'','같은 창호에서 지연 효과 분리'))
    if cost and reference and 'filter_price' not in f:
        fields_inputs.append(_input(reference['model']+' 공표 연 필터비',reference['annual'],'원/년','2023년 제품 시험 참고',KCA['url']))
    preferred=details
    if not preferred and selected and mode in ('compare','delay'):
        preferred=[selected]
    extra=[r for r in [*energy,selected,limit,cost] if r and r not in preferred]
    rows=preferred+extra
    if rows:
        tables['숫자를 대입한 식']=[{'항목':r['label'],'대입식':r['expression'],'범위':r['basis']} for r in rows]
    metrics=[_metric(r['label'],r['value'],r['unit'],r['basis']) for r in preferred[:3]]
    summaries={'events':'청소·조리 시간은 외기 변화·환기와 따로 기록합니다.',
               'sources':'외기 유입, 실내 발생과 이용 시작 농도의 잔류를 구분합니다.',
               'delay':'필터 교체 지연은 동일 창호에서 새 필터와 지연 필터의 유효 CADR 차이로 계산합니다.'}
    summary=' · '.join(f"{r['label']} {n(r['value'])}{r['unit']}" for r in metrics) or summaries.get(mode,METHOD)
    if mode=='events' and metrics:
        summary=summaries[mode]+' '+summary
    notes=[
        '표준 사용면적·시험 CADR과 실제 운전단의 유효 CADR을 구분합니다. 두 장치의 CADR과 창호 조건이 같으면 농도 경로가 같고, 전력량은 소비전력에 따라 달라집니다.',
        '창호 개선은 들어오는 입자와 밖으로 나가는 입자에 함께 영향을 줍니다. 외기와 실내 발생은 같은 실내 농도 단위로 나눠 계산합니다.',
        '교체를 늦춘 개월수에 고정 감쇠율을 적용하지 않습니다. 입력한 유효 CADR과 시작 농도가 반복되는 이용일에 한해서 농도×시간을 합합니다.',
        '실내 고농도 판정은 사용자가 지정한 비교 기준입니다. 시설 실적, 실제 계약비, 질병 수치와 도시 배출량은 별도입니다.']
    document=dict(work=w,names=names,pending=pending,method=summaries.get(mode,METHOD),scope_pending=not metrics,
                  source_snapshot=dict(sources=sources))
    return _envelope(KIND,'경로당 정화장치·창호와 실내 PM2.5',summary,metrics,rows,fields_inputs,document,notes,
                     adapter_request=dict(fields=fields,question=question,pending=pending,reference=reference),tables=tables)


def validate_result(result):
    seal=fingerprint({key:value for key,value in result.items() if key!='seal'})
    if seal!=result['seal'] or seal!=build(**result['adapter_request'])['seal']:
        raise ValueError('정화·창호 계산의 조건과 결과가 일치하지 않습니다.')
    return result


def columns(result):
    groups={}
    mode=result['adapter_request']['fields'].get('mode','compare')
    for item in result['inputs']:
        label,value,unit=(item[k] for k in ('label','value','unit'))
        if mode=='sources' and any(k in label for k in ('전력','비용','횟수','필터비')):
            continue
        group=('장치·비용' if any(k in label for k in ('CADR','전력','비용','필터비','교체')) else
               '시간·입자 발생' if any(k in label for k in ('시간','발생','청소','조리','판정','이용일')) else '공간·외기')
        marker=' (공개)' if item['source'].startswith('https://') else ''
        groups.setdefault(group,[]).append(f'{label} {n(value) if type(value) in (int,float) else value}{unit}{marker}')
    applied=[EquationValue(k,' · '.join(v)) for k,v in groups.items()] or [EquationValue('검토 범위',result['title'])]
    if not result['metrics']:
        return applied,[EquationValue('입력 확인 중',result['document']['method'])],[
            EquationValue('다음 확인',result['document']['pending'] or '이용시간·실내외 관측 및 비용 자료')]
    return applied,[EquationValue(r['label'],r['expression']) for r in result['rows'][:len(result['metrics'])]], [
        EquationValue(r['label'],f"{n(r['value'])} {r['unit']}") for r in result['metrics']]
