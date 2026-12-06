"""Expose the same mass-balance results in the conversation, trace and report."""

from clicomap.planning.classroom_ventilation import ARMS,FIELDS,KIND,REF_CHILD,REF_ADULT,compare
from clicomap.planning.documents import fingerprint
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


CO_SOURCE = dict(title='Persily & de Jonge · 연령·활동별 CO₂ 발생량, 표 4',url='https://doi.org/10.1111/ina.12383')
AIRKOREA = dict(title='에어코리아 최종확정 측정자료 · 시간별',url='https://www.airkorea.or.kr/web/last_amb_hour_data?pMENU_NO=123')
LIMIT_SOURCE = dict(title='실내공기질 관리법 시행규칙 별표 2 · 어린이집',url='https://www.law.go.kr/LSW/flDownload.do?flSeq=157776827')
SCOPE_SOURCE = dict(title='실내공기질 관리법 시행령 제2조 · 시설 적용 범위',url='https://www.law.go.kr/LSW/lsInfoP.do?lsiSeq=285467')
METHOD = '같은 재실 시간에서 급기 필터는 PM2.5 유입만 바꾸고, 외기량은 PM2.5 유입·배출과 CO₂ 희석에 함께 작용합니다.'
LIMITS = ['입력한 교실의 완전혼합·구간 평균 가정입니다. 다른 교실과 시설의 결과는 개별 입력이 필요합니다.',
          '실내 농도×체류시간은 노출 지표입니다. 시설 전체 질병 건수나 연간 건강편익은 산출하지 않습니다.',
          '팬 전력에 따른 전력 공급 배출량은 실내 노출과 다른 단위입니다. 냉난방 부하·필터 제작·시공비까지 포함한 전 과정 비교에는 추가 자료가 필요합니다.',
          '공표 유지기준은 해석 참고용입니다. 시설 연면적·측정방법·적용 조건에 따른 법정 판정은 별도입니다.']


def _row(label,value,unit,term,basis):
    return dict(label=label,value=value,unit=unit,expression=f'{term} = {n(value)} {unit}',basis=basis)


def _integral(path):
    return ' + '.join(f"{n(s['mean'])} × {n(s['hours'])}" for s in path['rows'])


def _endpoints(f,w):
    pm, co, exposure, upstream = [], [], [], []
    for arm, path in w['pm'].items():
        pm.append(_row(f'{ARMS[arm]} 재실 평균 PM2.5',path['mean'],'µg/m³',
                       f"({_integral(path)}) ÷ {n(f['hours'])}",'시간별 지수해의 해석적 적분'))
        if arm!='base':
            base=w['pm']['base']
            exposure.append(_row(f'{ARMS[arm]} 재실 노출 감소',base['integral']-path['integral'],
                                 'µg·h/m³',f"({_integral(base)}) − ({_integral(path)})",'같은 교실 재실 구간의 농도×시간 차이'))
    for arm,path in w['co'].items():
        if arm=='filter':
            continue
        endpoints=[path['rows'][0]['start'],*(s['end'] for s in path['rows'])]
        co.append(_row(f'{ARMS[arm]} 재실 CO₂ 최고',path['peak'],'ppm',
                       'max('+', '.join(n(v) for v in endpoints)+')','외기 희석과 재실 발생에 따른 구간 경계 최댓값'))
    if 'high' in w['co']:
        base,policy=(w['co'][key]['peak'] for key in ('base','high'))
        co.append(_row('감축 운전의 CO₂ 최고 증감 · 대안−기준',policy-base,'ppm',f'{n(policy)} − {n(base)}','양수는 CO₂ 증가'))
    if 'base' in w['energy']:
        for arm,energy in w['energy'].items():
            if arm=='base':
                continue
            base=w['energy']['base']
            increase=energy>base
            direction='증가' if increase else '감소'
            a,b=(energy,base) if increase else (base,energy)
            upstream.append(_row(f'{ARMS[arm]} 팬 전력 {direction}',a-b,'kWh',f'{n(a)} − {n(b)}','같은 운전시간의 입력 팬 소비전력'))
            if 'grid' in f:
                upstream.append(_row(f'{ARMS[arm]} 전력공급 PM2.5 {direction}',(a-b)*f['grid'],'g',
                                     f"({n(a)} − {n(b)}) × {n(f['grid'])}",'소비단 전력계수를 적용한 상류 질량'))
    return pm,co,exposure,upstream


def _sampling(f,w):
    if not w['sampled']:
        return []
    tau=w['sampled']['tau']
    flow=max(f[key] for key in ('base_flow','vent_flow','high_flow') if key in f)+f['leak']
    rows=[]
    if tau is not None:
        rows.append(_row('가장 빠른 환기 시간상수',tau,'분',f"60 × {n(f['volume'])} ÷ {n(flow)}",'외기·침기에 의한 희석의 시간상수'))
    candidates=['15',f"{n(f['short_minutes'])} ÷ 4"]
    if tau is not None:
        candidates.append(f'{n(tau)} ÷ 4')
    rows.append(_row('재실·실내 센서의 검토 간격 상한',w['sampled']['interval'],'분',
                     'min('+', '.join(candidates)+')','시간상수와 짧은 제어·재실 변화를 볼 수 있게 잡은 조사 설계 가정'))
    if 'outside_minutes' in f:
        label='외기 원자료 시간 간격'
        rows.append(_row(label,f['outside_minutes'],'분',n(f['outside_minutes']),
                         '입력한 외기 자료 해상도 · 더 촘촘한 외기 실측 없이 보간값을 관측으로 사용하지 않음'))
    return rows


def build(fields,question,pending=None):
    from clicomap.assistant.conversation_models import _envelope,_input,_metric

    w=compare(fields)
    pm,co,exposure,upstream=_endpoints(fields,w)
    sample=_sampling(fields,w)
    mode=fields.get('mode','compare')
    if mode=='high':
        groups=(co,pm,exposure,upstream,sample)
    elif mode=='sampling':
        groups=(sample,pm,co,exposure,upstream)
    elif mode=='boundary':
        groups=(exposure[:1],upstream,exposure[1:],pm,co,sample)
    else:
        groups=(pm[1:],co[1:],pm[:1],co[:1],exposure,upstream,sample)
    rows=[row for group in groups for row in group]
    metrics=[_metric(row['label'],row['value'],row['unit'],row['basis']) for row in rows[:3]]
    sources=[]
    inputs=[_input(label,fields[key],unit) for key,(label,unit) in FIELDS.items() if key in fields]
    if fields.get('occupied_window'):
        inputs.append(_input('재실 시각',fields['occupied_window']))
    if fields.get('high_full') and mode=='high':
        inputs.append(_input('고농도 감축 시간','고농도일 재실 전체'))
    if fields.get('outside_hourly'):
        sources.append(AIRKOREA)
        inputs=[x for x in inputs if x['label']!=FIELDS['outside_minutes'][0]]
        inputs.append(_input(FIELDS['outside_minutes'][0],60,'분','공표 자료의 해상도 · 외기 농도 값은 별도',AIRKOREA['url']))
    if w['reference']:
        sources.append(CO_SOURCE)
        inputs.extend((_input('표 4 아동 3–5세 발생률',REF_CHILD,'L/s·명','1.4met 남녀 시험 모델 평균 · 273K',CO_SOURCE['url']),
                       _input('표 4 성인 30–39세 발생률',REF_ADULT,'L/s·명','1.4met 남녀 시험 모델 평균 · 273K',CO_SOURCE['url']),
                       _input('교실 조건 환산 후 총 CO₂ 발생량',w['emission'],'L/h','20℃·동압력 시나리오',CO_SOURCE['url'])))
    tables={}
    if rows:
        tables['숫자를 대입한 식']=[{'항목':r['label'],'대입식':r['expression'],'범위':r['basis']} for r in rows]
    for key,title,unit in (('pm','재실 PM2.5 구간 물질수지','µg/m³'),('co','재실 CO₂ 구간 물질수지','ppm')):
        if not w[key]:
            continue
        tables[title]=[{'운전안':ARMS[arm],'구간':i,'고농도':s['high'],'시간(h)':s['hours'],'기계 외기량(m³/h)':s['flow'],
                        '유입·발생항':s['forcing'],'제거율(1/h)':s['loss'],'시작 '+unit:s['start'],'평균 '+unit:s['mean'],'종료 '+unit:s['end']}
                       for arm,path in w[key].items() for i,s in enumerate(path['rows'],1)]
    notes=list(LIMITS)
    if fields.get('show_limits'):
        sources.extend((LIMIT_SOURCE,SCOPE_SOURCE))
        tables['어린이집 국가 유지기준 · 적용 범위 확인']=[{'항목':'PM2.5','유지기준':'35 µg/m³ 이하'},
                                                          {'항목':'CO₂','유지기준':'1,000 ppm 이하'}]
        notes.append('일반 국가 기준의 적용 대상은 연면적 430m² 이상 어린이집입니다. 자연환기 불가능 시설의 CO₂ 예외는 별표가 지정한 시설 구분에 한정됩니다.')
    if mode=='sampling':
        notes.append('외기·재실·운전 로그의 시간대와 시작/종료시각을 맞춥니다. 외기 원자료가 시간 단위면 그 구간으로 집계하거나 현장 외기 센서를 설치합니다.')
    if mode=='boundary':
        notes.append('팬에 따른 대기 배출은 전력 사용량과 같은 물질의 소비단 계수로 추정합니다. 건물 밖 실측 변화와 구분합니다.')
    summary=' · '.join(f"{r['label']} {n(r['value'])}{r['unit']}" for r in metrics) or METHOD
    document=dict(work=w,pending=pending,scope_pending=not rows,method=METHOD,source_snapshot=dict(sources=sources))
    return _envelope(KIND,'어린이집 급기 필터와 환기량',summary,metrics,rows,inputs,document,notes,
                     adapter_request=dict(fields=fields,question=question,pending=pending),tables=tables)


def validate_result(result):
    seal=fingerprint({key:value for key,value in result.items() if key!='seal'})
    if seal!=result['seal'] or seal!=build(**result['adapter_request'])['seal']:
        raise ValueError('어린이집 환기 계산의 적용 조건과 결과가 일치하지 않습니다.')
    return result


def columns(result):
    mode=result['adapter_request']['fields'].get('mode','compare')
    groups={}
    for item in result['inputs']:
        label,value,unit=(item[k] for k in ('label','value','unit'))
        if mode=='sampling' and not any(k in label for k in ('교실 체적','외기량','침기량','구간','간격','지역')):
            continue
        if 'CO₂' in label or '발생률' in label and 'PM2.5' not in label:
            group='CO₂ 입력'
        elif 'PM2.5' in label or '입자' in label or 'CADR' in label:
            group='PM2.5 입력'
        else:
            group='대상·운전'
        marker=' (공개)' if item['source'].startswith('https://') else ''
        groups.setdefault(group,[]).append(f'{label} {n(value) if type(value) in (int,float) else value}{unit}{marker}')
    applied=[EquationValue(k,' · '.join(v)) for k,v in groups.items()] or [EquationValue('검토 범위',result['title'])]
    if not result['metrics']:
        return applied,[EquationValue('입력 확인 중',METHOD)],[EquationValue('다음 확인',result['document']['pending'] or '재실·환기·오염원')]
    return applied,[EquationValue(r['label'],r['expression']) for r in result['rows'][:3]], [
        EquationValue(r['label'],f"{n(r['value'])} {r['unit']}") for r in result['metrics']]
