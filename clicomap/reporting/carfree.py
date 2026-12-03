"""Render car-free schedule, bus, concentration and street-coverage evidence."""

from clicomap.planning.carfree import (AIR_SOURCE, BUDGET_SOURCE, BUS_SOURCE, CHEONGGYE_SOURCE, DAEHAKRO_HOURS, KEYS,
                                       PERIODS, PILOT_SOURCE, ROSTER, SCALARS, TOPIS_SOURCE, assess)
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'carfree'
TITLES = {'schedule':'차 없는 거리 · 시범과 주말 운영', 'bus':'차 없는 거리 · 우회 버스의 통행시간',
          'monitor':'차 없는 거리 · 상가 앞과 구 측정소 관측', 'coverage':'차 없는 거리 · 통제에서 빠진 도로'}
METHODS = {
    'schedule':'통제 시간에 시간당 비용과 대상 통행량을 곱합니다. 일요일 종료 상한은 해당 날의 통제 시간에만 적용됩니다.',
    'bus':'통제 전후 버스 거리와 평균속도로 구간 통행시간을 각각 계산합니다. NOx는 해당 거리와 배출계수를 적용합니다.',
    'monitor':'같은 입경·위치·평균시간과 대응되는 날짜·시간대로 맞춘 관측에서 지점별로 시행 중 농도에서 시행 전 농도를 뺍니다.',
    'coverage':'두 구역의 전체 목록에서 통제 도로를 빼고, 우회로 확인된 도로는 전체 목록의 안팎을 구분합니다.',
}
LIMITS = {
    'schedule':'시간당 통행량은 통제의 영향 범위를 가늠하는 입력입니다. 미운행·우회·농도 변화와 실제 비용은 별도입니다.',
    'bus':'거리·속도·같은 범위의 운행횟수는 사용자가 정한 자료를 적용합니다. 이 값만으로 다른 도로의 배출이나 정체를 추정할 수 없습니다.',
    'monitor':'상가 앞 관측과 구 측정소의 공간 대표성이 다릅니다. 방향이 다르면 각 지점에서 관측된 변화로 해석하며, 기상·배경과 동시 정책을 확보해야 효과를 분리할 수 있습니다.',
    'coverage':'비통제 구간에도 우회 차량이 늘 수 있습니다. 우회 그림이나 명단을 받으면 실제 영향 범위를 따로 대조할 수 있습니다.',
}


def clock(minutes):
    h,m = divmod(minutes,60)
    return f'{h:02d}:{m:02d}'


def next_input(fields,work):
    mode = fields['mode']
    if not fields.get('place'):
        return ('place',),'어느 시군구의 사업인지 알려주세요.'
    if mode=='schedule':
        if 'pilot' not in work['hours']:
            return ('pilot',),'하루 시범안의 통제 시작·종료 시각을 알려주세요. 예를 들어 시범 10시~21시입니다.'
        for key in ('sat','sun'):
            if PERIODS[key] not in work['windows']:
                return (key,),PERIODS[key]+' 통제 시작·종료 시각을 알려주세요. 두 날이 같다면 주말 공통 시간으로 입력해도 됩니다.'
        if absent:=tuple(key for key in ('fixed','hour_cost') if key not in fields):
            return absent,' · '.join(SCALARS[key][0] for key in absent)+'를 알려주세요. 준비비가 없으면 0원으로 입력해 주세요.'
        if 'hour_count' not in fields:
            return ('hour_count',),'통제 대상 규모를 보려면 같은 구간의 시간당 대상 통행량을 알려주세요.'
    if mode=='bus':
        if absent:=tuple(key for key in ('bus_before_km','bus_after_km','bus_before_speed','bus_after_speed') if key not in fields):
            return absent,'필요한 입력은 '+', '.join(SCALARS[key][0] for key in absent)+'입니다. 같은 구간이면 공통 거리를 입력해도 됩니다.'
        if fields.get('want_nox') and (absent:=tuple(key for key in ('bus_before_ef','bus_after_ef') if key not in fields)):
            return absent,'같은 차량과 해당 도로 조건의 통제 전·중 NOx 계수(g/km)를 알려주세요.'
    if mode=='monitor':
        if 'species' not in fields:
            return ('species',),'비교할 입경이 PM2.5인지 PM10인지 알려주세요.'
        if absent:=tuple(key for key in KEYS[mode] if key in SCALARS and key not in fields):
            return absent,'같은 시간대 관측의 '+', '.join(SCALARS[key][0] for key in absent)+'를 µg/m³로 알려주세요.'
        if fields.get('paired') is not True:
            return ('paired',),'지점별 측정 위치가 유지됐고 입경·평균시간·전후 날짜·시간대를 맞췄나요?'
    if mode=='coverage':
        if absent:=tuple(key for key in ('roads','closed') if key not in fields):
            return absent,' · '.join(ROSTER[key] for key in absent)+'를 도로 이름이나 구간 ID로 알려주세요. 목록은 쉼표로 나눕니다.'
    return (), ''


def _steps(fields,work):
    rows = []

    def add(label,value,unit,formula,basis='사용자가 지정한 범위'):
        rows.append(dict(label=label,value=value,unit=unit,equation=formula+' = '+n(value)+' '+unit if type(value) in (int,float)
                         else formula+' → '+value,basis=basis))

    mode = fields['mode']
    if mode=='schedule':
        for key,label in (('pilot','시범안'),('weekend','주말안')):
            if key not in work['hours']:
                continue
            time = work['hours'][key]
            pieces = ['시범일'] if key=='pilot' else ['토요일','일요일']
            def time_formula(day):
                start,end = work['windows'][day]
                if day=='일요일' and 'sun_cap' in fields:
                    return f'max(0, min({clock(end)}, {clock(fields["sun_cap"])}) − {clock(start)})'
                return f'({clock(end)} − {clock(start)})'
            add(label+' 통제 시간',time,'시간',' + '.join(time_formula(day) for day in pieces),
                '대학로 공개 시간표 적용' if key=='pilot' and work['reference'] else '사용자 제시 시간대')
            if key in work['spending']:
                spending = work['spending'][key]
                add(label+' 비용',spending,'원',f"{n(fields['fixed'])} + {n(time)} × {n(fields['hour_cost'])}")
                if 'budget' in fields:
                    add(label+' 예산 잔액',fields['budget']-spending,'원',f"{n(fields['budget'])} − {n(spending)}")
            if key in work['counts']:
                add(label+' 통제대상 통행',work['counts'][key],'대',f"{n(time)} × {n(fields['hour_count'])}",'동일한 시간당 통행량 가정')
        if len(work['spending'])==2:
            pilot,weekend = (work['spending'][key] for key in ('pilot','weekend'))
            add('주말안 추가비용',weekend-pilot,'원',f'{n(weekend)} − {n(pilot)}')
        if len(work['counts'])==2:
            pilot,weekend = (work['counts'][key] for key in ('pilot','weekend'))
            add('주말안 추가 통제대상 통행',weekend-pilot,'대',f'{n(weekend)} − {n(pilot)}','동일한 시간당 통행량 가정')
    elif mode=='bus':
        if 'delay' in work:
            add('버스 1회 통행시간 차이',work['delay'],'분',f"{n(work['time']['after'])} − {n(work['time']['before'])}")
        if 'delay_total' in work:
            add('공통 운행횟수의 버스 시간 차이',work['delay_total'],'대·시간',f"{n(work['delay'])} × {n(fields['bus_runs'])} ÷ 60")
        for phase,label in (('before','통제 전'),('after','통제 중')):
            if phase in work['time']:
                add(label+' 버스 1회 통행시간',work['time'][phase],'분',
                    f"60 × {n(fields['bus_'+phase+'_km'])} ÷ {n(fields['bus_'+phase+'_speed'])}")
        if 'nox_delta' in work:
            add('버스 1회 NOx 차이',work['nox_delta'],'g',
                f"({n(fields['bus_after_km'])} × {n(fields['bus_after_ef'])}) − ({n(fields['bus_before_km'])} × {n(fields['bus_before_ef'])})")
        if 'nox_total' in work:
            add('공통 운행횟수의 NOx 차이',work['nox_total'],'kg',f"{n(work['nox_delta'])} × {n(fields['bus_runs'])} ÷ 1,000")
    elif mode=='monitor':
        for site,label in (('shop','상가 앞'),('district','구 측정소')):
            if site in work:
                add(label+' '+fields['species']+' 변화',work[site],'µg/m³',
                    f"{n(fields[site+'_after'])} − {n(fields[site+'_before'])}",'비교 조건을 확인한 사용자 제시 관측')
    elif work:
        for key,label in (('outside','통제에서 빠진 도로'),('covered','통제 도로'),('reroute','두 구역 안 우회 도로'),
                          ('external','두 구역 밖 우회 도로')):
            if key in ('reroute','external') and not work['detours_provided']:
                continue
            values = ' · '.join(work[key]) or '없음'
            overall,closed,detours = ('{'+', '.join(fields.get(group,[]))+'}' for group in ('roads','closed','detours'))
            operator = {'outside':f'{overall} − {closed}','covered':f'{overall} ∩ {closed}',
                        'reroute':f'{detours} ∩ {overall}','external':f'{detours} − {overall}'}[key]
            add(label,values,'',operator)
    return rows


def _primary(rows,mode):
    if mode=='schedule':
        keys = ('시범안 비용','주말안 비용','주말안 추가 통제대상 통행','주말안 추가비용',
                '시범안 통제 시간','주말안 통제 시간')
        labels = {row['label']:row for row in rows}
        return [labels[key] for key in keys if key in labels]
    if mode=='bus':
        order = ('버스 1회 통행시간 차이','공통 운행횟수의 버스 시간 차이','공통 운행횟수의 NOx 차이','버스 1회 NOx 차이')
        return sorted(rows,key=lambda row:order.index(row['label']) if row['label'] in order else len(order))
    return rows


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    mode = fields['mode']
    work = assess(fields)
    rows = _steps(fields,work)
    primary = _primary(rows,mode)
    inputs = [_input('대상 지역',fields['place']['name'])] if 'place' in fields else []
    sources = []
    if (fields.get('place') or {}).get('code')=='11110':
        sources.extend({'schedule':(PILOT_SOURCE,TOPIS_SOURCE,BUDGET_SOURCE),'bus':(TOPIS_SOURCE,BUS_SOURCE),
                        'monitor':(CHEONGGYE_SOURCE,AIR_SOURCE),'coverage':(TOPIS_SOURCE,CHEONGGYE_SOURCE)}[mode])
    for key in KEYS[mode]:
        if key in SCALARS and key in fields:
            label,unit = SCALARS[key]
            inputs.append(_input(label,fields[key],unit,'사용자 제시 관측·조건' if mode=='monitor' else '사용자 제시 조건'))
    if mode=='schedule':
        for label,window in work['windows'].items():
            public = label=='시범일' and work['reference']
            inputs.append(_input(label+' 통제 시각','–'.join(map(clock,window)),
                basis='2025-08-30 대학로 공개 공지 참고' if public else '사용자 제시 시각',
                source=PILOT_SOURCE['url'] if public else '질문과 후속 답변'))
        if 'sun_cap' in fields:
            inputs.append(_input(PERIODS['sun_cap'],clock(fields['sun_cap']),basis='사용자 제시 상한'))
    if mode=='monitor':
        if fields.get('species'):
            inputs.append(_input('관측 입경',fields['species']))
        if fields.get('paired') is True:
            inputs.append(_input('전후 관측 조건','지점별 위치 유지 · 입경·평균시간 및 전후 날짜·시간대 대응',basis='사용자 확인'))
    if mode=='coverage':
        for key,label in ROSTER.items():
            if key in fields:
                inputs.append(_input(label,', '.join(fields[key]) or '없음',basis='사용자 제시 명단'))

    tables = {'계산 과정':[{'결과':row['label'],'숫자 대입·집합 연산':row['equation'],'근거':row['basis']} for row in rows]}
    if sources:
        tables['공개 근거'] = [{'자료':ref['title'],'주소':ref['url']} for ref in sources]
    limits = [METHODS[mode],LIMITS[mode]]
    if mode=='schedule' and BUDGET_SOURCE in sources:
        limits.append('종로구 2026년도 예산안 예결위 조정내역의 대학로 교통통제 용역은 1억 6,000만 원에서 5,000만 원을 감액한 1억 1,000만 원입니다. 사업 단위 심의 자료이며 회당 지출이나 이틀 비용은 별도입니다.')
    if mode=='coverage' and work:
        tables['도로별 구분'] = [{'도로':name,'통제 상태':'통제' if name in work['covered'] else '통제 제외',
            '우회':'확인' if name in work['reroute'] else '자료 별도'} for name in sorted(set(work['covered']+work['outside']))]
        tables['도로별 구분'].extend({'도로':name,'통제 상태':'두 구역 밖','우회':'확인'} for name in work['external'])
    summary = ' · '.join(f"{row['label']} {n(row['value']) if type(row['value']) in (int,float) else row['value']}{(' '+row['unit']) if row['unit'] else ''}"
                         for row in primary[:3])+'.' if primary else METHODS[mode]
    if mode=='schedule' and 'sun_cap' in fields:
        summary += f" 일요일 종료 상한은 {clock(fields['sun_cap'])}입니다."
    if mode=='schedule' and 'budget' in fields and work['spending']:
        names = {'pilot':'시범안','weekend':'주말안'}
        budget_results = [names[name]+(' 예산 이내' if cost<=fields['budget'] else ' 예산 초과')
                          for name,cost in work['spending'].items()]
        summary += ' '+' · '.join(budget_results)+'.'
    if mode=='monitor' and {'shop','district'}<=work.keys() and work['shop']*work['district']<0:
        summary += ' 두 지점은 반대 방향으로 변했습니다. 상가 앞과 구 측정소는 각각의 관측 범위로 해석합니다.'
    if mode=='coverage' and work and 'detours' not in fields:
        summary += ' 우회 여부는 별도 확인이 필요합니다.'
    metric_rows = [row for row in primary if type(row['value']) in (int,float)]
    return _envelope(KIND,TITLES[mode],summary,[_metric(row['label'],row['value'],row['unit'],row['basis']) for row in metric_rows],
        [],inputs,dict(work=work,steps=rows,method=METHODS[mode],scope_pending=not rows,source_snapshot={'sources':sources}),
        limits,adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if result!=build(**result['adapter_request']):
        raise ValueError('차 없는 거리의 적용 입력과 계산 기록이 일치하지 않습니다.')
    return result


def columns(result):
    row = EquationValue
    fields,doc = result['adapter_request']['fields'],result['document']
    inputs = [row(item['label'],f"{n(item['value']) if type(item['value']) in (float,int) else item['value']} {item['unit']}".strip(),
                  item['basis']) for item in result['inputs']]
    steps = [row(item['label'],item['equation']) for item in doc['steps']]
    primary = _primary(doc['steps'],fields['mode'])
    outputs = [row(item['label'],f"{n(item['value']) if type(item['value']) in (float,int) else item['value']} {item['unit']}".strip(),
                   item['basis']) for item in [*primary,*(item for item in doc['steps'] if item not in primary)]]
    return (inputs or [row('검토 대상',result['title'])],steps or [row('계산 기준',doc['method'])],
            outputs or [row('다음 확인',next_input(fields,doc['work'])[1])])


def summary_columns(result,record):
    inputs,steps,outputs = record
    mode,work = result['adapter_request']['fields']['mode'],result['document']['work']
    indexed = {row.label:row.expression for row in inputs}
    compact = [row for row in inputs if row.label=='대상 지역']
    if mode=='schedule':
        if work['reference']:
            indexed['시범일 통제 시각'] += ' (대학로 공지)'
        for label,keys in (('시범·주말 시각',tuple(day+' 통제 시각' for day in work['windows'])),
                            ('일요일 종료 조건',(PERIODS['sun_cap'],)),('비용 단가·예산',tuple(SCALARS[k][0] for k in ('fixed','hour_cost','budget'))),
                            ('통행량 조건',(SCALARS['hour_count'][0],))):
            if parts:=[key+' '+indexed[key] for key in keys if key in indexed]:
                compact.append(EquationValue(label,' · '.join(parts)))
    elif mode=='bus':
        for phase,label in (('before','통제 전'),('after','통제 중')):
            if parts:=[indexed[SCALARS['bus_'+phase+'_'+key][0]] for key in ('km','speed','ef') if SCALARS['bus_'+phase+'_'+key][0] in indexed]:
                compact.append(EquationValue(label,' · '.join(parts)))
        compact.extend(row for row in inputs if row.label==SCALARS['bus_runs'][0])
    elif mode=='monitor':
        for site,label in (('shop','상가 앞'),('district','구 측정소')):
            if parts:=[('전 ' if phase=='before' else '중 ')+indexed[SCALARS[site+'_'+phase][0]]
                       for phase in ('before','after') if SCALARS[site+'_'+phase][0] in indexed]:
                compact.append(EquationValue(label,' · '.join(parts)))
        compact.extend(row for row in inputs if row.label in ('관측 입경','전후 관측 조건'))
    else:
        compact.extend(inputs[1:] if compact else inputs)
    lookup = {step.label:step for step in steps}
    shown = [lookup[out.label] for out in outputs[:4] if out.label in lookup]
    if mode=='schedule' and shown:
        for label in ('시범안 통제 시간','주말안 통제 시간'):
            if label in lookup and len(shown)<5 and lookup[label] not in shown:
                shown.append(lookup[label])
    return compact[:5] or inputs[:5],shown or steps[:4],outputs[:4]
