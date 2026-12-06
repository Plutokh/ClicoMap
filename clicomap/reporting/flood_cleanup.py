"""Keep cleanup costs, collected mass and valid observations auditable."""

from datetime import date, timedelta

from clicomap.planning.flood_cleanup import CLOCKS, MATCHED, MODE_KEYS, OBSERVATION, SPECS, assess, missing
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'flood_cleanup'
TITLES = dict(cost='침수 뒤 긴급청소 비용 비교',collection='침수 뒤 일별 수거량과 추가 작업',weekly='침수 뒤 PM10 주간 관측',adjustment='침수 뒤 청소 전후 PM10 대조')
METHODS = {
    'cost':'단기안과 연장안에 공통 하루 작업비를 곱합니다. 양쪽에 같은 1회 출동비가 들어가면 각 안의 총액에 한 번씩 더합니다.',
    'collection':'일별 수거 질량을 합해 첫날 비중과 추가 기간의 수거량을 확인합니다. 빠진 날은 0kg으로 보지 않습니다.',
    'weekly':'유효시간 조건을 충족한 일평균만 같은 가중치로 평균하고 사용한 날 수를 표시합니다. 유효하지 않은 날은 별도로 표시합니다.',
    'adjustment':'같은 시간대 대조구간의 전후 변화량을 청소구간의 변화량에서 뺍니다. 강수량과 교통량 변화가 지정 범위 안일 때만 대조 결과를 표시합니다.',
}
SOURCES = {
    'work':dict(title='부산환경공단 · 미세먼지 작업량 공개 표본',url='https://www.data.go.kr/data/15154400/fileData.do'),
    'flood':dict(title='부산광역시 · 도시침수 재해정보지도',url='https://www.busan.go.kr/depart/disastermap'),
    'air':dict(title='에어코리아 · 대기 관측 자료 품질 선별',url='https://www.airkorea.or.kr/web/contents/contentView/?cntnts_no=15&pMENU_NO=159'),
    'station':dict(title='부산 보건환경연구원 · 학장동·덕포동 도시대기 측정소',url='https://heis.busan.go.kr/environmental/air005.aspx'),
    'rain':dict(title='기상청 · 방재기상관측 시간·분 강수와 품질 정보',url='https://data.kma.go.kr/data/grnd/selectAwsRltmList.do'),
}


def clock(minute):
    hour,minutes = divmod(int(minute),60)
    return f'{hour:02d}:{minutes:02d}'


def _metrics(fields,work):
    rows=[]

    def add(label,value,unit,expression,basis='사용자 제시 조건',sign='='):
        rows.append(dict(label=label,value=value,unit=unit,equation=f'{expression} {sign} {n(value)} {unit}',basis=basis))

    mode = fields['mode']
    if mode=='cost':
        if 'extra_cost' in work:
            add('연장 추가 작업비',work['extra_cost'],'원',f"({n(fields['long'])} − {n(fields['short'])}) × {n(fields['day_cost'])}")
            for plan,label in (('short','단기안'),('long','연장안')):
                equation = f"{n(fields[plan])} × {n(fields['day_cost'])}"
                if 'totals' in work:
                    add(label+' 총비용',work['totals'][plan],'원',equation+f" + {n(fields['fixed'])}")
                else:
                    add(label+' 작업비',work['variable'][plan],'원',equation,'공통 1회 출동비 확인 전')
        elif 'extra_days' in work:
            add('연장 추가 작업일',work['extra_days'],'일',f"{n(fields['long'])} − {n(fields['short'])}")
        if 'time_difference' in work:
            basis = '측정이 청소 시작 뒤' if work['time_difference']>0 else '측정이 청소 시작 전' if work['time_difference']<0 else '기록 시각이 같음 · 전후 미분류'
            add('첫날 측정 − 청소 시작',work['time_difference'],'분',f"{clock(fields['reading_min'])} − {clock(fields['work_min'])}",basis)
    elif mode=='collection':
        observed = fields.get('collected',{})
        if 'first_share' in work:
            add('첫날 수거량 비중',work['first_share'],'%',f"{n(work['first'])} ÷ {n(work['total'])} × 100",sign='≈')
        if 'additional' in work:
            add('연장 구간 추가 수거량',work['additional'],'kg',f"{n(work['long_sum'])} − {n(work['short_sum'])}",'같은 순차 작업 기록')
            for key,label,field in (('short_sum','단기 범위 수거량','short'),('long_sum','연장 범위 수거량','long')):
                add(label,work[key],'kg',f"1~{n(fields[field])}일차 수거량 합계")
        if work['known'] is not None:
            terms = ' + '.join(n(observed[k]) for k in sorted(observed,key=int)) if len(observed)<=7 else '확인한 일차의 수거량 합계'
            add('관측기간 수거량' if 'total' in work else '확인한 날의 수거량 합',work['known'],'kg',terms)
            add('수거 기록 유효일',work['count'],'일','수거량 입력이 확인된 일수')
    elif mode=='weekly' and fields.get('daily'):
        days = work['days']
        if days:
            terms = ' + '.join(n(value) for value in work['used'].values())
            add('유효일 기준 주평균 PM10',work['mean'],'µg/m³',f'({terms}) ÷ {days}','일평균의 같은 날짜 가중치',sign='≈')
        add('주간 유효 관측일',days,'일',f"농도와 1일 유효시간 {work['limit']}시간 이상을 충족한 날 수")
        add('주간 제외일',len(work['dropped']),'일',f'7 − {days}','기록 없음·유효시간 부족 포함')
    elif mode=='adjustment':
        if 'adjusted' in work:
            add('대조 변화 차감 후 PM10 감소',work['adjusted'],'µg/m³',f"{n(work['treated'])} − ({n(work['control'])})",'환경 조건 선별 후 관측 차이')
        for site,label in (('treated','청소구간'),('control','대조구간')):
            if site in work:
                add(label+' 전후 PM10 감소',work[site],'µg/m³',f"{n(fields[site+'_pre_pm'])} − {n(fields[site+'_post_pm'])}",'사용자 제시 관측값의 차이')
    return rows


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    mode,work = fields['mode'],assess(fields)
    rows = _metrics(fields,work)
    inputs = [_input('대상 지역',fields['place']['name'])] if 'place' in fields else []
    tables={}
    notes=[]
    sources=[]
    for key in MODE_KEYS[mode]:
        if key in fields and key!='min_hours':
            label,unit=SPECS[key]
            inputs.append(_input(label,fields[key],unit))
    if mode=='cost':
        for key,label in CLOCKS.items():
            if key in fields:
                inputs.append(_input(label,clock(fields[key]),basis='사용자 제시 첫날 시각'))
        notes.append('측정기 시각과 실제 작업 시작을 각각 기록합니다. 시간 평균의 시작·종료와 측정 위치를 확인해야 전후 농도를 비교할 수 있습니다.')
        sources.extend(('work','flood'))
    if mode=='collection':
        for key,label in (('short','단기안'),('long','연장안')):
            if key in fields:
                inputs.append(_input(label+' 작업일수',fields[key],'일'))
        observed=fields.get('collected',{})
        for day,value in sorted(observed.items(),key=lambda p:int(p[0])):
            inputs.append(_input(day+'일차 수거량',value,'kg','사용자 제시 수거 기록'))
        if fields.get('collection_days') or observed:
            expected=range(1,int(fields.get('collection_days',max(map(int,observed),default=0)))+1)
            tables['일별 수거 기록']=[{'일차':index,'수거량 (kg)':observed.get(str(index)),
                                    '자료 상태':'입력 확인' if str(index) in observed else '미입력'} for index in expected]
        notes.append('수거량은 토사와 수분을 포함할 수 있습니다. 수거량의 증가분과 대기 중 재비산 PM10 변화는 별도로 평가합니다.')
        sources.extend(('work','flood'))
    if mode=='weekly':
        rows_daily=fields.get('daily',{})
        inputs.append(_input('주간 집계 창',7,'일','1~7일차 · 같은 지점·같은 주'))
        start=date.fromisoformat(fields['week_start']) if 'week_start' in fields else None
        if start:
            inputs.append(_input('주간 집계 기간',f'{start}–{start+timedelta(days=6)}',basis='사용자 제시 시작일'))
        inputs.append(_input('일평균 최소 유효시간',work['limit'],'시간','사용자 선택' if 'min_hours' in fields else 'ClicoMap 집계 기본값 · 24시간의 75%',SOURCES['air']['url']))
        if rows_daily:
            tables['주간 유효일과 제외일'] = [{
                '일차':index,'날짜':(start+timedelta(days=index-1)).isoformat() if start else '',
                '일평균 PM10 (µg/m³)':rows_daily.get(str(index),{}).get('pm'),
                '유효시간':rows_daily.get(str(index),{}).get('hours'),'집계 판정':work['dropped'].get(str(index),'포함'),
            } for index in range(1,8)]
        for index in sorted(rows_daily,key=int):
            for key,value in rows_daily[index].items():
                label,unit=OBSERVATION[key]
                inputs.append(_input(f'{index}일차 {label}',value,unit,'사용자 제시 일평균 관측'))
        notes.append('에어코리아는 자료 취득률 등을 이용해 이상 자료를 선별합니다. 이 계산의 일평균 유효시간은 분석 기준이며, 해당 지역의 공식 통계 산출 기준은 별도 확인합니다.')
        sources.extend(('air','station'))
    if mode=='adjustment':
        if fields.get('matched'):
            inputs.append(_input('비교 조건',MATCHED,basis='사용자 확인'))
        if 'rain_ok' in work:
            tables['강수와 교통량 선별']=[
                {'항목':'전후 중 최대 강수량 (mm)','적용값':max(fields['rain_pre'],fields['rain_post']),
                 '상한':fields['rain_max'],'판정':'범위 내' if work['rain_ok'] else '초과'},
                *({'항목':label+' 교통량 변화 (%)','적용값':work['traffic_changes'][key],
                   '상한':fields['traffic_max'],'판정':'범위 내' if x is not None and abs(x)<=fields['traffic_max'] else '범위 밖 또는 산정 불가'}
                  for key,label in (('treated','청소구간'),('control','대조구간')) for x in (work['traffic_changes'][key],))]
        notes.append('강수·교통 조건 선별과 대조 차감은 관측 비교입니다. 풍향·풍속, 배경 배출원 및 청소 전의 추세가 다르면 청소의 인과 효과를 판단하려면 추가 자료가 필요합니다.')
        sources.extend(('rain','air','station'))
    refs=[SOURCES[key] for key in sources]
    tables['공개 근거']=[{'자료':ref['title'],'주소':ref['url']} for ref in refs]
    if rows:
        tables['계산 과정']=[{'결과':r['label'],'숫자 대입':r['equation'],'근거':r['basis']} for r in rows]
    note=METHODS[mode]
    lead=' · '.join(f"{r['label']} {n(r['value'])} {r['unit']}" for r in rows[:3])
    summary=f'{lead}. {note}' if lead else note
    if mode=='cost' and 'reading_min' in fields:
        summary+=f" 첫날 측정기 시각은 {clock(fields['reading_min'])}입니다."
        if 'time_difference' in work:
            delta=work['time_difference']
            summary+=(f" 실제 청소 시작 {n(abs(delta))}분 {'뒤' if delta>0 else '전'}입니다." if delta
                      else ' 실제 청소 시작과 같은 시각이라 전후 분류를 보류합니다.')
    if mode=='adjustment' and 'rain_ok' in work and 'adjusted' not in work:
        summary+=' 강수 또는 교통량 기준을 벗어나 대조 차감 결과를 보류했습니다.'
    if mode=='weekly' and fields.get('daily'):
        summary+=f" 주간 유효일은 {work['days']}/7일입니다."
    return _envelope(KIND,TITLES[mode],summary,[_metric(r['label'],r['value'],r['unit'],r['basis']) for r in rows],[],inputs,
                     dict(work=work,steps=rows,method=note,scope_pending=not rows,source_snapshot={'sources':refs}),
                     [note,*notes,'공개 작업 표본과 질문에서 말한 침수 사건의 날짜·도로·작업일지는 대조가 필요합니다.'],
                     adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if result!=build(**result['adapter_request']):
        raise ValueError('침수 뒤 청소의 적용 자료와 계산 기록이 일치하지 않습니다.')
    return result


def columns(result):
    fields=result['adapter_request']['fields']
    doc=result['document']
    row=EquationValue
    inputs=[row(i['label'],f"{n(i['value']) if type(i['value']) in (int,float) else i['value']} {i['unit']}".strip()) for i in result['inputs']]
    steps=[row(item['label'],item['equation']) for item in doc['steps']]
    outputs=[row(item['label'],f"{n(item['value'])} {item['unit']}") for item in result['metrics']]
    return (inputs or [row('검토 대상',result['title'])],steps or [row('검토 기준',doc['method'])],
            outputs or [row('다음 확인',missing(fields,doc['work'])[1] or doc['method'])])


def summary_columns(result,record):
    inputs,steps,outputs=record
    fields=result['adapter_request']['fields']
    mode=fields['mode']
    row=EquationValue
    if mode=='cost':
        values={i.label:i.expression for i in inputs}
        slots=[('두 대안 작업일수',('단기안 작업일수','연장안 작업일수')),
               ('첫날 시각',tuple(CLOCKS.values()))]
        skip={key for _,keys in slots for key in keys}
        inputs=[i for i in inputs if i.label not in skip]
        for key,keys in slots:
            items=[f'{label} {values[label]}' for label in keys if label in values]
            if items:
                inputs.append(row(key,' · '.join(items)))
    if mode=='collection' and fields.get('collected'):
        observed=sorted(fields['collected'].items(),key=lambda kv:int(kv[0]))
        inputs=[i for i in inputs if not i.label.endswith('일차 수거량')]
        inputs.append(row('일별 수거 질량',' · '.join(f'{key}일차 {n(value)}kg' for key,value in observed[:7])+(' 외' if len(observed)>7 else '')))
        steps=[s for s in steps if s.label not in ('단기 범위 수거량','연장 범위 수거량')] or steps
        outputs=[s for s in outputs if s.label not in ('단기 범위 수거량','연장 범위 수거량')] or outputs
    if mode=='weekly' and fields.get('daily'):
        work=result['document']['work']
        inputs=[i for i in inputs if '일차' not in i.label or i.label=='주간 집계 창']
        ready=[f"{day}일차 {n(value)}µg/m³ · {n(fields['daily'][day]['hours'])}시간" for day,value in work['used'].items()]
        if ready:
            inputs.append(row('사용한 일평균·유효시간',' / '.join(ready)))
    if mode=='adjustment' and 'treated' in result['document']['work']:
        work=result['document']['work']
        values={i.label:i.expression for i in inputs}
        compact=[i for i in inputs if i.label in ('대상 지역','비교 조건')]
        for prefix in ('청소구간','대조구간'):
            present=[f'{phase} {values[key]}' for what in ('PM10','교통량') for phase in ('전','후') if (key:=f'{prefix} {phase} {what}') in values]
            if present:
                compact.append(row(prefix,' · '.join(present)))
        limits=[f'{key} {values[key]}' for key in ('청소 전 강수량','청소 후 강수량','강수 허용 상한','교통량 변화 허용률') if key in values]
        if limits:
            compact.append(row('비교 선별',' · '.join(limits)))
        inputs=compact
        if 'rain_ok' in work:
            rain=f"max({n(fields['rain_pre'])}, {n(fields['rain_post'])}) {'≤' if work['rain_ok'] else '>'} {n(fields['rain_max'])} mm"
            traffic=' · '.join(f"{label} {n(work['traffic_changes'][key])}%" if work['traffic_changes'][key] is not None else f'{label} 기준 교통량 0대'
              for key,label in (('treated','청소'),('control','대조')))
            steps=[*steps,row('강수 조건',rain),row('교통량 변화 조건',traffic+f" · 절댓값 상한 {n(fields['traffic_max'])}%")]
    return inputs,steps,outputs
