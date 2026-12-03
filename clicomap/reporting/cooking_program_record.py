"""Trace each restaurant result to its inputs and numerical substitution."""

from decimal import Decimal
from math import fsum

from clicomap.planning.cooking_duct_reference import SPECIES
from clicomap.planning.cooking_program import DAYS, SCOPES

from .cooking_program import DUCT_TAB, shown
from .worked_model import EquationValue, _matched


def _row(label, inputs, expression, actual, stored, unit):
    value = _matched(label, expression, actual, stored, unit, digits=6).analysis_value
    return (EquationValue(label, inputs), EquationValue(label, f'{expression} = {value}', value),
            EquationValue(label, value))


def _taken(label, inputs, stored, unit):
    value = f'{shown(stored)} {unit}'
    return (EquationValue(label, inputs), EquationValue(label, f'직접 적용 · {value}', value),
            EquationValue(label, value))


def _budget(fields, cost):
    rows = []
    notice = cost.get('notice')
    scope = cost.get('scope', fields.get('scope'))
    budget = cost['budget']
    if notice and cost['announced'] is not None:
        rows.append(_taken('공고 모집 물량', notice['window'], cost['announced'], '곳'))
    if 'public_budget' in cost and scope=='public' and 'budget' in fields:
        requested, pool = fields['budget'], cost['public_budget']
        rows.append(_row('적용 예산', f'입력 예산 {shown(requested)}원 · 공고 배정 {shown(pool)}원',
                         f'min({shown(requested)}, {shown(pool)})',min(requested,pool),budget,'원'))
    if cost['grant'] is not None:
        label = '점포당 공공지원금'
        if cost.get('grant_basis')=='notice_allocation_proxy':
            label = '점포당 계획 지원액 · 균등 배분 가정'
            pool, units, cap = cost['public_budget'], cost['announced'], cost['cap']
            rows.append(_row(label, f'배정 {shown(pool)}원 · 모집 {shown(units)}곳 · 상한 {shown(cap)}원',
                             f'min({shown(cap)}, ⌊{shown(pool)} ÷ {shown(units)}⌋)',min(cap,pool//units),cost['grant'],'원/곳'))
        elif notice and cost['grant_basis']=='notice_cap' and cost['eligible_cost'] is None:
            rows.append(_taken('점포당 공고 최대 지원액', notice['window'], cost['grant'], '원/곳'))
        elif 'unit_grant' in fields:
            rows.append(_taken(label, f'사용자 조건 {shown(fields["unit_grant"])}원/곳', cost['grant'], '원/곳'))
        else:
            rate, cap = cost['rate'],cost['cap']
            eligible_cost = cost.get('eligible_cost',cost['installation'])
            if notice and cost['grant_basis']=='notice_cap':
                label = '점포당 공고 최대 지원액'
            basis = '문헌 설치 참고비' if cost['reference'] else '인정 설치비'
            if cost['installation'] is None:
                basis = '공고 총사업비 상한'
            source = '공개 공고 보조율' if notice or fields.get('rule')=='seoul2026' else '입력 보조율'
            applied = f'{basis} {shown(cost["installation"] if cost["installation"] is not None else eligible_cost)}원 · {source} {shown(rate)}%'
            allowed = shown(eligible_cost)
            if notice and (limit:=notice.get('eligible_cost_cap_krw')) is not None and cost['installation'] is not None:
                allowed = f'min({shown(cost["installation"])}, {shown(limit)})'
                applied += f' · 인정 한도 {shown(limit)}원'
            quotient = f'⌊{allowed} × {shown(rate)}%⌋'
            computed = int(Decimal(str(eligible_cost))*Decimal(str(rate))/100)
            if cap is not None:
                applied += f' · 상한 {shown(cap)}원'
                quotient = f'min({quotient}, {shown(cap)})'
                computed = min(computed, cap)
            rows.append(_row(label, applied, quotient, computed,cost['grant'],'원/곳'))
    if cost['district'] is not None:
        rows.append(_taken('점포당 구비 부담', f'사용자 조건 {shown(fields["unit_district"])}원/곳',cost['district'],'원/곳'))
    if cost['count'] is not None:
        eligible, amount, count, spent = (cost[key] for key in ('eligible','covered','count','spent'))
        label = '예산상 편성 가능 점포' if notice else '설치 가능 점포'
        bounds = [fields['eligible']] if notice and 'eligible' in fields else []
        if notice and cost['announced'] is not None:
            bounds.append(cost['announced'])
        if not notice:
            bounds = [eligible]
        ratio = f'⌊{shown(budget)} ÷ {shown(amount)}⌋'
        expression = 'min('+', '.join([*(shown(value) for value in bounds), ratio])+')' if bounds else ratio
        applied = f'{SCOPES[scope]} {shown(budget)}원 · 곳당 {shown(amount)}원'
        if bounds:
            applied += f' · 대상 한도 {shown(min(bounds))}곳'
        rows.extend((_row(label,applied,expression,min([*bounds,budget//amount]),count,'곳'),
                     _row('검토 재원 설치 지출',f'{shown(count)}곳 · 곳당 {shown(amount)}원',
                          f'{shown(count)} × {shown(amount)}',count*amount,spent,'원'),
                     _row('검토 재원 잔액',f'예산 {shown(budget)}원 · 지출 {shown(spent)}원',
                          f'{shown(budget)} − {shown(spent)}',budget-spent,cost['balance'],'원')))
    if cost['owner'] is not None:
        install, grant, owner = (cost[key] for key in ('installation','grant','owner'))
        rows.append(_row('점주 순설치 자부담',f'설치비 {shown(install)}원 · 공공지원 {shown(grant)}원',
                         f'{shown(install)} − {shown(grant)}',install-grant,owner,'원/곳'))
        if cost['owner_total'] is not None:
            count = cost['count']
            rows.append(_row('지원점포 순설치 자부담 합계',f'{shown(count)}곳 · 곳당 {shown(owner)}원',
                             f'{shown(count)} × {shown(owner)}',count*owner,cost['owner_total'],'원'))
    if cost['filter_y'] is not None:
        annual = cost['filter_y']
        if 'filter_y' in fields:
            rows.append(_taken('점포당 연간 필터비',f'사용자 조건 {shown(annual)}원/곳·년',annual,'원/곳·년'))
        else:
            each,times = (fields[key] for key in ('filter_each','filter_times'))
            rows.append(_row('점포당 연간 필터비',f'{shown(each)}원/회 · 연 {shown(times)}회',
                             f'{shown(each)} × {shown(times)}',each*times,annual,'원/곳·년'))
        if cost['filter_total'] is not None:
            count = cost['count']
            rows.append(_row('지원점포 연간 필터비',f'{shown(count)}곳 · 곳당 {shown(annual)}원/년',
                             f'{shown(count)} × {shown(annual)}',count*annual,cost['filter_total'],'원/년'))
    return rows


def _effects(fields, work, difference):
    rows = []
    sites = work['sites']
    c,t,old,new = (fields[key] for key in ('capture_pct','delivery_pct','old_pct','new_pct'))
    applied = f'포집 {shown(c)}% · 전달 {shown(t)}% · 질량 제거 {shown(old)}→{shown(new)}%'
    rates = {day:fields.get(day+'_rate',0) for day in DAYS}
    for group,item in work['effects'].items():
        amounts = {day:fields[f'{group}_{day}_hours'] for day in DAYS}
        generated = sites*fsum(amounts[day]*rates[day] for day in DAYS)/1000
        products = ' + '.join(f'{shown(amounts[day])} × {shown(rates[day])}' for day in DAYS)
        schedule = ' · '.join(f'{DAYS[day]} {shown(hours)}h × {shown(rates[day])}g/h' for day,hours in amounts.items())
        rows.append(_row(item['label']+' 연간 PM 발생',f'{shown(sites)}곳 · {schedule}',
                         f'{shown(sites)} × ({products}) ÷ 1,000',
                         generated,fsum(row['base']['generated_kg'] for row in item['rows']),'kg/년'))
        expression = f'{shown(generated)} × {shown(c)}% × {shown(t)}% × ({shown(new)}% − {shown(old)}%)'
        rows.append(_row(item['label']+' 감축 추정',f'발생 {shown(generated)}kg/년 · {applied}',expression,
                         generated*c/100*t/100*(new-old)/100,item['kg'],'kg/년'))
    if difference is not None:
        a,b = (work['effects'][key]['kg'] for key in ('base','weekend'))
        rows.append(_row('대상 선정으로 달라진 감축량',f'주말 {shown(b)} · 일반 {shown(a)} kg/년',
                         f'{shown(b)} − {shown(a)}',b-a,difference,'kg/년'))
    return rows


def _observations(fields, work):
    rows = []
    if work['duct'] is not None:
        inside,outside = (fields[key] for key in ('duct_in','duct_out'))
        rows.append(_row('입력 덕트 농도 제거율', f'입구 {shown(inside)} · 출구 {shown(outside)} mg/m³ · 사용자 입력',
                         f'(1 − {shown(outside)} ÷ {shown(inside)}) × 100',100*(1-outside/inside),work['duct'],'%'))
    if work['street'] is not None:
        before,after = (fields[key] for key in ('street_base','street_after'))
        rows.append(_row('보행자 높이 농도 전후 차',f'시행 전 {shown(before)} · 후 {shown(after)} µg/m³ · 사용자 입력',
                         f'{shown(before)} − {shown(after)}',before-after,work['street'],'µg/m³'))
    if study := work['observed']:
        score = study['result']
        rates = [item['reported_device_concentration_reduction_pct'] for item in study['rows']]
        analyte = study['pollutant'].replace('PM25','PM2.5')
        rows.append(_row('공개 덕트 농도 제거율 평균',f"국내 연구 {score['selected_sites']}곳 · {len(rates)}쌍 · {analyte}",
                         f'발표 제거율 합 {shown(fsum(rates))}% ÷ {len(rates)}',fsum(rates)/len(rates),
                         score['mean_published_device_concentration_reduction_pct'],'%'))
    return rows


def _duct_mass(fields, work):
    rows = []
    mass = work['mass']
    if work['per_site'] is not None:
        per_site,sites = work['per_site'],work['sites']
        rows.append(_row('전체 연간 원육 조리량',f'{shown(per_site)} kg/곳·년 · {shown(sites)}곳',
                         f'{shown(per_site)} × {shown(sites)}',per_site*sites,mass,'kg/년'))
    for measurement in work['rows']:
        species,factor,inlet = SPECIES[measurement['id']],measurement['factor'],measurement['inlet']
        rows.append(_row(species+' 집진 전 덕트 질량 추정',
                         f'{work["meat"]} · 조리량 {shown(mass)}kg/년 · 국내 연구 {shown(factor)}g/kg',
                         f'{shown(mass)} × {shown(factor)} ÷ 1,000',mass*factor/1000,inlet,'kg/년'))
        if measurement['change'] is not None:
            old,new = (fields[key] for key in ('old_pct','new_pct'))
            rows.append(_row(species+' 덕트 감축 추정',f'집진 전 {shown(inlet)}kg/년 · 질량 제거 {shown(old)}→{shown(new)}%',
                             f'{shown(inlet)} × ({shown(new)}% − {shown(old)}%)',
                             inlet*(new-old)/100,measurement['change'],'kg/년'))
    return rows


def columns(result):
    doc, request = result['document'],result['adapter_request']
    work, fields = doc['trace'],request['fields']
    focus = doc['focus']
    rows = []
    if focus==DUCT_TAB and work.get('duct_reference'):
        rows = _duct_mass(fields,work['duct_reference'])
    elif focus=='조리시간과 감축' and work['effects']:
        rows = _effects(fields,work,doc['selection_change'])
    elif focus=='농도 근거':
        rows = _observations(fields,work)
        if fields.get('split_requested'):
            rows.extend(_budget(fields,work['cost']))
    elif focus=='지원 예산':
        rows = _budget(fields,work['cost'])
    if not rows:
        label = '감축량 계산 전 확인' if focus=='조리시간과 감축' else '수치 계산 보류'
        scope = fields.get('region_name', '검토 대상 확인 중')
        rows = [(EquationValue(label,scope),
                 EquationValue(label,request['pending'] or '확인된 계산 조건이 필요합니다.'),
                 EquationValue(label,'확인한 입력으로 계산을 이어갈 수 있습니다.'))]
    return tuple(list(column) for column in zip(*rows,strict=True))


def summary_columns(result, full):
    if result['document']['focus']!='지원 예산':
        return tuple(column[:5] for column in full)
    priorities = ('설치 가능 점포','예산상 편성 가능 점포','점포당 공공지원금','점포당 계획 지원액 · 균등 배분 가정',
                  '점포당 공고 최대 지원액','점포당 연간 필터비','지원점포 연간 필터비',
                  '점주 순설치 자부담','검토 재원 잔액','입력 덕트 농도 제거율','보행자 높이 농도 전후 차')
    ordering = {label:index for index,label in enumerate(priorities)}
    order = sorted(range(len(full[0])),key=lambda index:ordering.get(full[0][index].label,len(ordering)))
    return tuple([column[index] for index in order[:5]] for column in full)
