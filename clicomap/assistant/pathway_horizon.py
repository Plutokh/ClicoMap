"""Explicit horizon changes; future monthly inputs require a declared scenario."""
from copy import deepcopy
import re

from .extraction_grounding import number_value


REPEAT_MONTHS = '추가 기간은 마지막 12개월 조건 반복'
KEEP_PUBLIC_TOTAL = '기존 총예산과 공개 참고값으로 계산'
CANCEL = '기간 변경 취소'
KEEP_SUPPORT_DATES = '평가기간 내 기존 지원 날짜 유지'
MOVE_FINAL_YEAR = '새 마지막 해 기준으로 지원 월 이동'
APPLY_COMPLETE_YEAR_GOALS = '변경된 기간의 완전한 연차마다 감축 목표 적용'
KEEP_CURRENT_GOAL_YEARS = '기존 감축 목표 연차만 유지'
_SUPPORT_CHOICES = {
    'fixed': re.compile(r'(?:평가\s*기간\s*내\s*)?(?:기존\s*지원\s*날짜|기존\s*달력)(?:를|은|는)?\s*(?:그대로\s*)?유지(?:해\s*줘(?:요)?|해\s*주세요)?'),
    'relative': re.compile(r'(?:새\s*)?마지막\s*해\s*기준(?:으로)?\s*(?:지원\s*월(?:을|은|는)?\s*)?(?:이동|옮겨\s*줘(?:요)?|옮겨\s*주세요)'),
}
_GOAL_CHOICES = {
    'repeat': re.compile(r'(?:(?:변경된|새)\s*기간의?\s*)?완전한\s*연차마다\s*(?:같은\s*)?(?:감축\s*)?목표(?:를|는)?\s*적용(?:해\s*줘(?:요)?|해\s*주세요)?'),
    'fixed': re.compile(r'기존\s*(?:감축\s*)?목표\s*연차만\s*유지(?:해\s*줘(?:요)?|해\s*주세요)?'),
}
_CHOICE_NEGATION = re.compile(r'^\s*(?:하지\s*않|하지\s*마|말고|아니라|는\s*대신)')
_NUMBER = r'(?:\d+(?:\.\d+)?|[영공일이삼사오육칠팔구십한두세네]+)'
_DURATION = rf'(?P<amount>-?{_NUMBER})\s*(?P<unit>개월|달|년|해)'
_SHORT = re.compile(
    rf'(?:그럼\s*|그러면\s*|같은\s*조건에서\s*)?'
    rf'(?:(?:(?:평가|계획)\s*)?기간\s*(?:만|을|은|는)?\s*)?{_DURATION}\s*(?:으로|로|간)?\s*'
    r'(?:(?:바꿔|늘려|줄여|연장해|수정해|변경해|계산해|검토해|잡아)(?:\s*(?:줘요?|주세요))?'
    r'|(?:바꿀|늘릴|줄일|연장할|변경할|설정할|할)\s*수\s*있(?:나요|나|어요|어|을까(?:요)?|습니까)'
    r'|(?:하고|보고)\s*싶어(?:요)?|해(?:\s*(?:줘요?|주세요))?)?\s*[.!?？]*'
)
_LABELLED = re.compile(rf'(?:평가|계획)\s*기간(?:을|은|는|만)?\s*{_DURATION}')
_RANGE = re.compile(r'\d+\s*(?:년|개월|달)?\s*(?:~|에서|또는)\s*\d+\s*(?:년|개월|달)')
_REPEAT = re.compile(r'추가\s*기간은?\s*마지막\s*12개월\s*조건\s*반복')
_PUBLIC_REPLY = re.compile(
    r'(?:그럼\s*|그러면\s*)?(?:국내\s*)?공개\s*(?:참고\s*값|자료|근거)\s*'
    r'(?:을|를|으로|로|도)?\s*(?:도\s*)?(?:(?:적용|사용|계산)(?:이|도)?\s*)?'
    r'(?:가능(?:해(?:요)?|한가(?:요)?|할까(?:요)?|한지|합니까)?'
    r'|(?:적용|사용|계산)?\s*할\s*수\s*있(?:나|나요|어|어요|을까(?:요)?)|쓸\s*수\s*있(?:나|나요|어|어요))'
    r'\s*[.?!？]*'
)


class HorizonQuestion(ValueError):
    choices = [REPEAT_MONTHS, CANCEL]


class PublicHorizonQuestion(HorizonQuestion):
    choices = [KEEP_PUBLIC_TOTAL, CANCEL]


class SupportHorizonQuestion(HorizonQuestion):
    def __init__(self, options):
        movable = [item for item in options.values() if item['last_year_rule']]
        can_move = bool(movable and all(item['relative'] is not None for item in movable))
        self.choices = ([MOVE_FINAL_YEAR] if can_move else []) + [KEEP_SUPPORT_DATES, CANCEL]
        examples = []
        for item in options.values():
            if item['previous']==item['fixed']==item['relative'] or not item['last_year_rule'] and item['previous']==item['fixed']:
                continue
            fixed = _show_dates(item['fixed'])
            move = f" · 새 마지막 해 {_show_dates(item['relative'])}" if can_move and item['last_year_rule'] else ''
            examples.append(f"{item['name']} 기존 날짜 유지 {fixed}{move}")
        note = ' 기존 날짜 유지에서는 새 기간 안에 들어오는 날짜만 적용합니다.'
        reasons = [f"{item['name']} {item['blocked']}" for item in movable if item['blocked']]
        if reasons:
            note+=' 새 마지막 해로 이동하려면 다음 조건을 먼저 확인해 주세요. '+ ' / '.join(reasons)
        super().__init__('평가기간을 바꾸면 지원 가능한 월도 달라질 수 있어요. 적용할 기준을 선택해 주세요. '
                         + ' / '.join(examples) + '.' + note)


class RecurringGoalsHorizonQuestion(HorizonQuestion):
    def __init__(self, change):
        self.choices=[APPLY_COMPLETE_YEAR_GOALS,CANCEL] if change['removed'] else [APPLY_COMPLETE_YEAR_GOALS,KEEP_CURRENT_GOAL_YEARS,CANCEL]
        targets=change['added'] or change['removed']
        detail=', '.join(f"{(row['month']+1)//12}년차 {row['species']} {row['minimum_kg']:g}kg" for row in targets[:6])
        if len(targets)>6:
            detail+=f' 외 {len(targets)-6}건'
        action='기간 밖에서 제외될 반복 목표' if change['removed'] else '추가할 수 있는 반복 목표'
        preview=f'{action}은 {detail}입니다. ' if detail else ''
        super().__init__(f'평가기간을 바꿀 때 매년 적용하는 감축 목표의 기준을 골라 주세요. {preview}'.strip())


def _show_dates(dates):
    if not dates:
        return '지원 가능 월 없음'
    if len(dates)>5:
        return ', '.join(dates[:4])+f' 외 {len(dates)-4}개월'
    return ', '.join(dates)


def support_reply(text):
    return next((name for name,pattern in _SUPPORT_CHOICES.items()
                 if pattern.fullmatch(text.strip().rstrip('.!?。！？'))),None)


def _picked_modes(text, choices):
    return [name for name,pattern in choices.items()
            if any(not _CHOICE_NEGATION.match(text[match.end():]) for match in pattern.finditer(text))]


def duration_edit(text):
    """Read a standalone duration or an explicitly labelled assessment period."""
    wording = _REPEAT.sub('', text.replace(KEEP_PUBLIC_TOTAL, '')).strip()
    for pattern in (*_SUPPORT_CHOICES.values(), *_GOAL_CHOICES.values()):
        wording=pattern.sub('',wording).strip()
    match = _SHORT.fullmatch(wording) or _LABELLED.search(wording)
    if match is None:
        return None
    amount = match['amount']
    colloquial = {'한': 1, '두': 2, '세': 3, '네': 4}
    quantity = colloquial[amount] if amount in colloquial else number_value(amount)
    return quantity * (12 if match['unit'] in ('년','해') else 1)


def standalone_duration_request(text):
    return bool(_SHORT.fullmatch(text.strip()) or
                re.match(r'(?:(?:평가|계획)\s*)?기간(?:을|은|는|만)?\s*\d', text) and _RANGE.search(text))


def public_values_question(text):
    return bool(_PUBLIC_REPLY.fullmatch(text.strip()))


def horizon_reply(text):
    return (text in (KEEP_PUBLIC_TOTAL, CANCEL, '변경 취소') or bool(_REPEAT.fullmatch(text)) or bool(support_reply(text))
            or any(pattern.fullmatch(text.strip().rstrip('.!?。！？')) for pattern in _GOAL_CHOICES.values()))


def fixed_public_budget(request):
    return (request.get('schema') == 1 and request['provenance'].get('sector_reference')
            and request['carryover'] and not any(request['budget_krw'][1:]))


def verify_schedule_resize(text, before, after, config, *, pending, messages):
    from . import pathway_order_windows as windows, pathway_year_targets as goals

    if config is None or after['months']==before['months']:
        return None
    target = after['months']
    support = after['provenance'].get('support_horizon_change',{})
    annual = after['provenance'].get(goals.RESIZE,{})
    support_changed = support.get('to_months')==target and support.get('from_months')==before['months']
    goals_changed = annual.get('to_months')==target and annual.get('from_months')==before['months']
    if not (support_changed or goals_changed):
        return None
    from .source_selection import select

    authored=[turn['content'] for turn in messages if turn['role']=='user' and pending and turn['content'] in pending]
    authored.append(text)
    opening=next((quote for quote in reversed(authored) if duration_edit(quote)==target),None)
    if not opening:
        raise ValueError('처음 요청하신 새 평가기간을 다시 확인해 주세요.')

    def bind(rows, mode, choices):
        scope=next((quote for quote in reversed(authored) if _picked_modes(quote,choices)==[mode]),None) if mode in choices else text
        if not scope:
            raise ValueError('평가기간과 함께 적용할 목표·지원 일정을 다시 확인해 주세요.')
        return [dict(row,scope_quote=scope,basis_confirmation=True) if scope!=opening else row for row in rows]

    rows=[dict(key=windows.horizon_key(after,'months'),value=target,label='새 평가기간 · 개월',quote=opening)]
    if opening!=text:
        rows[0].update(scope_quote=text,basis_confirmation=True)
    if support_changed:
        rows.extend(bind(windows.resized_source_rows(after,opening)[1:],support['mode'],_SUPPORT_CHOICES))
    if goals_changed:
        rows.extend(bind(goals.resized_source_rows(after,opening),annual['mode'],_GOAL_CHOICES))
    selected=select('\n'.join(dict.fromkeys(authored)),rows,
                    '새 평가 개월 수, 지원 날짜 재배치, 반복 목표 적용을 각각 원문에 맞춰 확인하세요. 각 범위는 해당 확인 답변에만 연결합니다.',config)
    values={row['key']:row['value'] for row in selected}
    return dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
                proposals=[dict(row,status='accepted',reason='새 기간의 적용 기준을 사용자 확인 답변과 대조') for row in selected])


def resize(request, text):
    if _RANGE.search(text) and (standalone_duration_request(text) or _LABELLED.search(text)):
        raise ValueError('평가기간에 범위가 있습니다. 적용할 기간 하나를 알려주세요.')
    count = duration_edit(text)
    if count is None:return None
    if not 1<=count<=120 or not float(count).is_integer():
        raise ValueError('평가기간은 1~120개월의 정수 개월로 알려주세요.')
    count = int(count)
    old=request['months']
    keep_budget = bool(fixed_public_budget(request))
    if count==old:raise ValueError('현재와 같은 평가기간입니다. 바꿀 기간을 알려주세요.')
    if request.get('schema')==3:raise ValueError('기간을 바꾸려면 계정별 교부액·확정 지급·소멸 월을 새 기간에 맞춰 확인해야 합니다. 기존 재원 조건을 삭제하거나 반복하지 않았습니다. 사업 입력 파일에서 새 기간을 명시할 수 있습니다.')
    if count<request['frozen_months']:raise ValueError('확정된 과거보다 짧게 평가기간을 줄일 수 없습니다.')
    from . import pathway_order_windows as windows, pathway_year_targets as goals
    from clicomap.planning.pathway_service import months

    if count<old:
        if any(limit['through_month']>=count for limit in request.get('policy_spend_limits',[])):
            raise ValueError('줄일 기간 밖에 용도별 지출 상한이 있습니다. 상한 기간을 먼저 확인해 주세요. 기존 제약은 삭제하지 않았습니다.')
        if (any(t['month']>=count and not goals.is_recurring(request,t) for t in request['targets'])
            or any(max(r['at_month'],r['from_month'])>=count for r in request['rules'])
            or any(o['month']>=count for o in request['observations'])):
            raise ValueError('줄일 기간 밖에 목표·성과 규칙·관측 기록이 있습니다. 먼저 해당 항목의 새 마감시점을 계획표에서 확인해 주세요. 기록은 삭제하지 않았습니다.')
        if any(quantity for policy in request['policies'] for quantity in policy['orders'][count:]):
            raise ValueError('줄일 기간 밖에 지정한 발주량이 있습니다. 해당 발주를 먼저 조정한 뒤 평가기간을 바꿔 주세요.')
    elif request.get('policy_spend_limits'):
        raise ValueError('추가 기간의 정책별 지출 상한을 별도로 확인해야 합니다. 사업 입력 파일에서 기간·상한을 명시해 주세요. 기존 상한을 반복하거나 해제하지 않았습니다.')
    elif keep_budget and KEEP_PUBLIC_TOTAL not in text:
        period = f'{count//12}년으로' if count % 12 == 0 else f'{count}개월로'
        budget = sum(request['budget_krw'])
        raise PublicHorizonQuestion(
            f'{request["region_name"]}의 기존 계획을 {period} 연장할 수 있습니다. '
            f'공개 참고 단가와 효과 계수는 그대로 두고, 총예산 {budget:,}원과 실행 물량 상한을 전체 기간에 적용할까요? '
            '이 경우 추가 교부액은 0원입니다.')
    elif not keep_budget and not _REPEAT.search(text):
        raise HorizonQuestion('늘어나는 기간에 마지막 12개월의 예산과 월별 실행 조건을 반복할까요? '
            '추가 기간에 다른 예산이나 실행 조건을 쓰려면 기간별 계획표에서 새 값을 입력할 수 있습니다. 성과 규칙과 관측은 반복하지 않습니다.')
    if re.search(r'예산|설치|가동률|참여율',text.replace(KEEP_PUBLIC_TOTAL, '')):
        # Do not silently lose additional instructions in a duration sentence.
        raise ValueError('평가기간 변경을 먼저 확정하고 예산·설치 조건을 이어서 변경해 주세요.')
    options=windows.resize_options(request,count)
    modes=_picked_modes(text,_SUPPORT_CHOICES)
    if len(modes)>1:
        raise SupportHorizonQuestion(options)
    mode=modes[0] if modes else None
    can_move=any(item['last_year_rule'] for item in options.values()) and all(
        not item['last_year_rule'] or item['relative'] is not None for item in options.values())
    needs_choice=any(item['previous']!=item['fixed'] or item['last_year_rule'] and item['relative']!=item['fixed']
                     for item in options.values())
    if (needs_choice and mode is None) or (mode=='relative' and not can_move):
        raise SupportHorizonQuestion(options)
    change=goals.resize_change(request,count)
    goal_modes=_picked_modes(text,_GOAL_CHOICES)
    adjust_goals=bool(change['added'] or change['removed'] or goal_modes and request['provenance'].get(goals.RULES))
    if adjust_goals:
        if request['mode']=='min_cost' and len(change['removed'])==len(request['targets']):
            raise ValueError('최소비용 계획에는 기간 안에 들어오는 감축 목표가 하나 이상 필요합니다. 당월·누적 목표를 적용하거나 12개월 이상의 기간으로 바꿀 수 있어요.')
        if len(goal_modes)!=1 or (change['removed'] and goal_modes==['fixed']):
            raise RecurringGoalsHorizonQuestion(change)

    def series(values):
        if count<=old:return values[:count]
        period=min(12,old)
        return values+[(values[-period:])[(i-old)%period] for i in range(old,count)]
    r=deepcopy(request)
    r['months']=count
    r['budget_krw']=(request['budget_krw']+[0]*(count-old) if keep_budget and count>old else series(r['budget_krw']))
    old_clock=months(request['start'],old)
    for original,p in zip(request['policies'],r['policies'],strict=True):
        for name in ('capacity','participation','capex_krw','opex_krw','duty','orders'):
            if p['id'] in options and name=='capacity':
                p[name]=series(windows.unmasked_series(request,original,old_clock,'capacity'))
            elif p['id'] in options and name=='orders' and count>old:
                p[name]=original[name]+[0 if r['mode']=='evaluate' else None]*(count-old)
            else:p[name]=series(p[name])
        if 'fixed_opex_krw' in p:p['fixed_opex_krw']=series(p['fixed_opex_krw'])
        if 'monthly_effects_kg' in p:
            p['monthly_activity']=series(p['monthly_activity'])
            for pollutants in p['monthly_effects_kg'].values():
                for species,values in pollutants.items():
                    if values is not None:pollutants[species]=series(values)
    for bound in r['source_limits']:bound['monthly_kg']=series(bound['monthly_kg'])
    for pid,meta in r['provenance'].get('derived_delivery_bounds',{}).items():
        original=next((p for p in request['policies'] if p['id']==pid),None)
        prior_mask=windows.unmasked_series(request,original,old_clock,'mask') if pid in options else meta['capacity_mask']
        meta['capacity_mask']=series(prior_mask)
    if options:
        windows.apply_resize(r,options,mode)
        resolved=r['provenance']['support_windows']
        r['provenance']['support_horizon_change']=dict(from_months=old,to_months=count,mode=mode or 'retain',
            schedules={pid:dict(previous=item['previous'],current=resolved[pid]['months']) for pid,item in options.items()})
    if adjust_goals:
        goals.apply_resize(r,change,goal_modes[0])
    if count>old:
        basis = (f'기존 총예산 {sum(request["budget_krw"]):,}원과 실행 물량 상한 유지. 추가 교부액 0원. 공개 참고 단가·효과 계수 유지.'
                 if keep_budget else f'마지막 {min(12,old)}개월 월별 입력 반복. 재고·수명·효과 함수는 유지. 규칙·관측은 반복하지 않음.')
        r['provenance'].setdefault('conversation_assumptions',[]).append(f'{old}개월에서 {count}개월로 연장. 사용자 확인 가정. {basis}')
    return r
