"""Carry scoped operating changes into the existing monthly rates and evidence ledger."""
from calendar import monthrange
from copy import deepcopy
from datetime import date
import re

from clicomap.planning.pathway_service import months

from . import pathway_monthly_edits as monthly, pathway_monthly_rates as rates
from .pathway_target_calendar import CALENDAR_DATE, RELATIVE_DATE


_RATE = re.compile(r'가동\s*률|참여\s*율')
_DAYS = re.compile(r'(?:가동|운전|운영|작업)\s*일(?:수)?\s*(?:은|는|을|를|만|:)?\s*(\d+)\s*일')
_BASE_DAYS = re.compile(r'(?:평소|정상|기준|100\s*%일\s*때)\s*(?:가동|운전|운영|작업)?\s*(?:일수)?\s*(?:은|는|을|를|:)?\s*(\d+)\s*일')
_CALENDAR_DAYS = re.compile(r'(?:(?:해당|각)\s*달(?:의)?\s*)?(?:전체\s*달력일|달력(?:의)?\s*(?:전체\s*)?일수|달력일)\s*(?:기준(?:으로)?|을\s*기준으로)')
_CHANGE = re.compile(r'바꾸|바꿔|조정|올려|높여|낮춰|줄여|설정|적용|가정|잡아|두고|계산|비교|검토|봐')
_REFERENCE = re.compile(r'(?:가동|운영|작업)\s*일(?:수)?.{0,10}(?:참고|기록|실적|조회|몇\s*일)')
_DAY_REPLY = re.compile(r'(\d+)\s*일\s*(?:입니다|이에요|이요|로)?[.!?]?')
_BARE_MONTH = re.compile(r'(?:\d{1,2}\s*월\s*(?:부터|~|∼|,|·|및|과|와)\s*)*\d{1,2}\s*월\s*(?:까지만|까지|에|로|이요|입니다)?[.!?]?')
_ALL_MONTHS = re.compile(r'(?:평가\s*기간\s*)?(?:전체\s*기간|모든\s*월|매월)\s*(?:에|로|이요)?[.!?]?')
_ALL_POLICIES = re.compile(r'모든\s*정책|전체\s*정책|둘\s*다|두\s*정책')
_EXACT_DAY = re.compile(r'20\d{2}[-./]\d{1,2}[-./]\d{1,2}(?!\d)|\d{1,2}\s*월\s*\d{1,2}\s*일')
_FROZEN = '확정된 과거 월에는 가동·참여 조건을 바꿀 수 없어요. 적용할 미래 월을 알려주세요.'
_OPERATING_FIELDS={'duty':'가동률','participation':'참여율'}


class OperationQuestion(ValueError):
    def __init__(self, message, index, need, choices=()):
        super().__init__(message)
        self.index=index
        self.need=need
        self.choices=tuple(choices)


def split_turn(text, today=None):
    """Only operating clauses own their dates. Keep the remaining assessment text."""
    boundary=r';|\n|[.!?](?!\d)|,(?!\d{3}(?:\D|$))|\s*(?:그리고|한편|별도로)\s+|(?<=[가-힣])고\s+(?=(?:(?![.!?;]).){0,45}(?:가동\s*률|참여\s*율|가동\s*일|예산|평가\s*기간))'
    operating,remainder=[],[]
    for fragment in re.split(boundary,text):
        clause=fragment.strip()
        if not clause:
            continue
        rates_found=list(_RATE.finditer(clause))
        days=_DAYS.search(clause)
        if days and _REFERENCE.search(clause) and not _CHANGE.search(clause):
            days=None
        if not days and (not rates_found or not (rates.RATE_VALUE.search(clause) or rates.FACTOR.search(clause) or _CHANGE.search(clause))):
            remainder.append(clause)
            continue
        fields={rates.RATE_FIELDS[re.sub(r'\s','',match[0])] for match in rates_found}
        if days and fields or len(fields)>1:
            field='ambiguous'
        else:
            field='days' if days else next(iter(fields))
        compact=days[0] if days and field=='days' and not (CALENDAR_DATE.search(clause) or RELATIVE_DATE.search(clause)) else clause
        operating.append(dict(field=field,clause=clause,today=today or date.today().isoformat(),display=compact))
    return operating,' '.join(remainder)


def matches_reply(text, need, policies):
    if need=='month':
        return bool(monthly.month_reply(text) or monthly.year_reply(text) or _BARE_MONTH.fullmatch(text)
                    or _ALL_MONTHS.fullmatch(text) or RELATIVE_DATE.fullmatch(text.strip().rstrip('.?!')))
    if need=='policy':
        if monthly.policy_reply(text,policies) or _ALL_POLICIES.fullmatch(text.strip().rstrip('.?!')):
            return True
        from .policy_assessment_handoff import _policy_refs

        return bool(_policy_refs(text,dict(policies=policies)) and re.fullmatch(r'[^\d,;.!?%]{1,32}[.?!]?',text))
    if need=='rate':
        return rates.rate_reply(text)
    return bool(need=='base_days' and (_DAY_REPLY.fullmatch(text) or _CALENDAR_DAYS.search(text)))


def _indices(plan, clause, reply, today, index):
    from .pathway_edits import month_indices

    if reply:
        raw=reply.strip().rstrip('.?!')
        year=monthly.year_reply(raw)
        exact=monthly.month_reply(raw)
        if year and (CALENDAR_DATE.search(clause) or RELATIVE_DATE.search(clause) or _BARE_MONTH.search(clause)):
            normalized,calendar=monthly.normalize(clause,today=today,confirmed_year=year)
            if not CALENDAR_DATE.search(normalized):
                normalized=year+'년 '+normalized
        elif exact:
            normalized,calendar=monthly.normalize('',today=today,confirmed_month=exact)
        else:
            normalized,calendar=monthly.normalize(raw,today=today)
            if _ALL_MONTHS.fullmatch(raw):
                normalized='전체 기간'
    else:
        if _EXACT_DAY.search(clause):
            raise OperationQuestion('일자가 포함된 조건이에요. 월별 가동률을 적용할 월 전체를 알려주세요. 일별 가동은 별도 날짜 원장이 필요합니다.',
                                    index,'month')
        if re.search(r'또는|혹은|이나\s*\d',clause) and (len(list(CALENDAR_DATE.finditer(clause)))>1 or clause.count('월')>1):
            raise OperationQuestion('가동 조건을 적용할 달이 여러 가지로 제시됐어요. 적용할 연도와 월을 알려주세요.',index,'month')
        normalized,calendar=monthly.normalize(clause,today=today)
        if re.search(r'평가\s*기간\s*전체|매월',clause) and not any(calendar):
            normalized+=' 전체 기간'
    try:
        indices=sorted(set(month_indices(normalized,plan)))
    except ValueError as error:
        raise OperationQuestion(str(error),index,'month') from None
    if min(indices)<plan['frozen_months']:
        raise OperationQuestion(_FROZEN,index,'month')
    return indices,calendar


def _policies(plan, clause, reply, index):
    from .policy_assessment_handoff import _policy_refs, _policy_selection

    options=plan['policies']
    if _ALL_POLICIES.search(reply or clause):
        return options
    if reply:
        ids=monthly.policy_reply(reply,options)
        if ids:
            return [row for row in options if row['id'] in ids]
    supplied=_policy_refs(reply or clause,dict(policies=options))
    if supplied:
        spans={span:{key for a,b,key in supplied if (a,b)==span} for span in {(a,b) for a,b,_ in supplied}}
        if any(len(ids)>1 for ids in spans.values()):
            raise OperationQuestion('말씀하신 이름에 해당하는 정책이 여럿이에요. 적용할 정책을 골라 주세요.',
                                    index,'policy',[row['name'] for row in options if any(row['id'] in ids for ids in spans.values())])
        chosen=_policy_selection(dict(policies=options),[],supplied,reply or clause)
        if chosen:
            return [row for row in options if row['id'] in chosen]
    if len(options)==1 and not reply:
        return options
    raise OperationQuestion('이 가동 조건을 어느 정책에 적용할까요?',index,'policy',[row['name'] for row in options])


def _day_inputs(op,reply,clock,indices,index):
    from decimal import Decimal

    clause=op['clause']
    day_count=int(_DAYS.search(clause)[1])
    base_text=reply or clause
    base=_DAY_REPLY.fullmatch(reply or '') or _BASE_DAYS.search(base_text)
    calendar=bool(_CALENDAR_DAYS.search(base_text))
    if not (base or calendar):
        raise OperationQuestion(f'가동일 {day_count}일은 확인했어요. 100% 가동을 기준으로 한 달에 며칠인가요? '
                                '하루 작업시간이 같고 달력의 전체 일수를 기준으로 한다면 “전체 달력일 기준”이라고 답해 주세요.',
                                index,'base_days',['전체 달력일 기준'])
    schedule=[]
    for i in indices:
        year,month=map(int,clock[i].split('-'))
        available=monthrange(year,month)[1]
        days=available if calendar else int(base[1])
        if not 1<=days<=available or day_count>days:
            raise OperationQuestion(f'{clock[i]}의 달력 일수는 {available}일이에요. 가동일 {day_count}일을 포함하는 정상 가동 기준을 확인해 주세요.',
                                    index,'base_days')
        schedule.append(dict(month=clock[i],days=day_count,base_days=days,value=float(Decimal(day_count)/days),
                             basis='달력 전체 일수와 동일 일일 가동 가정' if calendar else '사용자 정상 가동일과 동일 일일 가동 가정'))
    return schedule


def prepare(plan, packets, replies, known_policies):
    """Apply rates to a copy and use the same month ledger as direct pathway edits."""
    from clicomap.planning.road_cleaning_operations import ROAD_IDS

    from .policy_assessment_handoff import _policy_refs

    updated=deepcopy(plan)
    clock=months(updated['start'],updated['months'])
    candidates={}
    slots=[]
    touched={}
    for index,op in enumerate(packets):
        field,clause=op['field'],op['clause']
        if field not in (*_OPERATING_FIELDS,'days'):
            raise OperationQuestion('가동률·참여율을 각각 적용할 정책, 월과 비율로 나눠 입력해 주세요.',index,'replacement')
        supplied=replies.get(str(index),{})
        named=_policy_refs(clause,dict(policies=known_policies))
        available={p['id'] for p in updated['policies']}
        unresolved=any(not any((a,b)==(start,end) and key in available for a,b,key in named) for start,end,_ in named)
        if not supplied.get('policy') and unresolved:
            raise OperationQuestion('가동 조건에 지정한 정책이 현재 비교 후보에 없어요. 이 조건을 적용할 후보를 확인해 주세요.',
                                    index,'policy',[p['name'] for p in updated['policies']])
        try:
            month_reply=supplied.get('month')
            basis_day=supplied.get('month_today',op['today']) if month_reply and RELATIVE_DATE.search(month_reply) else op['today']
            indices,calendar=_indices(updated,clause,month_reply,basis_day,index)
        except monthly.MonthlyCalendarQuestion as error:
            raise OperationQuestion(str(error),index,'month') from None
        policies=_policies(updated,clause,supplied.get('policy'),index)
        before=monthly.snapshot(updated)
        rate=None
        schedule=None
        workdays=False
        if field=='days':
            road=[item for item in policies if item['id'] in ROAD_IDS]
            if road and len(road)!=len(policies):
                raise OperationQuestion('도로 청소 작업일수와 설비 가동일수는 계산 단위가 달라요. 이 일수를 적용할 정책을 하나씩 골라 주세요.',
                                        index,'policy',[item['name'] for item in policies])
            if road:
                if len(indices)>1 and not re.search(r'각각|매월|각\s*월',clause):
                    raise OperationQuestion('입력한 도로 청소 작업일수를 어느 달에 배정할까요? 여러 월의 합계를 자동 배분하지 않습니다.',index,'month')
                field='orders'
                workdays=True
                for policy in road:
                    for i in indices:
                        policy[field][i]=int(_DAYS.search(clause)[1])
            elif any(item.get('activity_limit') is not None and item.get('monthly_activity') for item in policies):
                raise OperationQuestion('이 정책은 가동일과 활동량을 별도로 사용해요. 가동률을 직접 지정하거나 월별 작업량 조건을 확인해 주세요.',
                                        index,'replacement')
            else:
                field='duty'
                schedule=_day_inputs(op,supplied.get('base_days'),clock,indices,index)
                for policy in policies:
                    for i,item in zip(indices,schedule,strict=True):
                        policy[field][i]=item['value']
        else:
            try:
                rate=rates.parse(supplied.get('rate') or clause,clause)
                rates.apply(policies,indices,field,rate,clock,clause)
            except rates.RateQuestion as error:
                raise OperationQuestion(str(error),index,'rate') from None
        participants={row['id'] for row in policies}
        scope=(field,participants,rate)
        if op.get('turn') is not None and 'rate' not in supplied and any(
                op['turn']==touched.get((row['id'],field,clock[i]),{}).get('turn') for row in policies for i in indices):
            raise OperationQuestion('같은 정책·월에 비율 조건이 겹쳤어요. 적용할 최종 비율을 알려주세요.',index,
                                    'replacement' if schedule else 'rate')
        corroborating=list(dict.fromkeys(value for row in policies for i in indices
                             for value in touched.get((row['id'],field,clock[i]),{}).get('quotes',())))
        changes,edits=monthly.register(updated,before,indices,calendar,clause,explicit_fields={field},
                                       confirmation=supplied.get('month'),policy_quote=supplied.get('policy'),
                                       rate_scope=scope,rate_quote=supplied.get('rate'),record_unchanged=True)
        for edit in edits:
            key=monthly.key(updated,edit)
            slots.append(key)
            if workdays:
                edit['label']=edit['label'].removesuffix('고정 발주량')+'작업일수'
                edit['unit']='일'
                for row in changes:
                    if row['key']==key or row['key']==key+'_value':
                        row['label']=row['label'].replace('고정 발주량','작업일수')
            if schedule:
                edit['day_basis']=deepcopy(schedule)
                changes.append(dict(key=key+'_days',value=schedule[0]['days'],
                                    label=edit['label']+' · 지정 가동일',quote=clause))
        evidence=[*corroborating,*(value for key,value in supplied.items() if key!='month_today')]
        for row in changes:
            extra=[value for value in dict.fromkeys([*row.get('context_quotes',()),*evidence])
                   if value not in (row['quote'],row.get('scope_quote'))]
            if extra:
                row['context_quotes']=extra
            candidates[row['key']]=row
        for policy in policies:
            for i in indices:
                touched[policy['id'],field,clock[i]]=dict(turn=op.get('turn'),quotes=list(dict.fromkeys([clause,*evidence])))
    actual=monthly.input_values(updated)
    return updated,[row for key,row in candidates.items() if key in actual and row['value']==actual[key]],list(dict.fromkeys(slots))
