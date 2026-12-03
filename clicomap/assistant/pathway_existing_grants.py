"""Edit an existing account's monthly grants without redeclaring its contract."""

from copy import deepcopy
from math import isfinite
import re

from clicomap.planning.pathway_service import fiscal_schema, months

from . import pathway_monthly_edits as monthly
from .extraction_grounding import MONEY_NUM, number_value
from .pathway_source_funds import NAME, NAMES
from .pathway_target_calendar import CALENDAR_DATE, RELATIVE_DATE, calendar_month


GRANT_EDITS='conversation_existing_grant_edits'
_GRANT=re.compile(r'교부\s*(?:액|금|예산)|교부\s*(?:하|해|를)')
_UP=re.compile(r'늘려|늘리|높여|높이|올려|올리|증액|증가|상향|추가')
_DOWN=re.compile(r'줄여|줄이|낮춰|낮추|내려|내리|감액|감소|하향')
_AMEND=re.compile(rf'바꿔|바꾸|변경|수정|반영|설정|조정|배정|정해|{_UP.pattern}|{_DOWN.pattern}')
_ACCOUNT=re.compile(NAME.replace('|지원', '|의|교부|지원'))
_SHARED=re.compile(r'공통\s*(?:계정|재원)|공동\s*(?:계정|재원)')
_ANNUAL=re.compile(r'첫\s*해|둘째\s*해|셋째\s*해|\d+\s*년차')
_AMOUNT=re.compile(rf'(?P<amount>{MONEY_NUM})\s*원')
_UNCERTAIN=re.compile(r'약\s*\d|대략|정도|이상|이하|이내|미만|초과|최대|최소|또는|혹은|마이너스|에서\s*\d+\s*원|하지\s*마|하지\s*않|말고|아니라|건드리지|그대로\s*두|유지해')
_TERMS=re.compile(r'매칭|소멸|불용|의무|확정\s*지급|사용\s*범위|사용\s*가능|양도|이체|전액\s*집행|최소\s*집행')
_MIXED=re.compile(r'가동률|참여율|수명|효과\s*(?:지연|시차)|감축\s*목표|평가\s*기간|설치\s*(?:량|상한)|시공\s*상한|발주|이월|총\s*예산|전체\s*예산')
_SET_AMOUNT=r'\s*(?:으로|로)(?!\s*부터)'
_MONTH_REPLY=re.compile(r'(0?[1-9]|1[0-2])\s*월\s*(?:로|으로|이요|요)?')


class GrantQuestion(ValueError):
    def __init__(self,message,clause,slot,choices=()):
        super().__init__(message)
        self.clause=clause
        self.slot=slot
        self.choices=[*choices,'변경 취소']


def recognizes(text, plan):
    if not plan or fiscal_schema(plan)<3 or not plan.get('funds') or not _GRANT.search(text):
        return False
    # The separate annual earmark/declaration route establishes account terms.
    if _ANNUAL.search(text) and not (CALENDAR_DATE.search(text) or RELATIVE_DATE.search(text)):
        return False
    if re.search(r'얼마|인가요|맞(?:아|나|는지)|알려|보여|였|했|졌',text) and not _AMEND.search(text):
        return False
    return bool(_AMEND.search(text) or _AMOUNT.search(text) and
                (CALENDAR_DATE.search(text) or RELATIVE_DATE.search(text) or re.search(r'\d{1,2}\s*월',text)))


def _compact(text):
    return re.sub(r'\s+','',text.strip().rstrip('.!?。！？'))


def _accounts(text, plan, *, reply=False):
    wording=_compact(text)
    named=[]
    for fund in plan['funds']:
        name=_compact(fund['name'])
        if reply:
            if wording==name or re.sub(r'(?:으로|로|이요|요|만)$','',wording)==name or wording.lower()==fund['id'].lower():
                named.append(fund)
        elif name and re.search(r'(?<![가-힣])'+re.escape(fund['name'])+r'(?=$|\s|은|는|을|를|이|가|의|에|로|와|과|도|교부)',text):
            named.append(fund)
    if named and reply:
        return named,True
    sources={NAMES[match[0]] for match in _ACCOUNT.finditer(text)}
    common=bool(_SHARED.search(text))
    if reply and not (len(sources)==1 and re.fullmatch(NAME+r'\s*(?:으로|로|이요|요|만)?',text.strip().rstrip('.!?。！？'))
                      or common and re.fullmatch(_SHARED.pattern+r'\s*(?:으로|로|이요|요|만)?',text.strip().rstrip('.!?。！？'))):
        return [],False
    selected={fund['id']:fund for fund in named}
    for alias in [*sorted(sources),*(['shared'] if common else [])]:
        def matches(fund):
            if fund['id'] in (alias,'source_'+alias):return True
            if alias=='shared':return bool(_SHARED.search(fund['name']))
            return any(NAMES[match[0]]==alias for match in _ACCOUNT.finditer(fund['name']))
        candidates=[fund for fund in plan['funds'] if matches(fund)]
        if not candidates:
            return [],True
        if not any(fund['id'] in selected for fund in candidates):
            selected.update((fund['id'],fund) for fund in candidates)
    return list(selected.values()),bool(selected or sources or common or re.search(r'회계|계정|재원',text))


def accepted_reply(slot, text, plan):
    if slot=='account':return len(_accounts(text,plan,reply=True)[0])==1
    if slot=='year':return monthly.year_reply(text) is not None
    if slot=='month':return monthly.month_reply(text) is not None
    if slot=='month_of_year':return _MONTH_REPLY.fullmatch(text.strip().rstrip('.!?。！？')) is not None
    if slot=='amount':
        return bool(re.fullmatch(rf'\s*{MONEY_NUM}\s*원\s*(?:으로|로|이요|요|으로\s*바꿔줘|더\s*(?:늘려|줄여)줘)?[.!?。！？]*',text))
    return False


def _pick_account(plan, clause, chosen):
    selected,mentioned=_accounts(chosen or clause,plan,reply=bool(chosen))
    if not (selected or mentioned) and len(plan['funds'])==1:
        return plan['funds'][0]
    if len(selected)==1:
        return selected[0]
    labels=[fund['name'] for fund in plan['funds']]
    message='교부액을 바꿀 기존 재원 계정 하나를 알려주세요.' if selected or not mentioned else '말씀하신 계정이 확인되지 않아요. 기존 재원 계정을 선택해 주세요.'
    raise GrantQuestion(message,clause,'account',labels)


def select_months(plan, clause, replies, today, *, payment=False):
    from .pathway_edits import month_indices

    if not replies.get('month') and re.search(r'\d{1,2}\s*월\s*\d{1,2}\s*일|20\d{2}-\d{2}-\d{2}',clause):
        subject='비용별 지급' if payment else '교부액'
        raise GrantQuestion(f'이 원장은 월별 {subject}을 계산합니다. 적용할 연도와 월을 확인해 주세요.',clause,'month')
    try:
        wording,calendar=monthly.normalize(clause,today=today,
            confirmed_year=monthly.year_reply(replies['year']) if replies.get('year') else None,
            confirmed_month=monthly.month_reply(replies['month']) if replies.get('month') else None)
        if (year:=monthly.year_reply(replies.get('year',''))) and not calendar and not CALENDAR_DATE.search(wording):
            wording=f'{year}년 '+wording
        dates=list(CALENDAR_DATE.finditer(wording))
        if len(dates)==1 and calendar_month(dates[0]) is None and not re.search(r'\d{1,2}\s*월',wording):
            year=dates[0]['year']
            month=_MONTH_REPLY.fullmatch(replies.get('month_of_year','').strip().rstrip('.!?。！？'))
            if month is None:
                raise GrantQuestion(f'{year}년을 확인했어요. 적용할 월만 알려주세요.',clause,'month_of_year')
            resolved=f'{year}-{int(month[1]):02d}'
            wording=f'{year}년 {int(month[1])}월'
            calendar.append(dict(kind='confirmed_month',to=resolved))
        if payment and re.search(r'남은\s*기간|확정\s*월\s*이후\s*전체',wording) and not CALENDAR_DATE.search(wording):
            indices=list(range(plan['frozen_months'],plan['months']))
        else:
            indices=sorted(set(month_indices(wording,plan)))
            begins=bool(re.search(r'월\s*(?:부터|이후)',wording))
            ends=bool(re.search(r'월\s*까지',wording))
            if payment and len(indices)==1 and not replies.get('month') and begins and not ends:
                indices=list(range(indices[0],plan['months']))
            elif payment and len(indices)==1 and not replies.get('month') and ends and not begins:
                raise GrantQuestion('종료 월을 확인했어요. 적용 시작 월을 포함한 기간을 알려주세요.',clause,'wording')
    except GrantQuestion:
        raise
    except monthly.MonthlyCalendarQuestion as issue:
        raise GrantQuestion(str(issue),clause,'year' if issue.ask_year else 'month') from issue
    except ValueError as issue:
        if '어느 해인지' in str(issue):
            raise GrantQuestion('적용 월을 확인했어요. 적용할 연도만 알려주세요.',clause,'year') from issue
        raise GrantQuestion(str(issue),clause,'month') from issue
    if not indices or indices[0]<plan['frozen_months']:
        subject='지급월' if payment else '교부월'
        raise GrantQuestion(f'변경할 수 있는 미래 {subject}을 알려주세요. 확정된 과거는 보존합니다.',clause,'month')
    if not payment and len(indices)>1 and not re.search(r'각각|매월|각\s*월',clause):
        raise GrantQuestion('여러 월이면 각각 같은 교부액을 적용할지 확인해 주세요. 월별 금액은 “각각”과 함께 적을 수 있어요.',clause,'wording')
    return indices,calendar


def _operation(clause, reply):
    wording=(reply or clause).replace('−','-')
    values=list(_AMOUNT.finditer(wording))
    if len(values)!=1 or _UNCERTAIN.search(wording) or re.search(rf'{MONEY_NUM}\s*원?\s*[~∼–]\s*\d',wording):
        raise GrantQuestion('해당 월의 새 교부액이나 증감할 금액을 원 단위로 하나만 알려주세요.',clause,'amount')
    match=values[0]
    try:amount=number_value(match['amount'])
    except ValueError as issue:
        raise GrantQuestion(str(issue),clause,'amount') from issue
    if not isfinite(amount) or amount<0 or amount!=int(amount):
        raise GrantQuestion('교부액과 증감 폭은 0원 이상의 정수 금액으로 알려주세요.',clause,'amount')
    suffix=wording[match.end():]
    setting=bool(re.match(_SET_AMOUNT,suffix))
    direction=clause if reply and not (setting or _UP.search(wording) or _DOWN.search(wording)) else wording
    up,down=bool(_UP.search(direction)),bool(_DOWN.search(direction))
    if up and down:
        raise GrantQuestion('교부액을 늘릴지 줄일지 하나로 알려주세요.',clause,'amount')
    original=list(_AMOUNT.finditer(clause)) if reply else []
    original_set=len(original)==1 and re.match(_SET_AMOUNT,clause[original[0].end():])
    mode='set' if setting or original_set and direction==clause else 'add' if up else 'subtract' if down else 'set'
    return mode,int(amount),int(up)-int(down)


def _id(plan, entry):
    return f"pathway_grant:{plan['region']}:{plan['start']}:{entry['account']}:{','.join(row['month'] for row in entry['changes'])}"


def current(plan):
    receipts=plan['provenance'].get(GRANT_EDITS,{})
    if not receipts:
        return {}
    accounts={f['id']:f for f in plan.get('funds',())}
    clock={at:i for i,at in enumerate(months(plan['start'],plan['months']))}
    result={}
    for key,entry in receipts.items():
        fund=accounts.get(entry['account'])
        if fund and all(row['month'] in clock and fund['grants_krw'][clock[row['month']]]==row['after'] for row in entry['changes']):
            result[key]=entry
    return result


def prune(plan):
    if GRANT_EDITS in plan['provenance']:
        plan['provenance'][GRANT_EDITS]=current(plan)


def _slots(entry):
    return {'_account':entry['account'],'_months':', '.join(row['month'] for row in entry['changes']),
            '_amount':entry['amount']}


def input_values(plan):
    out={}
    for key,entry in current(plan).items():
        for suffix,value in _slots(entry).items():
            out[key+suffix]=value
            out[key+suffix+'_basis']=[entry['mode'],entry['calendar'],entry['changes']]
    return out


def _sources(key, entry, clause, replies):
    unit={'set':'새 교부액','add':'교부 증액','subtract':'교부 감액'}[entry['mode']]
    basis=[item['base'] for item in entry['calendar'] if item.get('base')]
    period='적용 월'+(' · 기준 '+', '.join(dict.fromkeys(basis)) if basis else '')
    labels={'_account':'적용한 기존 재원 계정','_months':period,'_amount':unit+' (원)'}
    roles={'_account':('account',),'_months':('month','year','month_of_year'),'_amount':('amount',)}
    return source_rows(key,entry['name'],_slots(entry),labels,roles,clause,replies)


def source_rows(key,name,values,labels,roles,clause,replies):
    out=[]
    for suffix,value in values.items():
        selected=list(dict.fromkeys(replies[slot] for slot in roles[suffix] if slot in replies))
        item=dict(key=key+suffix,value=value,label=name+' · '+labels[suffix],quote=selected[0] if selected else clause)
        if selected:
            item.update(scope_quote=clause,basis_confirmation=True)
            if len(selected)>1:item['context_quotes']=selected[1:]
        out.append(item)
    return out


def apply(plan, clause, *, replies=None, today=None):
    if plan.get('schema')==5:
        from clicomap.planning.policy_pathways_v5 import legacy, preserve

        revised,proposals,entry=apply(legacy(plan),clause,replies=replies,today=today)
        return preserve(plan,revised),proposals,entry
    from clicomap.planning.pathway_delivery_bounds import refresh
    from .pathway_source_funds import apply as validate_source_snapshot

    if _TERMS.search(clause) or _MIXED.search(clause) or _ANNUAL.search(clause):
        raise GrantQuestion('기존 계정의 월 교부액과 매칭·사용 범위·다른 입력의 변경을 별도 문장으로 알려주세요.',clause,'wording')
    if re.search(r'에서\s*(?:배정|지급)|옮겨|이관|대신',clause):
        raise GrantQuestion('교부액 변경과 계정 간 배정 또는 지급처 변경을 구분해 주세요. 이번에는 기존 계정의 교부액을 직접 조정할 수 있어요.',clause,'wording')
    replies=replies or {}
    fund=_pick_account(plan,clause,replies.get('account'))
    indices,bases=select_months(plan,clause,replies,today)
    mode,amount,direction=_operation(clause,replies.get('amount'))
    clock=months(plan['start'],plan['months'])
    cells=[]
    for index in indices:
        previous=fund['grants_krw'][index]
        value=amount if mode=='set' else previous+amount if mode=='add' else previous-amount
        others=plan['budget_krw'][index]-previous
        if mode=='set' and (value-previous)*direction<0:
            raise GrantQuestion(f'{clock[index]} 기존 교부액은 {previous:,}원입니다. 적어 주신 변경 방향과 금액이 달라요. 새 교부액을 알려주세요.',clause,'amount')
        if value<0 or value+others>1e15:
            raise GrantQuestion(f'{clock[index]} {fund["name"]} 기준 교부액은 {previous:,}원입니다. 변경 후 교부액이 계산 범위에 들도록 금액을 확인해 주세요.',clause,'amount')
        cells.append(dict(month=clock[index],before=previous,after=value,other_grants=others))
    for index,row in zip(indices,cells,strict=True):
        fund['grants_krw'][index]=row['after']
        plan['budget_krw'][index]=row['other_grants']+row['after']
    if any(row['before']!=row['after'] for row in cells):
        refresh(plan)
    if snapshot:=plan['provenance'].get('conversation_source_funding'):
        # Check existing obligations against the updated native ledger before commit.
        validate_source_snapshot(plan,{'source_funding':deepcopy(snapshot)})
    entry=dict(account=fund['id'],name=fund['name'],mode=mode,amount=amount,calendar=bases,changes=cells)
    key=_id(plan,entry)
    history=plan['provenance'].setdefault(GRANT_EDITS,{})
    history.pop(key,None)
    history[key]=entry
    return plan,_sources(key,entry,clause,replies),entry
