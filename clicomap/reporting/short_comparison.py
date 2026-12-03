"""First-screen trace for a short comparison of separately budgeted alternatives."""

from collections import Counter
from datetime import timedelta

from clicomap.planning.integrated_policy import annual_day_fraction, operating_dates

from .integrated_policy import STATUS, missing_emission_reason
from .worked_model import EquationValue, _matched, _n


def _choices(doc):
    return [row for row in doc['candidates'] if row['id'] != 'baseline']


def _mass(value):
    return '근거 필요' if value is None else f'{_n(value,6)}t'


def _gross(row):
    amount = row['gross_cost_million']
    return '비용 근거 필요' if amount is None else f'{_n(amount*100,4)}만원'


def overview(doc, species):
    return [dict(대안=row['name'], **{s+' 직접 감축': _mass(row['reductions'][s]) for s in species},
                 총지출=_gross(row), 예산=STATUS[row['budget_status']]) for row in _choices(doc)]


def comparison_summary(doc, species, excluded):
    request = doc['request']
    decisions=request.get('decision_species',[])
    gaps={(row['candidate_id'],row['pollutant']):missing_emission_reason(row) for row in doc['species_ledger']
          if row['pollutant'] in decisions and row['reduction_tonnes'] is None}
    lines = [f"{row['name']} · " + ' · '.join(
                f"{s} {gaps.get((row['id'],s),_mass(row['reductions'][s]))}" for s in species)
             for row in _choices(doc)]
    if any(c['status']=='unknown' and any((c['id'],s) in gaps for s in decisions) for c in _choices(doc)):
        lines.append('비교 기준 물질의 감축량이 확인될 때까지 추천을 보류합니다.')
    elif decisions and (best:=[row['name'] for row in _choices(doc) if row['id'] in doc['best_ids']]):
        criterion={'max_reduction':doc['primary_pollutant']+' 감축량 최대','min_cost':'순현재비용 최소',
                   'min_unit_cost':doc['primary_pollutant']+' 감축 1t당 순현재비용 최소'}[request['objective']]
        lines.append('추천 · '+', '.join(best)+' · '+criterion)
    if request['budget_million'] is not None:
        budget_lines = []
        for row in _choices(doc):
            budget_lines.append(f"{row['name']} {_gross(row)} ({STATUS[row['budget_status']]})")
        lines.append(f"공통 총지출 한도 {_n(request['budget_million']*100,4)}만원 · " + ' · '.join(budget_lines))
    if excluded:
        lines.append('비교에서 제외한 정책 · '+', '.join(excluded))
    lines.append('공개 연간 배출 재고와 입력한 활동·감축 가정의 직접 배출 계산입니다. 농도·건강 효과는 별도입니다.')
    return '\n\n'.join(lines)


def columns(doc, species):
    request = doc['request']
    budget = request['budget_million']
    inputs, equations, outputs = [], [], []
    specs = {row['id']:row for row in request['candidates']}
    ledger = {(row['candidate_id'],row['pollutant']): row for row in doc['species_ledger']}
    for candidate in _choices(doc):
        identifier, label = candidate['id'], candidate['name']
        spec = specs[identifier]
        dates = operating_dates(request,spec)
        share = annual_day_fraction(dates)
        counts = Counter(366 if day.is_leap_year else 365 for day in dates)
        fraction = ' + '.join(f'{count} ÷ {year_days}' for year_days,count in sorted(counts.items())) or '0'
        for pollutant in species:
            row = ledger[identifier,pollutant]
            effect = spec['effects'][pollutant]
            value = row['reduction_tonnes']
            name = f'{label} {pollutant}'
            method = row['method']
            stock = row['inventory_tpy']
            if value is None:
                if pollutant in request.get('decision_species',[]):
                    why=missing_emission_reason(row)
                    rate=effect.get('reduction_pct')
                    operands=f"CAPSS {request['base_year']}년 · {why} · 시행 {len(dates)}일"
                    if rate is not None:
                        operands+=f' · 적용 감축률 {_n(rate,6)}%'
                    expression=f"기준 배출 재고 × ({fraction}) × "+('순감축률' if rate is None else _n(rate,6))+' ÷ 100'
                    equation=EquationValue(name,expression+' · 대입 보류',why)
                else:
                    operands = '배출 재고 확인' if stock is None and method in ('rate','shared_activity') else '물질별 효과 근거 확인'
                    equation = EquationValue(name, '해당 입력을 확인하면 산정합니다.', '근거 필요')
            elif method in ('rate','shared_activity'):
                rate = effect['reduction_pct']
                operands = f"CAPSS {request['base_year']}년 {_n(stock,6)}t/년 · 적용 {_n(rate,6)}% · {len(dates)}일"
                expression = f'{_n(stock,6)} × ({fraction}) × {_n(rate,6)} ÷ 100'
                equation = _matched(name,expression,stock*share*rate/100,value,'t',6)
            elif method == 'unaffected':
                operands = '직접 배출 변화 0으로 지정'
                equation = _matched(name,'명시한 변화 0',0,value,'t',6)
            else:
                base, scenario = row['reference_tonnes'], row['scenario_tonnes']
                operands = f'기준 {_n(base,6)}t · 대안 {_n(scenario,6)}t'
                equation = _matched(name,f'{_n(base,6)} − {_n(scenario,6)}',base-scenario,value,'t',6)
            inputs.append(EquationValue(name, operands))
            equations.append(equation)
            outputs.append(EquationValue(name, equation.analysis_value))

        gross = candidate['gross_cost_million']
        if gross is not None:
            fixed, daily, days = spec['investment'], spec['operating'], spec['active_days']
            name = label+' 총지출'
            operands = f'초기 {_n(fixed*100,4)}만원 · 일당 {_n(daily*100,4)}만원 · {days}일'
            amount = _gross(candidate)
            if budget is not None:
                operands += f' · 총지출 한도 {_n(budget*100,4)}만원'
                amount += f" · {STATUS[candidate['budget_status']]}"
            timing = _matched(name, f'{_n(fixed*100,4)} + {_n(daily*100,4)} × {days}',
                              (fixed+daily*days)*100,gross*100,'만원',4)
            inputs.append(EquationValue(name, operands))
            equations.append(timing)
            outputs.append(EquationValue(name, amount))
    return inputs, equations, outputs


def calendar_rows(doc, rules):
    from clicomap.planning.integrated_policy import window
    from clicomap.planning.short_policy_schedules import resolve

    first,last=window(doc['request'])
    names={row['id']:row['name'] for row in _choices(doc)}
    schedules=resolve(first.isoformat(),doc['request']['days'],rules,names)
    rows=[]
    for key,schedule in schedules.items():
        active=set(schedule['active_dates'])
        for offset in range((last-first).days+1):
            current=first+timedelta(days=offset)
            value=current.isoformat()
            if value in active:
                status='시행'
            elif not schedule['start']<=value<=schedule['end']:
                status='개별 시행 기간 밖'
            elif current.weekday() not in schedule['weekdays']:
                status='요일 제외'
            else:
                status='지정 제외'
            rows.append(dict(정책=names[key],날짜=value,상태=status))
    return rows


def calendar_columns(doc, fields):
    from clicomap.planning.calendar_count import weekday_label
    from clicomap.planning.short_policy_schedules import FIELD,resolve

    plan=doc['request']
    from clicomap.planning.integrated_policy import window

    first,last=window(plan)
    names={row['id']:row['name'] for row in _choices(doc)}
    computed=resolve(plan['start'],plan['days'],fields[FIELD],names)
    rows={row['id']:row for row in plan['candidates']}
    given,steps,outputs=[],[],[]
    for key,item in computed.items():
        saved=rows[key]
        if saved['active_dates']!=item['active_dates']:
            raise ValueError('정책 일정과 배출·비용 원장이 다릅니다.')
        label=names[key]
        exclusions=', '.join(item['excluded_days']) or '없음'
        left=plan['days']-item['total']
        missing_week=item['total']-item['active']-sum(item['removed'])
        name=label+' 시행일수'
        formula=f"{plan['days']} − 기간 밖 {left} − 요일 제외 {missing_week} − 지정 제외 {sum(item['removed'])}"
        checked=_matched(name,formula,item['active'],saved['active_days'],'일',0)
        given.append(EquationValue(name,f"공통 {first}~{last}\n개별 {item['start']}~{item['end']} · {weekday_label(item['weekdays'])} · 제외 {exclusions}"))
        steps.append(EquationValue(name,checked.expression+' = '+checked.analysis_value))
        outputs.append(EquationValue(name,checked.analysis_value))
    focused=fields.get('joint_review_species','').split('|') if fields.get('joint_review_species') else []
    wanted=fields.get('assessment_return',{}).get('pollutants',[])
    decisions=plan.get('decision_species',[])
    ordered=[*decisions,*focused,*wanted] if decisions else [*wanted,*focused]
    species=list(dict.fromkeys(ordered)) or [doc['primary_pollutant']]
    values=columns(doc,species)
    for row in _choices(doc):
        if row['net_present_cost_million'] is None:
            continue
        item=rows[row['id']]
        fixed,daily,saved,count=(item['investment']*100,item['operating']*100,item['savings']*100,item['active_days'])
        name=row['name']+' 순비용'
        gross=row['net_present_cost_million']*100
        checked=_matched(name,f'{_n(fixed)} + {count} × ({_n(daily)} − {_n(saved)})',fixed+count*(daily-saved),gross,'만원',4)
        values[0].append(EquationValue(name,f'초기 {_n(fixed)}만원 · 일 운영비 {_n(daily)}만원 · 일 절감액 {_n(saved)}만원'))
        values[1].append(EquationValue(name,checked.expression+' = '+checked.analysis_value))
        values[2].append(EquationValue(name,checked.analysis_value))
    gaps=[f"{row['name']} {row['pollutant']}" for row in doc['species_ledger']
          if row['candidate_id'] in names and row['pollutant'] in plan.get('decision_species',[])
          and row['reduction_tonnes'] is None]
    order=list(dict.fromkeys([*gaps,*(name+suffix for suffix in (' 총지출',' 순비용',' '+species[0]) for name in names.values())]))
    for column in values:
        column.sort(key=lambda row:order.index(row.label) if row.label in order else len(order))
    return [*given,*values[0]],[*steps,*values[1]],[*outputs,*values[2]]
