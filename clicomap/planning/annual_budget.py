"""Evaluate a one-year policy portfolio with distinct investment and operating limits."""

from math import fsum, isfinite, ulp

from .policy_pathways import SPECIES, _cohort, months
from .portfolio_optimizer import solve


HORIZON = 12
CASES = {'reference': '기준 일정', 'held': '지연 후 기존 조합', 'delayed': '지연 후 재배분'}
SCOPES = {'local': '시비 부담', 'public': '전체 공공 부담', 'project': '총사업비'}
OPERATING = {'first': '첫해 실제 운영비', 'full': '정상 가동 12개월 운영비'}
SECTORS = {'car': '차량', 'laundry': '세탁소', 'factory': '공장'}
LABELS = {
    'capex_limit': '초기비 예산', 'opex_limit': '연간 운영비 한도', 'scope': '비용 부담 범위',
    'basis': '운영비 한도 기준', 'start': '평가 시작월', 'priority': '우선 감축 물질',
    'capacity': '실행 상한', 'capex': '단위당 초기비', 'opex': '단위당 12개월 운영비',
    'commission': '가동 시작', 'lag': '가동 후 효과 지연', 'delay': '가동 개시 추가 지연',
    'region_name': '평가 지역', 'intent': '우선 확인 항목', 'clear_delays': '지연 가정 해제',
    'start_all': '모든 후보 가동 시작', 'delay_count': '지연 대상 공장 수', 'split_context': '설치비·운영비 분리',
}
REFERENCE = {
    'capex': '초기비 한도만 완화',
    'opex': '운영비 한도만 완화',
    'schedule': '기준 일정으로 복귀',
    'joint_cost': '두 비용 한도 동시 완화',
}


def label(key):
    if key.startswith('candidate:'):
        _, sector, name, item = key.split(':')
        detail = LABELS.get(item, item.removeprefix('effect_')+' 연간 직접 감축')
        if item.startswith('source_'):
            detail = LABELS.get(item.removeprefix('source_'), '감축량')+' 근거'
        return f'{SECTORS[sector]} {name} · {detail}'
    if key.startswith('target:'):
        return key.split(':')[1]+' 첫해 감축 목표'
    return LABELS.get(key, key)


def candidates(fields):
    rows = {}
    for key, value in sorted(fields.items()):
        if key.startswith('candidate:'):
            _, sector, name, slot = key.split(':')
            rows.setdefault(sector+':'+name, dict(id=sector+':'+name, sector=sector, name=name))[slot] = value
    return list(rows.values())


def update(previous, changes):
    before = dict(previous)
    if 'intent' not in changes and ('priority' in changes or any(key.startswith('target:') for key in changes)):
        before.pop('intent', None)
    if changes.get('clear_delays'):
        before = {key: value for key, value in before.items() if not key.endswith(':delay')}
        before.pop('delay_count', None)
        before.pop('intent', None)
    if 'start_all' in changes:
        before = {key: value for key, value in before.items() if not key.endswith(':commission')}
    if 'scope' in changes and previous.get('scope') not in (None, changes['scope']):
        before = {key: value for key, value in before.items()
                  if key not in ('capex_limit','opex_limit') and not key.endswith((':capex',':opex',':source_capex',':source_opex'))}
    for key, value in changes.items():
        if key.startswith('candidate:') and before.get(key) != value:
            prefix, leaf = key.rsplit(':', 1)
            source = prefix+':source_'+('effect' if leaf.startswith('effect_') else leaf)
            if source not in changes and (leaf in ('capex','opex') or leaf.startswith('effect_')):
                before.pop(source, None)
    return {**before, **{key: value for key, value in changes.items() if key!='clear_delays'}}


def _valid(value, lo, hi, integer=False):
    return type(value) in (int, float) and isfinite(value) and lo <= value <= hi and (not integer or int(value)==value)


def _validate(fields, rows):
    if len(rows) > 12:
        raise ValueError('한 번에 사업 후보를 12개까지 비교할 수 있습니다.')
    bounds = {
        'capex_limit': (0, 10**11, True), 'opex_limit': (0, 10**11, True),
        'capex': (0, 10**10, True), 'opex': (0, 10**10, True), 'capacity': (1, 1000, True),
        'commission': (1, 37, True), 'start_all': (1, 37, True), 'lag': (0, 36, True), 'delay': (0, 36, True),
        'delay_count': (1, 12, True),
    }
    for key, value in fields.items():
        leaf = key.rsplit(':', 1)[-1]
        if leaf in bounds and not _valid(value, *bounds[leaf]):
            raise ValueError(label(key)+'의 값과 단위를 확인해 주세요.')
        if key.startswith('target:') and (leaf not in SPECIES or not _valid(value, 0, 1e9)):
            raise ValueError('첫해 감축 목표는 해당 물질의 0 이상 kg 값으로 알려주세요.')
        if leaf.startswith('effect_') and (leaf.removeprefix('effect_') not in SPECIES or not _valid(value, -1e8, 1e8)):
            raise ValueError(label(key)+' 값을 확인해 주세요.')
    if fields.get('scope') not in (None, *SCOPES) or fields.get('basis') not in (None, *OPERATING):
        raise ValueError('비용 부담 범위와 연간 운영비의 적용 기준을 확인해 주세요.')
    if fields.get('priority') not in (None, *SPECIES):
        raise ValueError('어떤 물질의 직접 감축량을 최우선으로 비교할까요?')
    if 'start' in fields:
        if not isinstance(fields['start'], str) or len(fields['start'])!=7 or not 2000<=int(fields['start'][:4])<=2100 or not 1<=int(fields['start'][5:])<=12:
            raise ValueError('평가 시작을 YYYY년 M월로 알려주세요.')


def _schedule(row, fields, clock, delayed):
    commission = int(row.get('commission', fields.get('start_all', 1))) - 1 + (int(row.get('delay', 0)) if delayed else 0)
    lag = int(row.get('lag', 0))
    annual = {s: row['effect_'+s] for s in SPECIES if 'effect_'+s in row}
    policy = dict(lead_months=commission, life_months=HORIZON, lag_months=lag, ramp_months=0, decay_annual=0.,
                  capex_krw=[row['capex']]*HORIZON, opex_krw=[row['opex']/HORIZON]*HORIZON, duty=[1.]*HORIZON,
                  seasonal_weights=[1/HORIZON]*HORIZON, effects_annual_kg={'input': annual})
    _, _, matrix, _ = _cohort(policy, 0, HORIZON, clock, ['input'])
    monthly = {s: matrix[0, SPECIES.index(s)].tolist() for s in annual}
    active = max(0, HORIZON-commission)
    effect_months = max(0, active-lag)
    return dict(id=row['id'], capacity=int(row['capacity']), commission=commission+1, active=active,
                effect_months=effect_months, lag=lag, capex=int(row['capex']), annual_opex=int(row['opex']),
                actual12=int(row['opex'])*active, cap12=int(row['opex'])*(HORIZON if fields['basis']=='full' else active),
                annual_effect=annual, monthly=monthly, effect={s: fsum(seq) for s, seq in monthly.items()})


def _choose(schedule, fields, target, primary, *, skip=(), optimize='cash', prefer_max=False):
    needed = set(target) | {primary}
    actions = []
    for row in schedule:
        price = row['capex']*HORIZON+row['actual12']
        if optimize=='capex':
            price=row['capex']
        elif optimize=='opex':
            price=row['cap12']
        actions.append(dict(id=row['id'], capacity=row['capacity'], public_cost_krw=price,
                            effects_kg={'input': {**dict.fromkeys(needed), **row['effect']}}))
    pools = {
        'capex': (int(fields['capex_limit']), {row['id']: row['capex'] for row in schedule}),
        'opex': (int(fields['opex_limit'])*HORIZON, {row['id']: row['cap12'] for row in schedule}),
    }
    max_objective = sum(a['capacity']*a['public_cost_krw'] for a in actions)
    return solve(actions, ['input'], budget_krw=max_objective, primary=primary, minimum_kg=target, minimize_cost=bool(target) and not prefer_max,
                 resource_caps={key: rule for key, rule in pools.items() if key not in skip}, allow_free=True)


def _plan(schedule, quantities, fields, target, considered):
    chosen = [(row, q) for row, q in zip(schedule, quantities, strict=True) if q]
    annual = {}
    for s in considered:
        if any(s not in row['effect'] for row, _ in chosen):
            continue
        annual[s] = [fsum(q*row['monthly'][s][idx] for row, q in chosen) for idx in range(HORIZON)]
    totals = {s: fsum(seq) for s, seq in annual.items()}
    capex = sum(q*row['capex'] for row, q in chosen)
    actual12 = sum(q*row['actual12'] for row, q in chosen)
    cap12 = sum(q*row['cap12'] for row, q in chosen)
    return dict(selected={row['id']: q for row, q in chosen}, capex=capex, actual12=actual12, cap12=cap12,
                capex_ok=capex<=fields['capex_limit'], opex_ok=cap12<=fields['opex_limit']*HORIZON,
                totals=totals, monthly=annual, pass_targets={s: s in totals and totals[s]>=goal-64*ulp(goal)
                                                           for s, goal in target.items()})


def _evaluate(schedule, fields, targets, primary, considered):
    desired = _choose(schedule, fields, targets, primary, prefer_max='priority' in fields)
    if desired['feasible']:
        return dict(reached=bool(targets), chosen=_plan(schedule, desired['quantities'], fields, targets, considered),
                    excluded=desired['excluded'])
    manual = _choose(schedule, fields, {}, primary)
    return dict(reached=False, chosen=_plan(schedule, manual['quantities'], fields, targets, considered),
                excluded=desired['excluded'])


def _diagnose(current, baseline, fields, targets, primary, considered, reference):
    rows = {}
    for key, omitted in (('capex', ('capex',)), ('opex', ('opex',))):
        solved = _choose(current, fields, targets, primary, skip=omitted, optimize=key)
        rows[key] = _plan(current, solved['quantities'], fields, targets, considered) if solved['feasible'] else None
    if not rows['capex'] and not rows['opex']:
        jointly = _choose(current, fields, targets, primary, skip=('capex','opex'))
        rows['joint_cost'] = _plan(current, jointly['quantities'], fields, targets, considered) if jointly['feasible'] else None
    if baseline is not current:
        rows['schedule'] = reference['chosen'] if reference['reached'] else None
    return rows


def assess(fields):
    rows = candidates(fields)
    _validate(fields, rows)
    targets = {s: fields['target:'+s] for s in SPECIES if 'target:'+s in fields}
    primary = fields.get('priority') or next(iter(targets), None)
    considered = [s for s in SPECIES if s in targets or s==primary or any('effect_'+s in row for row in rows)]
    questions = []
    required = ('region_name','scope','capex_limit','opex_limit','start')
    missing = [LABELS[key] for key in required if key not in fields]
    if missing:
        questions.append('먼저 '+', '.join(missing)+'을 알려주세요. 예: 시비 기준, 초기비 예산 3억원, 연간 운영비 한도 8천만원, 평가 시작 2027년 1월.')
    if 'basis' not in fields:
        questions.append('운영비 1년 한도는 첫해 실제 운영비에 적용할까요, 정상 가동 12개월 운영비에 적용할까요?')
    if primary is None:
        questions.append('첫해 최소 감축 목표 또는 최대화할 직접 감축 물질을 알려주세요. 예: 첫해 NOx 목표 1.5톤.')
    if not rows:
        questions.append('후보별 수량·초기비·연간 운영비·가동 시작·연간 직접 감축량을 알려주세요. 예: 공장 A: 최대 1곳, 초기비 1억원, 연간 운영비 2천만원, 가동 시작 2개월차, 연간 NOx 감축 1톤.')
    missing_rows = []
    for row in rows:
        missing_data = [LABELS[key] for key in ('capacity','capex','opex') if key not in row]
        if 'commission' not in row and 'start_all' not in fields:
            missing_data.append(LABELS['commission'])
        if not any('effect_'+s in row for s in SPECIES):
            missing_data.append('연간 직접 감축량(물질별)')
        if missing_data:
            missing_rows.append(SECTORS[row['sector']]+' '+row['name']+' · '+', '.join(missing_data))
    if missing_rows:
        questions.append('후보별 추가 확인 · '+' / '.join(missing_rows))
    work = dict(rows=rows, questions=questions, targets=targets, primary=primary, plans={}, schedules={}, diagnosis={},
                clock=[], case='reference')
    if questions:
        return work
    clock = months(fields['start'], HORIZON)
    reference = [_schedule(row, fields, clock, False) for row in rows]
    ref = _evaluate(reference, fields, targets, primary, considered)
    plans, schedules = {'reference': ref}, {'reference': reference}
    case, current = 'reference', reference
    actual_delayed = sum(row.get('delay', 0)>0 for row in rows if row['sector']=='factory')
    if fields.get('delay_count', 0)>actual_delayed:
        work['questions'].append('지연된 공장 후보와 시점을 모두 알려주세요. 예: 공장 A와 공장 B를 각각 5개월 지연.')
    elif any(row.get('delay', 0) for row in rows):
        case = 'delayed'
        current = [_schedule(row, fields, clock, True) for row in rows]
        keep = [ref['chosen']['selected'].get(row['id'], 0) for row in current]
        held = _plan(current, keep, fields, targets, considered)
        reached = bool(targets) and all(held['pass_targets'].values()) and held['capex_ok'] and held['opex_ok']
        plans['held'] = dict(reached=reached, chosen=held, excluded=[])
        plans[case] = _evaluate(current, fields, targets, primary, considered)
        schedules[case] = current
    diagnosis = {}
    if targets and not plans[case]['reached'] and fields.get('intent')=='diagnosis':
        diagnosis = _diagnose(current, reference, fields, targets, primary, considered, ref)
    return dict(work, plans=plans, schedules=schedules, clock=clock, diagnosis=diagnosis, case=case)
