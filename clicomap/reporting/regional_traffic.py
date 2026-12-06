"""Same-calendar, two-district accounting of directly emitted traffic pollutants."""

from calendar import isleap
from collections import Counter
from math import fsum, isfinite

from clicomap.assistant.traffic_intake import active_schedule
from clicomap.data_access.capss_reference import select_group_reference
from clicomap.scenarios.emission_inventory import SPECIES

from .worked_model import EquationValue, _n


KIND = 'regional_traffic'
SECTOR = '도로이동오염원'
CAPSS_URL = 'https://capss.air.go.kr/capss/emission/search.do?menuId=33'
ROAD_GUIDANCE = 'https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=P1013C6A.TXT'
METHOD = '두 지역의 도로이동오염원 CAPSS 소계를 같은 기간으로 배분한 뒤 각 시행안의 활동 감소율을 곱합니다.'
WEEKS = {'all':'매일 시행','weekdays':'평일만 시행'}


def inventory(resources, fields):
    areas = fields.get('areas',[])
    codes = [area['code'] for area in areas] if len(areas)==2 else []
    start = fields.get('start')
    return select_group_reference(resources,codes,[SECTOR],fields.get('year'),as_of_year=int(start[:4]) if start else None)


def _stock(reference, areas):
    totals = []
    year = reference['year']
    sources = reference['source']
    if sources and (len(areas)!=2 or len(sources)!=2 or year not in reference['years']):
        raise ValueError('두 지역에 공통으로 쓰는 배출 기준연도를 확인해 주세요.')
    if sources and sources[0]['version']!=sources[1]['version']:
        raise ValueError('두 지역의 공표 배출자료 출처와 판본이 달라 비교를 보류했습니다.')
    for area,source in zip(areas,sources):
        rows = source['baseline']
        if len(rows)!=1 or rows[0]['sector']!=SECTOR or str(rows[0]['sgg_code'])!=area['code'] or rows[0]['year']!=year:
            raise ValueError('시군구·연도·도로이동오염원이 맞는 단일 소계가 필요합니다.')
        totals.append(rows[0])
    return totals


def _fraction(fields, year):
    days,start,week = (fields.get(key) for key in ('days','start','week'))
    if days is None or fields.get('schedule_issue') or (week=='weekdays' and not start):
        return None,None
    if type(days) is not int or not 1<=days<=366:
        raise ValueError('공동 정책의 공통 시행기간은 1~366일로 알려주세요.')
    if start:
        scope = active_schedule(start,days,None,week or 'all')
        by_year_length = Counter('366' if isleap(int(day[:4])) else '365' for day in scope['active_dates'])
    elif year is not None:
        by_year_length = {str(366 if isleap(year) else 365):days}
        scope = dict(days=days)
    else:
        return None,None
    return dict(scope,denominators=dict(sorted(by_year_length.items()))),fsum(n/int(length) for length,n in by_year_length.items())


def assess(fields,reference):
    areas = fields.get('areas',[])
    codes = [row['code'] for row in areas]
    if len(set(codes))!=len(codes) or len(codes)>2:
        raise ValueError('비교할 서로 다른 두 시군구를 알려주세요.')
    if 'days' in fields and (type(fields['days']) is not int or not 1<=fields['days']<=366):
        raise ValueError('공통 시행기간은 1~366일 정수로 알려주세요.')
    for key in ('solo_pct','joint_pct'):
        rates = fields.get(key,{})
        if set(rates)-{'all',*codes} or any(type(value) not in (int,float) or not isfinite(value) or not 0<=value<=100 for value in rates.values()):
            raise ValueError('지역별 도로 활동 감소율은 0~100%로 알려주세요.')
    matrices = _stock(reference,areas)
    calendar, fraction = _fraction(fields,reference['year'])
    solo = [fields.get('solo_pct',{}).get(code,fields.get('solo_pct',{}).get('all')) for code in codes]
    joint_rates = fields.get('joint_pct',{})
    joint = [joint_rates.get(code,joint_rates.get('all',solo[i])) for i,code in enumerate(codes)]
    data = {}
    for pollutant,key in SPECIES.items():
        annual = [row.get(key) for row in matrices]
        published = [row.get(key+'_blank_cells') for row in matrices]
        if len(annual)!=2:
            continue
        if any(value is not None and (type(value) not in (int,float) or not isfinite(value) or value<0) for value in annual):
            raise ValueError('공개 연간 배출은 0 이상이거나 결측이어야 합니다.')
        def scaled(stock,pct):
            if stock is not None and pct is not None and fraction is not None:
                return stock*fraction*pct*10

        solo_kg = [scaled(stock,pct) for stock,pct in zip(annual,solo)]
        joint_kg = [scaled(stock,pct) for stock,pct in zip(annual,joint)]
        total = None if None in joint_kg else fsum(joint_kg)
        extra = [None if total is None or x is None else total-x for x in solo_kg]
        data[pollutant] = dict(annual=annual,blank=published,solo=solo_kg,joint=joint_kg,total=total,extra=extra)
    return dict(data=data,calendar=calendar,solo=solo,joint=joint)


def missing(fields, reference, work):
    if len(fields.get('areas',[]))!=2:
        return ['regions'],'함께 규제할 두 시군구 이름을 알려주세요.',[]
    if not reference['source']:
        years = ', '.join(str(year) for year in reference['years'])
        prompt = f'두 지역의 공통 배출 기준연도는 {years}년입니다. 어느 연도를 사용할까요?' if years else '같은 연도의 두 지역 도로 배출자료를 확인해야 합니다.'
        return ['year'],prompt,[]
    if fields.get('schedule_issue'):
        return ['week'],'시간대·공휴일·격주 조건에는 별도 통행자료가 필요합니다. 비교할 요일의 범위를 골라주세요.',list(WEEKS.values())
    if fields.get('week')=='weekdays' and not fields.get('start'):
        return ['start'],'평일 수를 세려면 시작일이 필요합니다. 예를 들어 2027-01-04입니다.',[]
    keys = []
    prompts = []
    if 'days' not in fields:
        keys.append('days')
        prompts.append('공통 시행 일수')
    if None in work['solo']:
        unresolved = [area for area,value in zip(fields['areas'],work['solo']) if value is None]
        keys.append('activity' if len(unresolved)==2 else 'activity_'+unresolved[0]['code'])
        subject = '두 지역의' if len(unresolved)==2 else unresolved[0]['name']+'의'
        prompts.append(subject+' 도로 활동 감소율(%)')
    if keys:
        return keys,', '.join(prompts)+'을 알려주세요. 예를 들어 이틀 동안 두 구의 도로 활동을 각각 15% 줄이는 경우입니다.',[]
    return [],None,[]


def _effect_note(fields):
    return ('공동 시행 때 따로 입력한 활동 감소율을 적용했습니다.' if fields.get('joint_pct') else
            '공동 시행의 지역별 활동 감소율은 각 단독 시행과 같게 두었습니다.')


def build(fields,reference,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess(fields,reference)
    primary = fields.get('pollutant','NOx')
    areas = fields.get('areas',[])
    names = [area['name'] for area in areas]
    record = work['data'].get(primary)
    summary = '각 구가 단독으로 시행할 때와 두 구가 함께 시행할 때의 도로 직접 배출을 비교합니다.'
    inputs,metrics,table = [],[],[]
    for name in names:
        inputs.append(_input('규제 지역',name))
    if reference['source']:
        inputs.append(_input('공통 배출 기준연도',reference['year'],'년','CAPSS 공표 산정 소계'))
        summary += f" 두 지역의 CAPSS {reference['year']}년 도로이동오염원 자료를 사용합니다."
    if work['calendar']:
        cal = work['calendar']
        count = sum(cal['denominators'].values())
        inputs.append(_input('실제 시행일수' if cal.get('active_dates') else '일평균 환산 기간',count,'일',
                             '공통 일정' if cal.get('active_dates') else 'CAPSS 연평균의 연속 일수 가정'))
    for i,name in enumerate(names):
        if work['solo'][i] is not None:
            inputs.append(_input(name+' 단독 활동 감소율',work['solo'][i],'%','사용자 시나리오'))
        if work['joint'][i] is not None:
            inputs.append(_input(name+' 공동 활동 감소율',work['joint'][i],'%','사용자 시나리오' if fields.get('joint_pct',{}).keys()&{areas[i]['code'],'all'} else '단독 시행과 동일 가정'))
    for species,row in work['data'].items():
        label = {'물질':species,'공동 감축(kg)':row['total']}
        for i,name in enumerate(names):
            label.update({name+' 기준(t/년)':row['annual'][i],name+' 단독(kg)':row['solo'][i],
                          name+' 공동 기여(kg)':row['joint'][i],name+' 단독 대비 차이(kg)':row['extra'][i],
                          name+' 공표 상세 빈칸':row['blank'][i]})
        table.append(label)
    if record and record['total'] is not None:
        solo = [f"{name} 단독 {_n(value)}kg" if value is not None else f'{name} 단독 산출 보류' for name,value in zip(names,record['solo'])]
        extra = [f"{name} 단독 대비 {_n(abs(value))}kg {'증가' if value>0 else '감소'}"
                 if value else f'{name} 단독 대비 차이 0kg' for name,value in zip(names,record['extra']) if value is not None]
        summary = (f"{primary} 감축량은 {' · '.join(solo)} · 공동 {_n(record['total'])}kg입니다. "
                   + (' · '.join(extra)+'입니다. ' if extra else '')
                   + _effect_note(fields))
        metrics = [_metric('공동 '+primary+' 감축',record['total'],'kg','두 지역의 직접 배출 감축 합계')]
    if record:
        for name,value in zip(names,record['solo']):
            if value is not None:
                metrics.append(_metric(name+' 단독 감축',value,'kg','해당 지역 직접 배출'))
        if work['calendar'] and None not in work['solo'] and record['total'] is None:
            summary += f' {primary}의 공동 감축은 두 지역의 공표 소계를 모두 확인할 때까지 보류합니다.'
    urls = {row['version'].get('source_url') for row in reference['source']} - {None}
    sources = [dict(title='국가미세먼지정보센터 도로이동오염원 통계',url=url) for url in sorted(urls or {CAPSS_URL})]
    sources.append(dict(title='도로 구간별 교통·배출 산정 참고',url=ROAD_GUIDANCE))
    return _envelope(KIND,'두 지역 차량 규제의 직접 배출 비교',summary,metrics,[],inputs,
                     dict(method=METHOD,work=work,source_snapshot={'sources':sources}),
                     ['연간 CAPSS 공표 소계를 시행일에 균등 배분하고 활동당 배출과 차종·속도 구성을 일정하게 둡니다.',
                      '평일 일정은 월~금 기준이며 공휴일 제외를 별도로 적용하지 않습니다.',
                      '단독 시행은 규제 지역의 직접 감축을 집계합니다. 인접 지역 우회·정체·대체 통행은 도로별 자료가 필요하며 이 비교의 범위 밖입니다.',
                      '대기 중 농도·노출·건강편익은 별도 입력이 필요합니다. 도로 재비산먼지는 CAPSS에서 별도 부문입니다.'],
                     adapter_request=dict(fields=fields,reference=reference,question=question),tables={'지역·물질별 단독 및 공동 감축':table} if table else {})


def validate_result(result):
    if build(**result['adapter_request'])!=result:
        raise ValueError('저장된 두 지역의 배출자료와 대안 계산이 일치하지 않습니다.')


def columns(result):
    fields,reference = (result['adapter_request'][key] for key in ('fields','reference'))
    work = result['document']['work']
    primary = fields.get('pollutant','NOx')
    baseline = work['data'].get(primary)
    areas = fields.get('areas',[])
    names = [area['short'] for area in areas]
    if len(set(names))!=len(names):
        names = [area['name'] for area in areas]
    values, equations = [],[]
    for i,area in enumerate(areas):
        annual = baseline['annual'][i] if baseline else None
        stock = f"CAPSS {reference['year']}년 · {primary} {_n(annual)}t/년" if annual is not None else f'{primary} 기준 확인 중'
        if work['solo'][i] is not None:
            stock += f" · 단독 {_n(work['solo'][i])}% / 공동 {_n(work['joint'][i])}%"
        values.append(EquationValue(area['name'],stock))
    if cal:=work['calendar']:
        fraction = ' + '.join(f'{n}/{y}' for y,n in cal['denominators'].items())
        detail = f"{fields['start']}~{cal['end']}" if cal.get('active_dates') else '연평균으로 환산'
        values.append(EquationValue('공통 시행기간',f"{sum(cal['denominators'].values())}일 · {detail}"))
        if baseline:
            for i,name in enumerate(names):
                solo,joint = (baseline[key][i] for key in ('solo','joint'))
                if solo is None:
                    continue
                annual = _n(baseline['annual'][i])
                if work['solo'][i]==work['joint'][i]:
                    formula = f"{annual} × ({fraction}) × {_n(work['solo'][i])}% × 1,000 ≈ {_n(solo)}kg"
                else:
                    formula = (f"{annual} × ({fraction}) × 1,000 × ({_n(work['solo'][i])}% 또는 {_n(work['joint'][i])}%)"
                               f" ≈ 단독 {_n(solo)}kg · 공동 {_n(joint)}kg")
                equations.append(EquationValue(name+' '+primary,formula))
            if (total:=baseline['total']) is not None:
                equations.append(EquationValue('공동 시행 감축 합계',' + '.join(_n(x) for x in baseline['joint'])+f' ≈ {_n(total)}kg'))
    outputs = [EquationValue(row['label'],f"{_n(row['value'])} {row['unit']}") for row in result['metrics']]
    if baseline:
        extra = [f'{name} 대비 {_n(x)}kg' for name,x in zip(names,baseline['extra']) if x is not None]
        if extra:
            outputs.append(EquationValue('단독 대비 공동 감축 차이',' · '.join(extra)))
    if prompt:=missing(fields,reference,work)[1]:
        outputs.append(EquationValue('추가 입력',prompt))
    return values,equations or [EquationValue('직접 배출 감축','각 구의 기준 배출량 × 시행일 비중 × 도로 활동 감소율')],outputs
