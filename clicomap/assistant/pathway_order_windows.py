"""Resolve disjoint project-year support windows without changing operation."""

import re

from clicomap.planning.pathway_service import months

from .source_selection import select


YEAR = r'첫\s*해|둘째\s*해|셋째\s*해|마지막\s*해|\d{1,2}\s*년\s*차'
MONTH = re.compile(rf'(?P<year>{YEAR})\s*(?P<first>\d{{1,2}})\s*(?:월\s*)?'
                   r'(?:(?:[~∼–-]|부터)\s*(?P<last>\d{1,2})\s*)?월')
ONLY = re.compile(r'월(?:에)?\s*만\s*(?:신규\s*)?(?:지원|발주|설치|시공|구매|추가\s*도입)')
_INSTALLED = (r'(?:(?:앞서|이미|이전에|먼저)\s*(?:바꾼|설치(?:한|된)|교체(?:한|된)|준공(?:한|된))|기존)\s*'
              r'[^.,!?;\n]{0,28}?')
CONTINUES = re.compile(_INSTALLED + r'(?:(?:계속|그대로)\s*(?:운영|가동)|(?:운영|가동)(?:을|은|는)?\s*유지)')
STOPS = re.compile(_INSTALLED + r'(?:가동|운영)(?:을|은|는)?\s*(?:중단|정지|멈추|하지\s*않)')


class SupportPolicyQuestion(ValueError):
    def __init__(self, policies, *, operation):
        self.choices = [policy['name'] for policy in policies]
        prompt = '이미 준공한 시설의 가동을 유지할 정책을 골라 주세요.' if operation else '신규 지원 월을 바꿀 정책을 골라 주세요.'
        super().__init__(prompt)


def recognizes(text, previous=None):
    return bool(ONLY.search(text) and MONTH.search(text) or previous and (CONTINUES.search(text) or STOPS.search(text)))


def proposals(text, previous=None):
    found = []
    if (only:=list(ONLY.finditer(text))) and (markers:=list(MONTH.finditer(text))):
        endpoints={match.start()+1 for match in only}
        ends=[index for index, marker in enumerate(markers) if marker.end() in endpoints]
        if len(ends)!=1:
            raise ValueError('신규 지원만 할 연차와 월을 묶어 알려주세요. 예를 들어 첫해 10월과 마지막 해 1~2월만 지원입니다.')
        last=first=ends[0]
        while first and re.fullmatch(r'\s*(?:와|과|및|·|,|그리고)\s*',text[markers[first-1].end():markers[first].start()]):
            first-=1
        markers=markers[first:last+1]
        wholly = re.search(r'말고|아니라|취소|지원하지\s*않|설치하지\s*않', text)
        if wholly:
            raise ValueError('신규 발주를 허용할 최종 월만 먼저 알려주세요. 이전 월은 이번에 바꾸지 않았습니다.')
        periods = []
        for marker in markers:
            first = int(marker['first'])
            last = int(marker['last'] or first)
            if not 1 <= first <= last <= 12:
                raise ValueError('각 연차의 월 범위를 1월부터 12월 사이로 알려주세요.')
            year = re.sub(r'\s+', '', marker['year'])
            index = {'첫해': 1, '둘째해': 2, '셋째해': 3, '마지막해': 'last'}.get(year)
            if index is None:
                index = int(re.search(r'\d+', year)[0])
            if index==0:
                raise ValueError('지원 연차는 1년차부터 알려주세요.')
            periods.append(dict(year=index, first=first, last=last))
        found.append(dict(key='support_window', value=dict(periods=periods, quote=text), quote=text,
                          label='새 발주·지원이 가능한 연차별 월'))
    if found or previous:
        match = CONTINUES.search(text)
        if STOPS.search(text) or match and re.match(r'\s*(?:하지\s*않|중단|안\s*해)',text[match.end():]):
            raise ValueError('운영을 멈출 정책과 가동률을 0%로 둘 기간을 알려주세요.')
        if match:
            found.append(dict(key='support_keeps_operation', value=True, quote=match[0],
                              label='앞서 준공한 시설은 기존 가동 조건 유지'))
    return found


def verify(text, rows, config, *, prior_quote=None):
    if not (rows and config is not None):
        return None
    question = text
    if prior_quote:
        question = f'{prior_quote}\n{text}'
        rows = [dict(row,quote=prior_quote,scope_quote=text,basis_confirmation=True) for row in rows]
    selected = select(question, rows, '각 정책의 신규 지원·발주 가능 월과 기존 준공 시설의 가동 유지 조건을 구분하세요.', config)
    values = {row['key']: row['value'] for row in selected}
    return dict(message=text, interpreter='compatible_llm', ai_updates=values, applied_fields=values,
                proposals=[{**row, 'status':'accepted', 'reason':'신규 발주·기존 가동 범위를 원문과 대조'} for row in selected])


def _input_key(request, policy_id, condition):
    return f"pathway_support:{request['region']}:{request['start']}:{policy_id}:{condition}"


def input_values(request):
    from .pathway_year_targets import RESIZE

    windows = request['provenance'].get('support_windows',{})
    values = {_input_key(request,pid,condition):value for pid,entry in windows.items()
              for condition,value in (('months', ', '.join(entry['months']) or '지원 가능 월 없음'),
                                       ('operation', entry['keeps_operation']))}
    change=request['provenance'].get('support_horizon_change',{})
    recurring=request['provenance'].get(RESIZE,{})
    if request['months'] in (change.get('to_months'),recurring.get('to_months')):
        values[horizon_key(request,'months')] = request['months']
    if change.get('to_months')==request['months']:
        values[horizon_key(request,'basis')] = change['mode']
    return values


def horizon_key(request, field):
    return f"pathway_horizon:{request['region']}:{request['start']}:{request['months']}:{field}"


def resized_source_rows(request, quote):
    change = request['provenance']['support_horizon_change']
    rows = [dict(key=horizon_key(request,'months'),value=request['months'],label='새 평가기간 · 개월',quote=quote)]
    if change['mode']!='retain':
        label = '지원 월을 새 마지막 해에 적용' if change['mode']=='relative' else '평가기간 내 기존 지원 날짜 유지'
        rows.append(dict(key=horizon_key(request,'basis'),value=change['mode'],label=label,quote=quote))
    values = input_values(request)
    for policy in request['policies']:
        if (schedule:=change['schedules'].get(policy['id'])) and schedule['previous']!=schedule['current']:
            key = _input_key(request,policy['id'],'months')
            rows.append(dict(key=key,value=values[key],label=policy['name']+' 기간 조정 후 지원 가능 월',quote=quote))
    return rows


def _scoped_policies(request, text, *, operation, inherited=()):
    from .pathway_edits import named_policies

    policies = request['policies']
    recorded = request['provenance'].get('support_windows',{})
    eligible = [p for p in policies if p['id'] in recorded] if operation else policies
    if not eligible:
        raise ValueError('기존 시설의 가동을 유지할 정책과 그 정책의 신규 지원 가능 월을 먼저 알려주세요.')
    named = named_policies(text,request)
    if operation and any(p['id'] not in recorded for p in named):
        raise ValueError('신규 지원 가능 월이 지정된 정책을 골라 주세요. '+', '.join(p['name'] for p in eligible))
    if named:
        if len(named)>1 and re.search(r'또는|혹은|아니면',text):
            raise SupportPolicyQuestion(named,operation=operation)
        return named
    if re.search(r'(?:모든|두|전체)\s*정책|둘\s*다',text):
        return eligible
    if inherited:
        return inherited
    if len(eligible)==1:
        return eligible
    if not operation and len(recorded)==1:
        return [p for p in eligible if p['id'] in recorded]
    raise SupportPolicyQuestion(eligible,operation=operation)


def apply_edit(request, text, proposals):
    """Apply and collect the exact same policy-scoped inputs for Groq verification."""
    window = next((row['value'] for row in proposals if row['key']=='support_window'),None)
    operation = any(row['key']=='support_keeps_operation' for row in proposals)
    support_text = operation_text = text
    if window and operation:
        support_end = ONLY.search(text).end()
        continuation = CONTINUES.search(text)
        if support_end < continuation.start():
            support_text,operation_text = text[:support_end],text[support_end:]
        else:
            support_text,operation_text = text[continuation.end():],text[:continuation.end()]
    used, rows = [], []
    if window:
        used = _scoped_policies(request,support_text,operation=False)
        apply(request,window,policies=used)
        for policy in used:
            rows.append((_input_key(request,policy['id'],'months'),policy['name']+' 신규 지원 가능 월'))
    if operation:
        for policy in _scoped_policies(request,operation_text,operation=True,inherited=used):
            request['provenance']['support_windows'][policy['id']]['keeps_operation']=True
            rows.append((_input_key(request,policy['id'],'operation'),policy['name']+' 기존 준공 시설 가동 유지'))
    values = input_values(request)
    return [dict(key=key,value=values[key],quote=text,label=label) for key,label in rows]


def describe(window):
    return ' · '.join(f"{'마지막 해' if row['year']=='last' else str(row['year'])+'년차'} "
                      f"{row['first']}{'~'+str(row['last']) if row['last']!=row['first'] else ''}월" for row in window['periods'])


def _calendar_dates(periods, clock, *, clip=False):
    start_month = int(clock[0][5:])
    years = (len(clock)+11)//12
    dates = set()
    for row in periods:
        year = years if row['year']=='last' else row['year']
        first,last=(row[key] for key in ('first','last'))
        if (last-start_month)%12 < (first-start_month)%12:
            raise ValueError('지정한 월 범위가 평가 연차 경계를 넘습니다. 달의 연차를 나눠 알려주세요.')
        for month in range(first,last+1):
            slot = (year-1)*12+(month-start_month)%12
            if not 0 <= slot < len(clock):
                if clip:continue
                raise ValueError('지정한 지원 월이 평가 기간 밖에 있습니다. 평가 기간과 지원 월을 맞춰 주세요.')
            dates.add(clock[slot])
    return dates


def resize_options(request, count):
    """Preview both the absolute dates and the relative last-year rule."""
    clock = months(request['start'], count)
    options = {}
    frozen = set(clock[:request['frozen_months']])
    for policy in request['policies']:
        pid = policy['id']
        entry = request['provenance'].get('support_windows',{}).get(pid)
        if entry is None:
            continue
        original = set(entry['months'])
        fixed = original.intersection(clock)
        periods = entry.get('window',{}).get('periods',())
        last = [period for period in periods if period['year']=='last']
        last_year_rule = bool(last and entry.get('calendar_basis')!='fixed')
        relative = None
        blocked = ''
        if last_year_rule:
            try:
                moved = _calendar_dates(last,clock)
            except ValueError:
                blocked = '새 마지막 해에 지정한 지원 월이 없어요.'
            else:
                anchored = _calendar_dates([period for period in periods if period['year']!='last'],clock,clip=True)
                relative = ((anchored | moved) - frozen) | (original & frozen)
                if (moved & frozen) - original:
                    blocked = '옮길 월은 이미 확정된 과거에 속해요.'
                elif any(quantity and clock[index] not in relative
                         for index,quantity in enumerate(policy['orders'][:count]) if index>=request['frozen_months']):
                    blocked = '이동하면 기존에 지정한 발주 월이 지원 일정에서 빠져요.'
                if blocked:
                    relative = None
        options[pid] = dict(name=policy['name'],previous=sorted(original),fixed=sorted(fixed),
                            relative=sorted(relative) if relative is not None else None,
                            last_year_rule=last_year_rule,blocked=blocked)
    return options


def unmasked_series(request, policy, clock, field):
    entry = request['provenance'].get('support_windows',{}).get(policy['id'],{})
    if field=='capacity':
        series, baseline = policy['capacity'], entry.get('unrestricted_capacity',{})
    else:
        series = request['provenance']['derived_delivery_bounds'][policy['id']]['capacity_mask']
        baseline = entry.get('unrestricted_mask',{})
    opened = set(entry.get('months', ()))
    return [baseline.get(date,value) if index>=request['frozen_months'] and date not in opened else value
            for index,(date,value) in enumerate(zip(clock,series,strict=True))]


def apply_resize(request, options, mode):
    clock = months(request['start'],request['months'])
    metadata = request['provenance']['support_windows']
    for policy in request['policies']:
        pid = policy['id']
        if pid not in options:
            continue
        entry = metadata[pid]
        choice = options[pid]
        dates = choice['relative'] if mode=='relative' and choice['last_year_rule'] else choice['fixed']
        capacity = dict(zip(clock,policy['capacity'],strict=True))
        delivery = request['provenance'].get('derived_delivery_bounds',{}).get(pid)
        mask = dict(zip(clock,delivery['capacity_mask'],strict=True)) if delivery else {}
        _apply_dates(request,policy,set(dates),clock,capacity,mask)
        entry.update(months=dates,unrestricted_capacity=capacity,unrestricted_mask=mask)
        if mode=='fixed' and choice['last_year_rule']:
            entry['calendar_basis']='fixed'


def _apply_dates(request, policy, dates, clock, capacity, mask):
    delivery = request['provenance'].get('derived_delivery_bounds',{}).get(policy['id'])
    for index in range(request['frozen_months'],len(clock)):
        month = clock[index]
        allowed = month in dates
        if not allowed and (policy['orders'][index] or 0) > 0:
            raise ValueError(f"{policy['name']}의 {month}에 지정한 발주량이 있습니다. 지정한 발주 월을 포함하는 지원 일정을 골라 주세요.")
        policy['capacity'][index] = capacity[month] if allowed else 0
        if delivery:
            delivery['capacity_mask'][index] = mask[month] and allowed


def apply(request, window, *, continues=False, policies=None):
    from .pathway_edits import selected_policies

    clock = months(request['start'], request['months'])
    dates = _calendar_dates(window['periods'],clock)
    selected = policies if policies is not None else selected_policies(window['quote'], request)
    metadata = request['provenance'].setdefault('support_windows', {})
    for policy in selected:
        pid = policy['id']
        previous = metadata.get(pid, {})
        base = dict(zip(clock,unmasked_series(request,policy,clock,'capacity'),strict=True))
        delivery = request['provenance'].get('derived_delivery_bounds',{}).get(pid)
        baseline_mask = dict(zip(clock,unmasked_series(request,policy,clock,'mask'),strict=True)) if delivery else {}
        _apply_dates(request,policy,dates,clock,base,baseline_mask)
        metadata[pid] = dict(months=sorted(dates), unrestricted_capacity=base, unrestricted_mask=baseline_mask,
                             keeps_operation=continues or previous.get('keeps_operation',False), window=window)
        if change := request['provenance'].get('support_horizon_change'):
            change['schedules'].pop(pid,None)
    return request
