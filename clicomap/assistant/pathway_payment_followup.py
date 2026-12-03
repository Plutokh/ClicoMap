"""Resolve share amendments against the saved payment scopes named by the user."""

from dataclasses import dataclass
from decimal import Decimal
import re

from clicomap.planning.pathway_service import months

from . import pathway_existing_grants as grants
from . import pathway_payment_shares as ratios


FOCUS = 'conversation_payment_focus'
POINT = re.compile(rf'{ratios.NUMBER_START}(?P<sign>[+−-]?)\s*(?P<value>\d+(?:\.\d{{1,8}})?)'
                   r'\s*(?:%\s*[pP](?![A-Za-z0-9])|(?:퍼센트|%)\s*포인트)')
UP = re.compile(r'올려|올리|높여|높이|늘려|늘리|증가|증액|상향')
DOWN = re.compile(r'내려|내리|낮춰|낮추|줄여|줄이|감소|감액|하향')
EDIT = re.compile(r'바꿔|바꾸|변경|조정|수정|정정|맞춰|설정')
SUBJECT = re.compile(r'분담\s*(?:률|비율)|부담\s*(?:률|비율)|몫')
OTHER = re.compile(r'매칭|교부|가동률|참여율|감축률|감축\s*목표|효율|금리|발주|총\s*예산|수명|단가|이체|적격'
                   r'|지원\s*(?:률|율|비율)|정산')
PLURAL = re.compile(r'(?:(?:두|세|네|\d+개|모든|전체|각)\s*정책|(?:정책|사업|조건)\s*(?:둘\s*다|모두|전부|각각))')
POLICY_COUNT = re.compile(r'(?P<count>두|세|네|\d+\s*개)\s*정책')
PRIOR_GROUP = re.compile(r'(?<![가-힣])(?:위(?:의)?|앞서|방금|직전)(?![가-힣])')
COPY_RATE = re.compile(r'(?:같은|동일한|기존|직전|그)\s*(?:분담률|분담\s*비율|비율)'
                       r'|(?:분담률|분담\s*비율|비율)(?:은|는|을|를)?\s*그대로')
COPY_ACTION = re.compile(r'적용|반영|연장|복사|유지|이어|그대로\s*(?:해|써)')
MONTH_WORD = r'(?:(?:20\d{2}\s*년\s*)?\d{1,2}\s*월|20\d{2}-\d{2}(?!-\d))'
COPY_SOURCE = re.compile(rf'(?P<month>{MONTH_WORD})(?=\s*(?:의?\s*(?:기존\s*)?(?:분담률|비율)|을\s*기준|과\s*같은))')
COPY_OBJECT = re.compile(r'(?:분담률|분담\s*비율|비율)(?:을|를)')
NEXT_AFTER_SOURCE = re.compile(r'그\s*다음\s*달|한\s*달\s*더')
COPY_ALTERNATIVES = re.compile(r'또는|혹은|중\s*하나|말고|아니라|월이?나\s*\d')


@dataclass(frozen=True)
class SavedScope:
    entry: dict
    policies: list[str]
    components: list[str]
    indices: list[int]
    calendar: list[dict]
    quotes: dict[str, str]


@dataclass(frozen=True)
class Amendment:
    policies: list[str]
    components: list[str]
    indices: list[int]
    calendar: list[dict]
    scope_quotes: dict[str, str]
    shares: dict[str, float]
    evidence: dict[str, str]
    remaining_account: str | None
    change: dict


def recognizes(text, plan):
    from .pathway_payment_edits import PAYMENT_EDITS, _costs, _has_period, _policy_mentions

    if OTHER.search(text):
        return False
    if is_copy(text):
        return bool(plan.get('provenance', {}).get(PAYMENT_EDITS))
    if not ratios.has_unit(text) or not grants._accounts(text, plan)[1]:
        return False
    if not (UP.search(text) or DOWN.search(text) or EDIT.search(text)):
        return False
    if POINT.search(text):
        return True
    try:
        full_scope = bool(_costs(text) and _has_period(text) and _policy_mentions(text, plan['policies']))
    except ValueError:
        return False
    saved = bool(plan.get('provenance', {}).get(PAYMENT_EDITS))
    if full_scope and (not saved or ratios.has_remainder(text) or len(ratios.PERCENT.findall(text))>1):
        return False
    return bool(SUBJECT.search(text) or saved and EDIT.search(text) and not full_scope)


def is_copy(text):
    explicit_source=bool(COPY_SOURCE.search(text) and re.search(r'그대로|동일하게|똑같이|복사|연장',text))
    return bool((COPY_RATE.search(text) or explicit_source) and COPY_ACTION.search(text) and not ratios.has_unit(text))


def _selectors(plan, text, today, *, months_from=None, year_reply=None):
    from .pathway_payment_edits import _costs, _has_period, _policy_mentions

    pids = {pid for _, _, pid in _policy_mentions(text, plan['policies'])}
    costs = set(_costs(text))
    indices = None
    calendar = []
    time_words = text if months_from is None else months_from
    if _has_period(time_words):
        lookup = plan if months_from is None else dict(plan,frozen_months=0)
        year={'year':year_reply} if year_reply else {}
        indices, calendar = grants.select_months(lookup, time_words, year, today, payment=True)
    return pids, costs, indices, calendar


def _scope_options(plan, clause, replies, today, *, source_month=None, reference_words=None):
    from .pathway_payment_edits import COST_NAMES, PaymentQuestion, current

    records = list(current(plan).items())
    clock = months(plan['start'], plan['months'])
    month_positions={month:index for index,month in enumerate(clock)}
    names = {row['id']:row['name'] for row in plan['policies']}
    year_reply=replies.get('revision_scope_year')
    words=reference_words if reference_words is not None else clause
    try:
        pids, costs, indices, calendar = _selectors(plan, words, today, months_from=source_month,year_reply=year_reply)
    except grants.GrantQuestion as issue:
        slot='revision_scope_year' if issue.slot=='year' else 'wording'
        raise PaymentQuestion(str(issue), clause, slot, issue.choices[:-1]) from issue
    all_policies = bool(re.search(r'모든\s*정책|전체\s*정책',words) and not PRIOR_GROUP.search(words))
    plural = len(pids)>1 or bool(PLURAL.search(words))
    if all_policies:
        pids = set(names)
    if not (pids or costs or indices) or plural and not (pids or all_policies):
        focus = plan['provenance'].get(FOCUS) or []
        if focus:
            records = [row for row in records if row[0] in focus]

    def matches(entry, policy_ids, components, indices):
        saved_months=set(entry['months'])
        if plural:
            return ((not policy_ids or bool(policy_ids.intersection(entry['policies'])))
                    and (not components or bool(components.intersection(entry['components'])))
                    and (indices is None or any(clock[index] in saved_months for index in indices)))
        return (policy_ids <= set(entry['policies']) and components <= set(entry['components'])
                and (indices is None or {clock[i] for i in indices} <= saved_months))

    def label(entry):
        return ' · '.join((', '.join(names[pid] for pid in entry['policies']),
                           ', '.join(COST_NAMES[cost] for cost in entry['components']), ', '.join(entry['months'])))

    matched = [(key,entry) for key,entry in records if matches(entry,pids,costs,indices)]
    if source_month=='' and not plural:
        focus=set(plan['provenance'].get(FOCUS,()))
        matched=[(key,entry) for key,entry in matched if key in focus] or matched
    candidates = [entry for _,entry in matched]
    choices = [label(entry) for entry in candidates]
    narrowed = {}
    if year_reply:
        narrowed['year']=year_reply
    for reply_slot, role in (('policy','policy'),('component','component'),('month','month')):
        if scope_quote := replies.get(f'revision_scope:{reply_slot}'):
            try:
                selected_pids, selected_costs, selected_months, selected_calendar = _selectors(
                    plan, scope_quote, today, months_from=scope_quote if source_month is not None else None,year_reply=year_reply)
            except grants.GrantQuestion as issue:
                slot='revision_scope_year' if issue.slot=='year' else 'revision_scope'
                raise PaymentQuestion(str(issue), clause, slot, choices) from issue
            if role=='policy' and selected_pids:
                if pids and not selected_pids<=pids:
                    raise PaymentQuestion('이전 질문에 지정한 정책 범위 안에서 선택해 주세요.', clause, 'revision_scope', choices)
                pids=selected_pids
            if role=='component' and selected_costs:
                if costs and not selected_costs<=costs:
                    raise PaymentQuestion('이전 질문에 지정한 비용 항목 안에서 선택해 주세요.', clause, 'revision_scope', choices)
                costs=selected_costs
            if role=='month' and selected_months is not None:
                if indices is not None and not set(selected_months)<=set(indices):
                    raise PaymentQuestion('이전 질문에 지정한 지급 월 안에서 선택해 주세요.', clause, 'revision_scope', choices)
                indices,calendar=selected_months,selected_calendar
            narrowed[role]=scope_quote
    candidates = [entry for entry in candidates if matches(entry, pids, costs, indices)]
    if not plural and (quote := replies.get('revision_scope:choice')):
        numbered = re.fullmatch(r'(\d+)\s*번?(?:으로|로)?', quote.strip().rstrip('.!?'))
        if numbered and 1 <= int(numbered[1]) <= len(candidates):
            candidates = [candidates[int(numbered[1])-1]]
            narrowed.update({role:quote for role in ('policy','component','month') if role not in narrowed})
        elif len(candidates)>1:
            raise PaymentQuestion('표시한 기존 지급 조건 중에서 선택해 주세요.', clause, 'revision_scope',
                                  [label(entry) for entry in candidates])
    if plural:
        selected_months=set(indices) if indices is not None else None
        covered=set()
        for entry in candidates:
            policies={pid for pid in entry['policies'] if not pids or pid in pids}
            components=costs.intersection(entry['components']) if costs else {None}
            active={month_positions[month] for month in entry['months']}
            periods=selected_months.intersection(active) if selected_months is not None else {None}
            covered.update((pid,cost,index) for pid in policies for cost in components for index in periods)
        available={pid for pid,_,_ in covered}
        expected=pids or available
        required={(pid,cost,index) for pid in expected for cost in costs or (None,) for index in indices or (None,)}
        count=POLICY_COUNT.search(words)
        fixed_count={'두':2,'세':3,'네':4}
        requested_count=(fixed_count[count['count']] if count['count'] in fixed_count
                         else int(count['count'].split('개')[0])) if count else None
        if (not covered or requested_count is not None and len(available)!=requested_count or not required<=covered):
            raise PaymentQuestion('모든 요청 대상의 기존 분담 조건을 확인할 수 없어요. 적용할 정책·비용·월을 확인해 주세요.',
                                  clause, 'wording')
    elif len(candidates) != 1:
        message = ('어느 기존 지급 조건의 분담률을 바꿀까요? 정책·비용·월 중 하나를 지정해 주세요.' if choices
                   else '해당 조건의 기존 지급 분담을 찾지 못했어요. 정책·비용·월과 적용할 분담률을 알려주세요.')
        raise PaymentQuestion(message, clause, 'revision_scope' if choices else 'wording',
                              [label(entry) for entry in candidates] or choices)
    return [SavedScope(
        entry,
        [pid for pid in entry['policies'] if not pids or pid in pids],
        [cost for cost in entry['components'] if not costs or cost in costs],
        [month_positions[month] for month in entry['months'] if indices is None or month_positions[month] in indices],
        calendar if indices is not None else entry['calendar'],
        narrowed,
    ) for entry in candidates]


def resolve(plan, clause, replies, today):
    from .pathway_payment_edits import PaymentQuestion

    if is_copy(clause):
        return _copy(plan,clause,replies,today)

    point = list(POINT.finditer(clause))
    increase, decrease = bool(UP.search(clause)), bool(DOWN.search(clause))
    relative = bool(point)
    if increase and decrease or len(point) > 1 or not relative and (increase or decrease) and not re.search(r'%\s*(?:으로|로)|퍼센트\s*(?:으로|로)', clause):
        raise PaymentQuestion('증감은 %p로, 새 분담률은 “70%로”처럼 알려주세요.', clause, 'wording')
    if relative:
        match = point[0]
        sign = match['sign']
        if (sign == '+' and decrease or sign in ('-', '−') and increase or not (sign or increase or decrease)):
            raise PaymentQuestion('분담률을 몇 %p 올릴지 또는 내릴지 알려주세요.', clause, 'wording')
        direction = -1 if sign in ('-', '−') or decrease else 1
        delta = direction * Decimal(match['value'])
        # Use the same account-binding grammar for a point change. Keep the original unit in the evidence.
        payment_words = clause[:match.start()] + ' ' + match['value'] + '%' + clause[match.end():]
    else:
        delta = None
        payment_words = clause
    try:
        pairs = ratios.parse(payment_words, plan)
    except ValueError as issue:
        raise PaymentQuestion(str(issue), clause, 'wording') from issue
    requested = {fid:value for fid, (value, _) in pairs.items() if value is not None}
    if not requested or relative and len(requested) != 1:
        raise PaymentQuestion('어느 계정의 분담률을 얼마로 바꿀지 알려주세요.', clause, 'wording')
    selected=_scope_options(plan,clause,replies,today)
    return [_change(plan,clause,replies,scope,requested,delta,pairs,position if len(selected)>1 else None)
            for position,scope in enumerate(selected,1)]


def _change(plan,clause,replies,scope,requested,delta,pairs,position):
    from .pathway_payment_edits import COST_NAMES, PaymentQuestion, _account_reply, entry_shares

    previous=scope.entry
    requested=requested.copy()
    relative=delta is not None
    slot=f'revision_remaining:{position}' if position else 'revision_remaining'
    names={row['id']:row['name'] for row in plan['policies']}
    title=' · '.join((', '.join(names[pid] for pid in scope.policies), ', '.join(COST_NAMES[c] for c in scope.components)))
    lead=f'{title}에서 ' if position else ''
    before = {fid: Decimal(str(value)) * 100 for fid, value in entry_shares(previous).items()}
    change = dict(before=entry_shares(previous), accounts=list(requested))
    if relative:
        fid = next(iter(requested))
        if fid not in before:
            raise PaymentQuestion(lead+'해당 계정의 기존 분담률을 확인할 수 없어요. 새 최종 비율을 알려주세요.', clause, 'wording')
        requested[fid] = before[fid] + delta
        change['delta_points'] = float(delta)
    if any(not 0 <= value <= 100 for value in requested.values()):
        raise PaymentQuestion(lead+'변경 후 분담률이 0%부터 100% 사이가 되도록 값을 알려주세요.', clause, 'wording')

    stated_remaining = next((fid for fid, (value, _) in pairs.items() if value is None), None)
    remaining = stated_remaining or previous.get('remaining_share_account')
    if quote := replies.get(slot):
        selected = _account_reply(quote, plan)
        if selected:
            remaining = selected[0]['id']
    if sum(requested.values()) == 100 and not (stated_remaining or replies.get(slot)) and not relative:
        full = requested
        remaining = None
    else:
        if not remaining or remaining in requested:
            choices = [row['name'] for row in plan['funds'] if row['id'] not in requested]
            raise PaymentQuestion(lead+'바꾼 비율을 기준으로 남은 몫은 어느 계정에서 부담할까요?', clause, slot, choices)
        full = {**before, **requested}
        residual = Decimal(100) - sum(value for fid, value in full.items() if fid != remaining)
        if residual < 0:
            raise PaymentQuestion(lead+'고정 비율의 합계가 100%를 넘어요. 최종 분담률을 다시 알려주세요.', clause, 'wording')
        full[remaining] = residual
    shares = {fid:float(value/100) for fid,value in full.items()}
    evidence = {f'ratio|{fid}':clause for fid in shares}
    if remaining and replies.get(slot):
        evidence[f'ratio|{remaining}'] = replies[slot]
    return Amendment(scope.policies,scope.components,scope.indices,scope.calendar,scope.quotes,shares,evidence,remaining,change)


def _copy(plan,clause,replies,today):
    from .pathway_payment_edits import COST_NAMES, PaymentQuestion, _costs, _has_period, _policy_mentions, entry_shares

    if COPY_ALTERNATIVES.search(clause):
        raise PaymentQuestion('기존 비율을 가져올 월과 새로 적용할 월을 하나씩 지정해 주세요.',clause,'wording')
    source=COPY_SOURCE.search(clause)
    target_words=clause if not source else clause[:source.start()]+clause[source.end():]
    reference_words=None
    reference_month=source['month'] if source else ''
    new_policies=[]
    new_components=[]
    if boundary:=COPY_OBJECT.search(clause) or source:
        before,after=clause[:boundary.start()],clause[boundary.end():]
        source_policies={pid for _,_,pid in _policy_mentions(before,plan['policies'])}
        target_policies=list(dict.fromkeys(pid for _,_,pid in _policy_mentions(after,plan['policies'])))
        source_costs,target_costs=_costs(before),_costs(after)
        crosses_policy=source_policies and target_policies and bool(set(target_policies)-source_policies)
        crosses_cost=source_costs and target_costs and bool(set(target_costs)-set(source_costs))
        if re.search(r'(?:다른|새|신규)\s*(?:정책|사업)',after) and not target_policies:
            raise PaymentQuestion('분담률을 적용할 새 정책과 비용 항목을 알려주세요.',clause,'wording')
        if crosses_policy or crosses_cost:
            target_costs=target_costs or _costs(replies.get('copy_target_cost',''))
            if not target_costs:
                raise PaymentQuestion('새 정책에서 분담률을 적용할 비용 항목을 알려주세요.',clause,'copy_target_cost',
                                      list(COST_NAMES.values()))
            reference_words,target_words=before,after
            reference_month=before
            new_policies,new_components=target_policies,target_costs
    chosen=_scope_options(plan,clause,replies,today,source_month=reference_month,
                          reference_words=reference_words)
    if reference_words is not None and len(chosen)!=1:
        raise PaymentQuestion('어느 한 지급 조건의 비율을 새 정책·비용에 적용할지 지정해 주세요.',clause,'wording')
    target_reply=replies.get('extension_month')
    from_previous=not target_reply and NEXT_AFTER_SOURCE.search(target_words)
    if not (target_reply or from_previous or _has_period(target_words)):
        raise PaymentQuestion('같은 분담률을 적용할 월을 알려주세요.',clause,'extension_month')
    clock=months(plan['start'],plan['months'])
    amended=[]
    for scope in chosen:
        policies,components=new_policies or scope.policies,new_components or scope.components
        quotes={key:value for key,value in scope.quotes.items() if key not in ('month','year')}
        if reference_words is not None:
            for role in ('policy','component'):
                if quote:=quotes.pop(role,None):
                    quotes[f'source_{role}']=quote
        if target_cost_quote:=replies.get('copy_target_cost'):
            quotes['component']=target_cost_quote
        if source_quote:=scope.quotes.get('month'):
            quotes['source_month']=source_quote
        if source_year:=scope.quotes.get('year'):
            quotes['source_year']=source_year
        if from_previous:
            after=max(scope.indices)+1
            if after>=len(clock) or after<plan['frozen_months']:
                raise PaymentQuestion('다음 월이 변경 가능한 계획 기간에 없어요. 적용할 월을 확인해 주세요.',clause,'extension_month')
            target,calendar=[after], []
        else:
            time_replies={name:replies[f'extension_{name}'] for name in ('month','year','month_of_year') if f'extension_{name}' in replies}
            try:
                target,calendar=grants.select_months(plan,target_reply or target_words,time_replies,today,payment=True)
            except grants.GrantQuestion as issue:
                slot=f'extension_{issue.slot}' if issue.slot in ('month','year','month_of_year') else 'extension_month'
                raise PaymentQuestion(str(issue),clause,slot) from issue
            if target_reply:
                quotes['month']=target_reply
            if year_reply:=replies.get('extension_year'):
                quotes['year']=year_reply
            if month_reply:=replies.get('extension_month_of_year'):
                quotes['month_of_year']=month_reply
        if policies==scope.policies and components==scope.components:
            target=[index for index in target if index not in scope.indices]
        if not target:
            raise PaymentQuestion('입력한 월에는 이미 같은 분담률이 지정돼 있어요. 추가할 다른 월을 알려주세요.',clause,'extension_month')
        shares=entry_shares(scope.entry)
        change=dict(copy_from=[clock[index] for index in scope.indices])
        if reference_words is not None:
            named={row['id']:row['name'] for row in plan['policies']}
            change['copy_policy']=', '.join(named[pid] for pid in scope.policies)
            change['copy_cost']=', '.join(COST_NAMES[cost] for cost in scope.components)
        evidence={f'ratio|{fid}':clause for fid in shares}
        amended.append(Amendment(policies,components,target,calendar,quotes,shares,evidence,
                                  scope.entry.get('remaining_share_account'),change))
    return amended
