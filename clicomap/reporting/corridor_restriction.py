"""Show the crossings, substituted estimates and evidence for a single road."""

from clicomap.planning.corridor_restriction import CALENDAR, DIRECTIONS, POINT, SCALARS, SEOUL, STATION_DIRECTIONS, assess
from .shore_cost_boundary import format_value as n
from .worked_model import EquationValue


KIND = 'corridor_restriction'
METHOD = ('같은 도로·방향·시간대에서 전체 통행 → 5등급 → 면제 제외 → 준수·미운행·우회를 구분합니다. '
          '확인한 반응의 직접 NOx 순감축은 원래 구간에서 피한 배출에서 우회구간 배출을 뺍니다.')


def _preferred_days_text(fields):
    window=fields['preferred_days']
    year=f"{window['year']}년 " if 'year' in window else ''
    return f"{year}{window['month']}월 평일 {window['days']}일"


def next_input(fields,work):
    if 'place' not in fields:
        return ('place',),'어느 시군구의 도로인지 알려주세요.'
    if 'corridor' not in fields:
        return ('corridor',),'변경한 지역에서 어느 도로를 검토할지 알려주세요.'
    if not work['dates']:
        if 'preferred_days' in fields:
            return ('dates',),f"{_preferred_days_text(fields)} 조건을 기록했습니다. 시행 예정 날짜를 연도와 함께 알려주세요."
        return ('dates',),'실제 시행일 또는 관측일을 알려주세요. 예를 들어 시행일 2027-01-04, 2027-01-05입니다.'
    if 'hours' not in fields:
        return ('hours',),'출근 시간의 시작·종료를 알려주세요. 예를 들어 오전 7시~10시입니다.'
    if 'direction' not in fields:
        return ('direction',),'양방향인지, 한 방향만 제한하는지 알려주세요.'
    if fields.get('history') and fields['direction'] not in STATION_DIRECTIONS and work['traffic'] is None:
        return ('direction',),'공개 원장을 적용할 방향을 선릉역 → 포스코사거리, 반대 방향, 양방향 중에서 알려주세요.'
    if work['eligible'] is None:
        if work['traffic'] is None:
            return ('traffic_total','eligible_total'),'같은 기간·시각·방향의 전체 통행량 또는 면제를 이미 뺀 5등급 통행량을 알려주세요.'
        absent = [key for key in ('grade_pct','exempt_pct') if key not in fields]
        return tuple(absent),' · '.join(SCALARS[key][0]+'(%)' for key in absent)+'을 알려주세요. 면제 제외 대상 통행량을 바로 입력해도 됩니다.'
    if 'compliance' not in fields:
        return ('compliance',),'면제를 뺀 대상 통행 중 제한을 따를 비율을 알려주세요. 예를 들어 준수율 80%입니다.'
    if any(p['obey'] for p in work['scenarios'].values()):
        absent = [key for key in ('cancel_pct','detour_pct') if key not in fields]
        if absent:
            return tuple(absent),' · '.join(SCALARS[key][0]+'(%)' for key in absent)+'을 알려주세요.'
    if any(p.get('cancelled',0) or p.get('detoured',0) for p in work['scenarios'].values()):
        absent = [key for key in ('segment_km','original_ef') if key not in fields]
        if absent:
            return tuple(absent),'NOx를 계산할 '+ ' · '.join(SCALARS[key][0]+'('+SCALARS[key][1]+')' for key in absent)+'을 알려주세요.'
    if any(p.get('detoured',0) and 'net_nox' not in p for p in work['scenarios'].values()):
        absent = [key for key in ('detour_km','detour_ef') if key not in fields]
        if absent:
            return tuple(absent),'우회 배출을 반영할 '+ ' · '.join(SCALARS[key][0]+'('+SCALARS[key][1]+')' for key in absent)+'을 알려주세요.'
        return ('extra_km','same_detour'),'변경안의 우회거리 증감 또는 “우회 거리는 그대로” 중 하나를 알려주세요.'
    return (), ''


def _steps(fields,work):
    rows = []

    def add(label,value,unit,expression,basis='사용자 제시 조건'):
        rows.append(dict(label=label,value=value,unit=unit,basis=basis,
                         equation=f'{expression} = {n(value)} {unit}'))

    hist = work['history']
    if hist and hist['mean'] is not None:
        add('선릉역 하루 평균 통행량',hist['mean'],'대/일',f"{n(hist['total'])} ÷ {hist['days']}",'서울시 공개 과거 관측')
    if work['traffic'] is not None:
        basis = work['traffic_basis']
        formula = {'historical':lambda:f"{n(hist['mean'])} × {len(work['dates'])}",
                   'observed':lambda:' + '.join(n(fields['observations'][day]) for day in work['dates']),
                   'user_total':lambda:n(fields['traffic_total'])}[basis]()
        add('시행기간 전체 통행량',work['traffic'],'대',formula,
            {'historical':'공개 과거 교통량 대용','observed':'사용자 제시 일별 관측','user_total':'사용자 제시 기간 합계'}[basis])
    elif work['observed_count']:
        counts = [fields['observations'][day] for day in work['dates'] if fields['observations'].get(day) is not None]
        add('유효일 통행량 소계',work['observed_subtotal'],'대',' + '.join(n(v) for v in counts),'사용자 제시 유효일 한정')
    if work['grade'] is not None:
        add('5등급 통행량',work['grade'],'대',f"{n(work['traffic'])} × {n(fields['grade_pct']/100)}")
    if work['eligible'] is not None:
        eligible = work['eligible']
        direct = fields.get('eligible_total')
        add('면제 제외 대상 통행량',eligible,'대',n(direct) if direct is not None else
            f"{n(work['grade'])} × (1 − {n(fields['exempt_pct']/100)})",
            '사용자 제시 기간 합계' if direct is not None else '같은 범위의 전체 통행과 비율 적용')
    for side,p in work['scenarios'].items():
        label = '기준안' if side=='base' else '변경안'
        rate = fields['compliance' if side=='base' else 'after_compliance']/100
        add(label+' 준수 통행량',p['obey'],'대',f"{n(work['eligible'])} × {n(rate)}")
        for key,word,field in (('cancelled','미운행','cancel_pct'),('detoured','우회','detour_pct')):
            if key in p:
                add(label+' '+word+' 통행량',p[key],'대',f"{n(p['obey'])} × {n(fields[field]/100)}" if field in fields else '준수 통행량 0')
        if p.get('unknown_response'):
            add(label+' 반응 미분류 통행량',p['unknown_response'],'대',
                f"{n(p['obey'])} − {n(p['cancelled'])} − {n(p['detoured'])}")
        if 'local_nox' in p:
            add(label+' 제한구간 NOx 회피',p['local_nox'],'kg',
                f"({n(p['cancelled'])} + {n(p['detoured'])}) × {n(fields.get('segment_km',0))} × {n(fields.get('original_ef',0))} ÷ 1,000"
                if p['cancelled'] or p['detoured'] else '해당 구간을 벗어난 통행 0')
        if 'detour_nox' in p:
            add(label+' 우회구간 NOx 배출',p['detour_nox'],'kg',f"{n(p['detoured'])} × {n(p['detour_distance'])} × {n(fields['detour_ef'])} ÷ 1,000"
                if p['detoured'] else '우회 통행 0')
            add(label+' 확인한 반응의 NOx 순감축',p['net_nox'],'kg',f"{n(p['local_nox'])} − {n(p['detour_nox'])}")
    if 'net_change' in work:
        add('NOx 순감축 차이 · 변경−기준',work['net_change'],'kg',
            f"{n(work['scenarios']['after']['net_nox'])} − ({n(work['scenarios']['base']['net_nox'])})")
    return rows


def build(fields,question):
    from clicomap.assistant.conversation_models import _envelope, _input, _metric

    work = assess(fields)
    steps = _steps(fields,work)
    hist = work['history']
    hours = fields.get('hours')
    inputs = []
    if 'place' in fields:
        inputs.append(_input('대상 지역',fields['place']['name'],basis='사용자 입력'))
    inputs.append(_input('규제 범위',fields.get('corridor','대상 도로')+' · 5등급 통행',basis='사용자 제시 정책'))
    if hours:
        direction = DIRECTIONS.get(fields.get('direction'),'방향 확인 중')
        inputs.append(_input('시행 시간·방향',f'{hours[0]:02d}:00–{hours[1]:02d}:00 · {direction}',basis='사용자 입력'))
    if work['dates']:
        inputs.append(_input('시행일',', '.join(work['dates']),basis='공개 달력 적용' if 'first_workdays' in fields else '사용자 입력',
                             source=CALENDAR['url'] if 'first_workdays' in fields else '질문과 후속 답변'))
    elif 'preferred_days' in fields:
        inputs.append(_input('희망 일정',_preferred_days_text(fields),basis='사용자 입력 · 날짜 확인 전'))
    if 'exemption_note' in fields:
        inputs.append(_input('면제 대상',fields['exemption_note'],basis='사용자가 정한 예외'))
    if hist and hist['mean'] is not None:
        inputs.append(_input('같은 시간대의 2025년 1월 평균',hist['mean'],'대/일','서울시 TOPIS · 과거 관측',hist['source']['url']))
    for key,(label,unit) in SCALARS.items():
        if key in fields:
            inputs.append(_input(label,fields[key],unit,'사용자 입력 · 현장 검증 별도'))
    sources = [POINT,SEOUL] if fields.get('teheran') else []
    if hist:
        sources[0:1] = [hist['source']]
    if 'first_workdays' in fields and work['dates']:
        sources.append(CALENDAR)
    tables = {'계산 과정':[{'결과':row['label'],'숫자 대입':row['equation'],'자료 구분':row['basis']} for row in steps]}
    if sources:
        tables['공개 근거'] = [{'자료':item['title'],'주소':item['url']} for item in sources]
    if 'observations' in fields or fields.get('review_observations'):
        obs = fields.get('observations',{})
        checked = work['dates'] or sorted(obs)
        tables['일별 관측과 결측'] = [{'일자':day,'관측 교통량(대)':obs.get(day),'자료 상태':'관측 입력' if obs.get(day) is not None
                                  else '결측 신고' if day in obs else '자료 미입력'} for day in checked]
    if hist:
        tables['과거 관측 유효일'] = [{'일자':row['day'],'교통량(대)':row['count'],'자료 상태':'시간·방향 완비' if row['count'] is not None
                                  else '선택한 시간·방향 중 결측'} for row in hist['rows']]
    def priority(row):
        label = row['label']
        return (0 if '순감축' in label else 1 if ('미운행 통행량' in label or '우회 통행량' in label) else
                2 if '면제 제외' in label or '시행기간 전체' in label else 3)

    summary = []
    if days:=work['dates']:
        summary.append('시행일 '+', '.join(days[:5])+(' 외' if len(days)>5 else '')+'입니다.')
    if 'exemption_note' in fields and work['eligible'] is None:
        summary.append(f"면제 조건에 ‘{fields['exemption_note']}’를 기록했습니다.")
    if {'compliance','after_compliance'}<=fields.keys() and not work['scenarios']:
        summary.append(f"준수율 {n(fields['compliance'])}%에서 {n(fields['after_compliance'])}%로 바뀌는 조건입니다.")
        if 'extra_km' in fields:
            summary.append(f"변경안의 우회거리 증감은 {fields['extra_km']:+g}km입니다.")
    headline = sorted(steps,key=priority)[:3]
    if headline:
        summary.append(' · '.join(f"{row['label']} {n(row['value'])}{row['unit']}" for row in headline)+'.')
    if fields.get('review_observations') and not work['observed_count']:
        summary.append('센서가 고장 난 날짜는 결측으로 표시합니다. 같은 시간·방향의 유효일만 모아 기준 교통량을 계산할 수 있습니다.')
    if work['dates'] and ('observations' in fields or fields.get('review_observations')):
        summary.append(f"시행일 {len(work['dates'])}일 중 관측 입력이 있는 날은 {work['observed_count']}일입니다.")
    if work['traffic_basis']=='historical':
        summary.append(f"2025년 1월 TOPIS의 유효 평일 {hist['days']}/{hist['expected']}일에서 구한 과거 대용값입니다.")
    if any(p.get('unknown_response') for p in work['scenarios'].values()):
        summary.append('미분류 통행의 거리·배출 반응은 추가 확인이 필요합니다.')
    if not summary:
        summary.append('같은 구간에서 5등급·면제 제외 통행량을 먼저 확인하고 미운행과 우회를 따로 계산합니다.')
    limits = [METHOD,'공개 교통량은 선릉역을 통과한 전체 차량입니다. 고유 차량 수·5등급·면제·우회 여부는 포함되지 않습니다.',
              '지정 지점·방향의 2025년 1월 유효 평일 평균은 같은 시간대의 2027년 1월 평일에서만 참고 시나리오로 적용합니다. 다른 도로·실행 시점 실측은 추가 자료가 필요합니다.',
              'NOx는 사용자가 제시한 거리와 배출계수에 따른 제한·우회구간의 직접 배출 차이입니다. 추가 구간·정체·농도·건강 영향은 별도입니다.']
    return _envelope(KIND,'도로 구간 5등급 차량 제한', ' '.join(summary),
        [_metric(row['label'],row['value'],row['unit'],row['basis']) for row in sorted(steps,key=priority)],[],inputs,
        dict(work=work,steps=steps,method=METHOD,scope_pending=not steps,source_snapshot={'sources':sources}),limits,
        adapter_request=dict(fields=fields,question=question),tables=tables)


def validate_result(result):
    if build(**result['adapter_request'])!=result:
        raise ValueError('도로 구간 계산의 입력·근거와 결과가 일치하지 않습니다.')
    return result


def columns(result):
    document = result['document']
    row = EquationValue
    inputs = [row(item['label'],f"{n(item['value']) if type(item['value']) in (int,float) else item['value']} {item['unit']}".strip(),
                  item['basis']) for item in result['inputs']]
    steps = [row(item['label'],item['equation']) for item in document['steps']]
    outputs = [row(item['label'],f"{n(item['value'])} {item['unit']}",item['basis']) for item in result['metrics']]
    if not outputs and document['work']['dates']:
        outputs = [row('시행일 확인',', '.join(document['work']['dates']))]
    if not outputs:
        fields = result['adapter_request']['fields']
        outputs = [row('다음 확인',next_input(fields,document['work'])[1])]
    return inputs,steps or [row('계산 기준',METHOD)],outputs


def summary_columns(result,record):
    inputs,steps,outputs = record
    fields,work = result['adapter_request']['fields'],result['document']['work']
    indexed = {row.label:row.expression for row in inputs}
    location = ' · '.join(indexed[name] for name in ('대상 지역','규제 범위') if name in indexed)
    schedule = ' · '.join(indexed[name] for name in ('시행일','시행 시간·방향') if name in indexed)
    compact = [EquationValue('대상 구간',location)]
    if schedule:
        compact.append(EquationValue('시행 시간과 방향',schedule))
    elif '희망 일정' in indexed:
        compact.append(EquationValue('희망 일정',indexed['희망 일정']))
    if work['traffic_basis']=='historical':
        hist = work['history']
        compact.insert(2,EquationValue('TOPIS 2025년 1월 공개 관측',f"{n(hist['mean'])}대/일 · 유효 {hist['days']}/{hist['expected']}일"))
    groups = {
        '통행량과 규제대상':(('traffic_total','전체'),('grade_pct','5등급'),('exempt_pct','면제'),('eligible_total','면제 제외')),
        '시행 반응 비율':(('compliance','기준 준수'),('after_compliance','변경 준수'),('cancel_pct','미운행'),('detour_pct','우회')),
        'NOx 계산 적용값':(('segment_km','원래'),('detour_km','기준 우회'),('extra_km','우회 증감'),('original_ef','원래 NOx'),('detour_ef','우회 NOx')),
    }
    for label,group in groups.items():
        applied = [f'{hint} {n(fields[key])}{SCALARS[key][1]}' for key,hint in group if key in fields]
        if applied:
            compact.append(EquationValue(label,' · '.join(applied)))
    if len(compact)<=3 and '면제 대상' in indexed:
        compact.append(EquationValue('면제 대상',indexed['면제 대상']))
    equations = {row.label:row for row in steps}
    selected = [equations[row.label] for row in outputs[:4] if row.label in equations]
    return compact, selected or steps[:4], outputs[:4]
