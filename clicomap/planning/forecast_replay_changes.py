"""Match already-calculated PM replay alternatives without changing the schedule."""
AXES = {
    'payment': ('지급 일정','지정 지급','시작일 전액','upfront_','calendar_profile'),
    'calendar': ('운영일','지정 운영일','운영일 제한 해제','open_','release_profile'),
    'combined': ('지급 일정과 운영일','지정안','두 조건 변경안','combined_',None),
}


def scenario_key(row):
    return row['model'],row['rule'],row.get('plan_id')


def pairs(replay, axis):
    """Only compare the counterpart made by changing this axis for this plan."""
    _,_,_,prefix,fixed = AXES[axis]
    scenarios = {scenario_key(row):row for row in replay['scenarios']}
    choices = []
    for (model,rule,plan),alternative in scenarios.items():
        if plan and plan.startswith(prefix):
            base = scenarios.get((model,rule,plan[len(prefix):]))
            profiles = {
                'release_profile':('dated','upfront'),
                'calendar_profile':('specified','open'),
            }
            if (base is not None and (fixed is None or base.get(fixed)==alternative.get(fixed))
                    and all((base.get(profile),alternative.get(profile))==expected
                            for profile,expected in profiles.items() if profile!=fixed)):
                choices.append((base,alternative))
    return choices


def combined_against(replay, reference):
    """Match a calculated combined plan to the same plan's single change."""
    joint = pairs(replay,'combined')
    if reference=='specified':
        return joint
    if reference not in ('payment','calendar'):
        return []
    singles = {scenario_key(base):alternate for base,alternate in pairs(replay,reference)}
    return [(singles[key],combined) for base,combined in joint if (key:=scenario_key(base)) in singles]


def paired_changes(replay, pair):
    """Compare the same calendar and forecast for both frozen scenarios."""
    base,alternative = pair
    keys = tuple(scenario_key(row) for row in pair)
    rows = ({},{})
    for row in replay['daily']:
        key = scenario_key(row)
        if key not in keys:
            continue
        selected = rows[keys.index(key)]
        if row['date'] in selected:
            raise ValueError('비교 시행안에 날짜가 중복됐습니다.')
        selected[row['date']] = row
    if rows[0].keys()!=rows[1].keys() or len(rows[0])!=base['days'] or len(rows[1])!=alternative['days']:
        raise ValueError('두 시행안의 날짜 기록이 일치하지 않습니다.')
    dates = []
    for day in sorted(rows[0]):
        first,second = rows[0][day],rows[1][day]
        if any(first[field]!=second[field] for field in ('observed','observed_event','forecast','latest_observation_date')):
            raise ValueError('두 시행안의 관측·예보 기록이 일치하지 않습니다.')
        responses = tuple(tuple(sorted(action for action,status in item['actions'].items() if status=='responded'))
                          for item in (first,second))
        if responses[0]==responses[1]:
            continue
        change = 'gained' if not first['responded'] else 'lost' if not second['responded'] else 'actions'
        dates.append(dict(date=day, observed=first['observed'], event=first['observed_event'],
            change=change, responses=responses, reasons=(first['reason'],second['reason']),
            budget_before=tuple(item['remaining_krw']+item['spent_krw'] for item in (first,second))))
    gained,lost,_ = event_delta(dates)
    if gained-lost!=alternative['events_served']-base['events_served']:
        raise ValueError('날짜별 대응과 비교 요약의 일수가 일치하지 않습니다.')
    return dates


def event_delta(dates):
    return tuple(sum(row['event'] and row['change']==change for row in dates) for change in ('gained','lost','actions'))


def budget_loss_note(dates):
    losses = [row for row in dates if row['event'] and row['change']=='lost' and row['reasons'][1]=='budget']
    if not losses:
        return ''
    detail = f'예산 부족으로 빠진 기준일 {len(losses)}일.'
    example = next((row for row in losses if row['budget_before'][1]<row['budget_before'][0]),None)
    if example:
        a,b = example['budget_before']
        detail += f' {example["date"]} 집행 전 남은 총예산 {a:,}원 → {b:,}원.'
    return detail
