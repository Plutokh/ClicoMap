"""Bind relative month expressions to the monthly execution values used for calculation."""

import re

from clicomap.planning.pathway_service import fiscal_schema, months

from . import pathway_monthly_rates as rates
from .pathway_target_calendar import CALENDAR_DATE, RELATIVE_DATE, calendar_month, relative_month


MONTH_EDITS='conversation_monthly_edits'
FIELD_LABELS={'budget_krw':'월 교부액','duty':'가동률','participation':'참여율','capacity':'발주 상한','orders':'고정 발주량'}
_EDIT=re.compile(r'예산|가동률|참여율|설치|발주|시공')
NAMED_FUNDS=re.compile(r'국비|시비|구비|도비|군비|전용\s*재원|재원\s*계정')
_RANGE_LINK=re.compile(r'\s*(?:부터|에서|~|∼|–)\s*$')
_BARE_START=re.compile(r'(?<![\d가-힣])(?P<month>\d{1,2})\s*월(?:\s*말)?\s*(?:부터|에서|~|∼|–)\s*$')
_YEAR_REPLY=re.compile(r'(20\d{2})\s*년(?:으로|으로요|이요|요)?[.!?。！？]*')


class MonthlyCalendarQuestion(ValueError):
    def __init__(self, message, *, ask_year=False, ask_month=False):
        super().__init__(message)
        self.ask_year=ask_year
        self.ask_month=ask_month
        self.choices=['변경 취소']


class MonthlyPolicyQuestion(ValueError):
    def __init__(self, clause, policies):
        super().__init__('어느 정책을 변경할까요? '+', '.join(policies))
        self.clause=clause
        self.choices=[*policies,'모든 정책','변경 취소']


def policy_reply(text, policies):
    raw=re.sub(r'\s+','',text.strip().rstrip('.!?。！？'))
    value=re.sub(r'(?:으로요|로요|으로|로|이요|요|만)$','',raw)
    if {raw,value}.intersection(('모든정책','전체정책','두정책')):
        return [row['id'] for row in policies]
    exact=[row['id'] for row in policies if raw in (row['id'],re.sub(r'\s+','',row['name']))]
    selected=exact or [row['id'] for row in policies if value in (row['id'],re.sub(r'\s+','',row['name'])) or
              row['id']=='bus' and value=='버스' or row['id']=='boiler' and value=='보일러']
    return selected if len(selected)==1 else None


def recognizes(text):
    return bool(not NAMED_FUNDS.search(text) and (RELATIVE_DATE.search(text) and _EDIT.search(text) or rates.recognizes(text)))


def absolute_replacement(text):
    return bool(_EDIT.search(text) and any(calendar_month(match) for match in CALENDAR_DATE.finditer(text))
                and re.search(r'원|%|\d\s*(?:대|개소|곳)|중단|금지',text))


def year_reply(text):
    match=_YEAR_REPLY.fullmatch(text.strip())
    return match[1] if match else None


def month_reply(text):
    wording=re.sub(r'\s*(?:로|으로|이요|요)$','',text.strip().rstrip('.!?。！？'))
    match=CALENDAR_DATE.fullmatch(wording)
    return calendar_month(match) if match else None


def normalize(text, *, today, confirmed_year=None, confirmed_month=None):
    """Keep the original execution clause for evidence; normalize only its calendar tokens."""
    relative=list(RELATIVE_DATE.finditer(text))
    if not relative:
        dates=list(CALENDAR_DATE.finditer(text))
        if confirmed_month and len(dates)<=1:
            fixed=f'{confirmed_month[:4]}년 {int(confirmed_month[5:])}월'
            if dates:
                token=dates[0]
                text=text[:token.start()]+fixed+text[token.end():]
            else:
                text=fixed+' '+text
            return text,[dict(kind='confirmed_month',to=confirmed_month)]
        return text,[]
    if confirmed_month and len(relative)==1 and not CALENDAR_DATE.search(text):
        token=relative[0]
        fixed=f'{confirmed_month[:4]}년 {int(confirmed_month[5:])}월'
        return text[:token.start()]+fixed+text[token.end():],[dict(kind='confirmed_month',to=confirmed_month)]
    if re.search(r'또는|혹은|이나\s+\d|에서\s+.+\s*말고',text):
        raise MonthlyCalendarQuestion('이번 변경을 적용할 달력 월을 확정해서 알려주세요.')
    choices=sorted([*relative,*CALENDAR_DATE.finditer(text)],key=lambda match:match.start())
    previous=None
    projected=None
    substitutions=[]
    basis=[]
    for match in choices:
        if previous and not text[previous.end():match.start()].strip():
            raise MonthlyCalendarQuestion('시점 표현이 겹칩니다. 각 적용 월의 연도와 월을 하나씩 알려주세요.')
        if 'clock_year' not in match.groupdict():
            projected=calendar_month(match) or match['year']+'-01'
            previous=match
            continue
        cutoff=None
        if match['anchor_year']:
            before=text[:match.start()]
            if previous and _RANGE_LINK.fullmatch(text[previous.end():match.start()]):
                cutoff=projected
            elif not previous and (start:=_BARE_START.search(before)):
                ordinal=int(start['month'])
                if not 1<=ordinal<=12:
                    raise MonthlyCalendarQuestion('시작 월은 1~12월로 알려주세요.')
                if not confirmed_year:
                    raise MonthlyCalendarQuestion(f'시작 월 {ordinal}월과 종료 월 표현을 확인했어요. 시작하는 연도만 알려주세요.',ask_year=True)
                cutoff=f'{confirmed_year}-{ordinal:02d}'
                substitutions.append((start.start('month'),start.start('month'),f'{confirmed_year}년 '))
        try:
            point=relative_month(match,today=today,cutoff=cutoff,allow_year_only=True)
        except ValueError as error:
            raise MonthlyCalendarQuestion(str(error),ask_month=len(relative)==1 and len(choices)==1) from error
        projected=point.month if len(point.month)==7 else point.month+'-01'
        replacement=f'{point.month[:4]}년 ' if len(point.month)==4 else f'{point.month[:4]}년 {int(point.month[5:])}월'
        substitutions.append((match.start(),match.end(),replacement))
        basis.append(dict(point.basis,to=point.month))
        previous=match
    for begin,end,replacement in reversed(substitutions):
        text=text[:begin]+replacement+text[end:]
    return text,basis


def set_budget(plan, indices, amount):
    accounts=plan.get('funds',()) if fiscal_schema(plan)>=3 else ()
    if accounts and (len(accounts)!=1 or accounts[0].get('policy') is not None or accounts[0]['id']!='shared'
                     or plan['provenance'].get('conversation_source_funding')):
        raise ValueError('이 계획에는 출처별 교부 조건이 있습니다. 변경할 재원 계정과 월별 교부액을 알려주세요.')
    for index in indices:
        plan['budget_krw'][index]=amount
        if accounts:accounts[0]['grants_krw'][index]=amount


def snapshot(plan):
    series={(None,'budget_krw'):plan['budget_krw'].copy()}
    for policy in plan['policies']:
        series.update({(policy['id'],field):policy[field].copy() for field in FIELD_LABELS if field!='budget_krw'})
    return series


def key(plan, edit):
    return f"pathway_month_edit:{plan['region']}:{plan['start']}:{edit['policy'] or 'budget'}:{edit['field']}:{','.join(edit['months'])}"


def register(plan, before, indices, calendar, quote, *, explicit_fields, confirmation=None, rate_scope=None,
             rate_quote=None, policy_quote=None, record_unchanged=False):
    """Record only affected schedules and quote the user's selected month and value separately."""
    clock=months(plan['start'],plan['months'])
    entries=plan['provenance'].setdefault(MONTH_EDITS,{})
    proposals=[]
    recorded=[]
    for (policy,field),new in snapshot(plan).items():
        old=before[policy,field]
        changes=[dict(month=clock[i],old=left,value=right) for i,(left,right) in enumerate(zip(old,new)) if left!=right]
        selected=bool(rate_scope and field==rate_scope[0] and policy in rate_scope[1])
        rate=rate_scope[2] if selected else None
        if not changes and not (rate and rate.relative) and not (selected and record_unchanged):
            continue
        name=next((row['name'] for row in plan['policies'] if row['id']==policy),'')
        edit=dict(policy=policy,label=(name+' ' if name else '')+FIELD_LABELS[field],field=field,calendar=calendar,
                  months=[clock[i] for i in indices],changes=changes,applied=[new[i] for i in indices],explicit_value=field in explicit_fields)
        if rate and rate.relative:
            edit.update(rate=rate.record(),before_rates=[old[i] for i in indices])
        slot=key(plan,edit)
        entries.pop(slot,None)
        entries[slot]=edit
        recorded.append(edit)
        evidence=dict(quote=quote)
        supplied=list(dict.fromkeys(part for part in (confirmation,policy_quote) if part))
        if supplied:
            evidence.update(scope_quote=supplied[-1],basis_confirmation=True)
            if len(supplied)>1:evidence['context_quotes']=supplied[:-1]
        labels=[('대화 기준일 ' if item['kind'].startswith('clock') else '기준 월 ')+item['base']
                for item in calendar if item.get('base')]
        month_label=' · '.join(dict.fromkeys([edit['label']+'의 적용 월',*labels]))
        proposals.append(dict(key=slot,value=', '.join(edit['months']),label=month_label,**evidence))
        operand=_operand(edit)
        if operand is not None:
            amount,label=operand
            numeric=evidence.copy()
            if rate and rate_quote:
                numeric=dict(quote=rate_quote,scope_quote=quote,basis_confirmation=True)
                if supplied:
                    numeric['context_quotes']=supplied
            proposals.append(dict(key=slot+'_value',value=amount,label=label,**numeric))
    return proposals,recorded


def display_value(field, value):
    return round(value*100,10) if field in ('duty','participation') else value


def _operand(edit):
    if rate:=edit.get('rate'):
        return rate['amount'],edit['label']+' · '+rates.operand_label(rate)
    if edit['explicit_value'] and len(set(edit['applied']))==1 and edit['applied'][0] is not None:
        return display_value(edit['field'],edit['applied'][0]),edit['label']
    return None


def current(plan):
    entries=plan['provenance'].get(MONTH_EDITS,{})
    if not entries:
        return {}
    clock={month:i for i,month in enumerate(months(plan['start'],plan['months']))}
    values=snapshot(plan)
    found={}
    for slot,edit in entries.items():
        series=values.get((edit['policy'],edit['field']))
        checks=[(item['month'],item['value']) for item in edit['changes']]+list(zip(edit['months'],edit['applied']))
        if series is not None and all(month in clock and series[clock[month]]==value for month,value in checks):
            found[slot]=edit
    return found


def prune(plan):
    if MONTH_EDITS in plan['provenance']:
        plan['provenance'][MONTH_EDITS]=current(plan)


def input_values(plan):
    values={}
    for slot,edit in current(plan).items():
        values[slot]=', '.join(edit['months'])
        values[slot+'_basis']=[edit['calendar'],edit['changes'],edit['applied'],edit.get('rate'),edit.get('before_rates')]
        if operand:=_operand(edit):
            values[slot+'_value']=operand[0]
            values[slot+'_value_basis']=values[slot+'_basis']
        if day_basis:=edit.get('day_basis'):
            values[slot+'_days']=day_basis[0]['days']
            values[slot+'_days_basis']=day_basis
    return values
