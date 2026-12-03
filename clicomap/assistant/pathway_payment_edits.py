"""Route scoped policy costs to accounts already declared in the active plan."""

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
import re

from clicomap.planning.financing_contracts import COMPONENTS, PAYMENT_BASIS, PAYMENT_SPLIT_BASIS, is_payment_rule, promote
from clicomap.planning.pathway_service import fiscal_schema, months

from . import pathway_existing_grants as grants
from . import pathway_monthly_edits as monthly
from . import pathway_payment_shares as ratios
from . import pathway_payment_followup as followup
from . import pathway_payment_undo as undo
from .pathway_target_calendar import CALENDAR_DATE, RELATIVE_DATE, relative_month

PAYMENT_EDITS='conversation_payment_edits'
COST_NAMES={'capex':'설치비','variable_opex':'변동 운영비','fixed_opex':'고정 관리비'}
_COST_WORDS={
    'capex':r'설치\s*(?:비|비용)|설비\s*(?:도입비|구매비)|초기\s*설치\s*비',
    'variable_opex':r'변동\s*(?:운영비|운전비)|가동(?:에)?\s*비례(?:하는)?\s*운영비|가동\s*비용',
    'fixed_opex':r'고정\s*(?:관리비|운영비)|고정비',
}
_RUNNING=r'운영\s*(?:비|비용)|운전\s*(?:비|비용)'
_ACTION=r'지급|지출|집행|부담|분담|결제'
_CHANGE=(rf'바꿔|바꾸|변경|전환|지정|해\s*(?:줘|줄|주)|하도록|(?:{_ACTION})[.!?]*$'
         rf'|(?:{_ACTION})하(?:고|되)(?=[,，\s]*(?:나머지|다른|그\s*외)\s*(?:조건|항목|값|수치)(?:은|는|을|를)?\s*(?:그대로|유지))')
_REPLY_ACTION=rf'\s*(?:{_ACTION})\s*(?:해\s*(?:줘요?|주세요|줄래요?))?$'
_ALL=r'전액|전부|모두|(?<![\d.])100\s*%|\s*만으로|에서만'
_ALL_REPLY='선택한 비용 전액'
_COST_CHOICES=('설치비','운영비','변동 운영비','고정 관리비','설치비와 운영비 모두')
_ALL_POLICIES=r'(?:모든|전체)\s*(?:정책|후보|사업)'
_COST_PART=r'연료\s*비|유류\s*비|전기\s*료|전력\s*비|인건\s*비|교체\s*비'
_SEPARATOR=re.compile(r'[,，、]|(?:그리고|및)(?=\s)|(?<=[가-힣])(?:와|과|랑|하고)(?=\s)')
_CHANGE_JOIN=re.compile(r'(?:올리|높이|늘리|내리|낮추|줄이|바꾸|변경하|수정하|조정하)(?:고|며|되)(?=\s|[,，])')
_DATE_SLOTS=('month','year','month_of_year')
_SCOPED_SLOTS=('account','component','share',*_DATE_SLOTS)


@dataclass(frozen=True)
class PaymentScope:
    policies: list[str]
    components: list[str]
    policy_quote: str | None = None
    cost_quote: str | None = None
    period_text: str | None = None
    account_text: str | None = None
    ref: str | None = None


class PaymentQuestion(grants.GrantQuestion):
    pass


def recognizes(text,plan):
    if not plan or fiscal_schema(plan)<3 or not plan.get('funds'):
        return False
    if undo.mode(text):
        return True
    if re.search(r'교부|매칭|의무\s*(?:집행|지급)|최소\s*집행|사용\s*가능|재원\s*사용\s*범위|이체|잔액\s*이관',text):
        return False
    if followup.recognizes(text,plan):
        return True
    if not re.search(_ACTION,text):
        return False
    if re.search(r'얼마|인가요|알려|보여|했나요|였나요|맞나요|지출\s*내역',text) and not re.search(_CHANGE,text):
        return False
    known,mentioned=grants._accounts(text,plan)
    payer=bool(known or mentioned) and (ratios.has_unit(text) or ratios.has_remainder(text) or bool(
        re.search(rf'에서|대신|말고|으로|로(?=\s*(?:{_ACTION}))|재원\s*부담|계정\s*부담',text)))
    label=re.search(rf'(?:{_ACTION})\s*(?:처|계정|재원|출처)',text)
    return bool((payer or label) and re.search(_CHANGE,text))


def _costs(text):
    if re.search(r'모든\s*비용|전체\s*비용|사업비\s*(?:전액|전체)',text):
        return list(COMPONENTS)
    selected=[]
    for component,pattern in _COST_WORDS.items():
        if re.search(pattern,text):
            selected.append(component)
            text=re.sub(pattern,' ',text)
    if re.search(_RUNNING,text):
        selected.extend(COMPONENTS[1:])
    return [component for component in COMPONENTS if component in selected]


def _account_reply(text,plan):
    phrase=re.sub(_REPLY_ACTION,'',text.strip().rstrip('.!?。！？'))
    phrase=re.sub(r'\s*에서(?:만)?(?:요)?$', '',phrase.rstrip())
    return grants._accounts(phrase,plan,reply=True)[0]


def _split_reply(text,plan):
    try:return ratios.parse(text,plan)
    except ValueError:
        account=_account_reply(text,plan)
        return {account[0]['id']:(None,text)} if len(account)==1 else {}


def accepted_reply(slot,text,plan):
    value=text.strip().rstrip('.!?。！？')
    slot=slot.split(':',1)[0]
    if slot=='account':return len(_account_reply(value,plan))==1
    if slot=='policy':return bool(monthly.policy_reply(value,plan['policies']))
    if slot=='component':
        words=r'설치비와\s*운영비\s*모두|설치비|운영비|변동\s*운영비|고정\s*관리비|모든\s*비용|전체\s*비용'
        return bool(re.fullmatch(rf'(?:{words})\s*(?:만|로|으로|이요|요)?',value))
    if slot=='share':
        phrase=re.sub(_REPLY_ACTION,'',value)
        return bool(re.fullmatch(r'(?:선택한\s*비용\s*)?(?:전액|전부|모두|100\s*%)(?:\s*으로|\s*요)?',phrase))
    return grants.accepted_reply(slot,text,plan)


def confirmation_values(slot,text,plan):
    if slot.partition(':')[0]=='revision_remaining':
        return {slot:text} if _account_reply(text,plan) else {}
    if slot.startswith('extension_'):
        field=slot.removeprefix('extension_')
        return {slot:text} if grants.accepted_reply(field,text,plan) else {}
    if slot=='copy_target_cost':
        return {slot:text} if accepted_reply('component',text,plan) else {}
    if slot=='revision_scope_year':
        return {slot:text} if grants.accepted_reply('year',text,plan) else {}
    if slot=='revision_scope':
        if re.fullmatch(r'\d+\s*번(?:으로|로)?[.!?]?',text.strip()):
            return {slot+':choice':text}
        if ratios.has_unit(text):
            return {}
        return {f'{slot}:{name}':text for name,present in (
            ('policy',_policy_mentions(text,plan['policies'])),('component',_costs(text)),('month',_has_period(text))) if present}
    if slot.partition(':')[0]=='split' and not (_costs(text) or _has_period(text) or _policy_mentions(text,plan['policies'])):
        return {f"{slot}|{fid if percent is not None else ''}":quote
                for fid,(percent,quote) in _split_reply(text,plan).items()}
    if accepted_reply(slot,text,plan):return {slot:text}
    if slot.startswith('month_of_year:') and monthly.month_reply(text):
        return {'month:'+slot.split(':',1)[1]:text}
    fragments=[part.strip() for part in re.split(r'[,，;/]|\s+그리고\s+',text) if part.strip()]
    if len(fragments)<2:return {}
    field,separator,pid=slot.partition(':')
    slots=tuple(f'{name}:{pid}' for name in _SCOPED_SLOTS) if separator and field in _SCOPED_SLOTS else ('policy',*_SCOPED_SLOTS)
    result={}
    for fragment in fragments:
        found=[name for name in slots if accepted_reply(name,fragment,plan)]
        if len(found)!=1 or found[0] in result:return {}
        result[found[0]]=fragment
    if slot not in result:return {}
    return result


def _cells(rule):
    return {(pid,component,index) for pid in rule['policies'] for component in rule['components']
            for index in range(rule['from_month'],rule['through_month']+1)}


def _assignments(plan):
    return {cell:tuple(sorted(rule['shares'].items())) for rule in plan.get('financing',{}).get('matching',())
            if is_payment_rule(rule) for cell in _cells(rule)}


def _compact_rules(assignments):
    by_cost=defaultdict(list)
    for (pid,component,index),account in sorted(assignments.items()):
        lines=by_cost[account,pid,component]
        if lines and lines[-1][1]+1==index:lines[-1]=(lines[-1][0],index)
        else:lines.append((index,index))
    windows=defaultdict(list)
    for (account,pid,component),ranges in by_cost.items():
        for first,last in ranges:windows[account,pid,first,last].append(component)
    return [dict(policies=[pid],components=[c for c in COMPONENTS if c in components],from_month=first,through_month=last,
                 timing='monthly',scope='per_policy',cost_basis='each_component',shares=dict(account),
                 basis=PAYMENT_BASIS if len(account)==1 else PAYMENT_SPLIT_BASIS)
            for (account,pid,first,last),components in sorted(windows.items())]


def _policy_mentions(clause,policies):
    matches=set()
    for row in policies:
        names=[row['name'],row['id']]+({'bus':['버스'],'boiler':['보일러']}.get(row['id'],[]))
        for name in names:
            literal=r'\s*'.join(map(re.escape,name.split()))
            pattern=(rf'(?<![A-Za-z0-9가-힣]){literal}(?=$|\s|하고|[은는이가는의와과랑를을만,，·：:+)]'
                     r'|(?:에(?:서|도|는|만)?|도)(?=$|[\s,，.!?]))')
            matches.update((match.start(),match.end(),row['id']) for match in re.finditer(pattern,clause))
    spans=[]
    for start,end,pid in sorted(matches,key=lambda match:(match[0],-match[1],match[2])):
        if spans and start<spans[-1][1]:
            if (start,end)==spans[-1][:2] and pid!=spans[-1][2]:
                raise PaymentQuestion('같은 이름의 정책이 있어요. 대상을 구분할 수 있게 정책 이름을 알려주세요.',clause,'policy',
                                      [row['name'] for row in policies])
            continue
        spans.append((start,end,pid))
    return spans


def operation_clauses(statement,plan):
    """Keep a coordinated object together when only its last part gives the payer."""
    if len(list(ratios.PERCENT.finditer(statement)))>1:
        cuts=[0,*(match.end() for match in _CHANGE_JOIN.finditer(statement)),len(statement)]
        edits=[statement[left:right].strip(' ,，') for left,right in zip(cuts,cuts[1:])]
        if len(edits)>1 and all(followup.recognizes(edit,plan) and _costs(edit) and _has_period(edit)
                               and _policy_mentions(edit,plan['policies']) for edit in edits):
            return edits
    pieces=re.split(r'그리고',statement)
    if len(pieces)>1 and recognizes(pieces[-1],plan):
        if all(not re.search(_ACTION,part) and _costs(part) and _policy_mentions(part,plan['policies']) for part in pieces[:-1]):
            return [statement]
        if ratios.has_remainder(statement) and all(
                not re.search(_ACTION,part) and (ratios.has_unit(part) or ratios.has_remainder(part)) for part in pieces[:-1]):
            return [statement]
    if len(pieces)==2 and not ratios.has_unit(pieces[1]) and ratios.has_remainder(pieces[1]) and followup.recognizes(pieces[0],plan):
        return [statement]
    return pieces


def _has_period(text):
    return bool(CALENDAR_DATE.search(text) or RELATIVE_DATE.search(text) or re.search(r'\d{1,2}\s*월|전체\s*기간|남은\s*기간',text))


def _starts_period(text):
    text=text.lstrip()
    return bool(CALENDAR_DATE.match(text) or RELATIVE_DATE.match(text) or re.match(r'\d{1,2}\s*월|전체\s*기간|남은\s*기간',text))


def _has_account(text,plan):
    candidates,mentioned=grants._accounts(text,plan)
    return bool(candidates or mentioned and re.search(r'에서|으?로|대신|말고|부담',text))


def _cost_selection(text,clause,slot,policy_name=None):
    costs=_costs(text)
    subject=f'{policy_name}의 비용' if policy_name else '지급처를 바꿀 비용'
    if re.search(_COST_PART,text):
        raise PaymentQuestion(f'{subject}은 설치비·변동 운영비·고정 관리비 단위로 계산해요. 어느 비용 항목 전체를 적용할지 알려주세요.',
                              clause,slot,_COST_CHOICES)
    if not costs:
        raise PaymentQuestion(f'{subject} 항목을 알려주세요.',clause,slot,_COST_CHOICES)
    return costs


def _scope_sections(clause,spans,plan,*,accounts=False):
    """Keep date and account prefixes with the following named scope."""
    def has_field(text):
        return _has_period(text) or accounts and _has_account(text,plan)

    cuts=[0]
    for current,following in zip(spans,spans[1:]):
        left,right=current[1],following[0]
        gap=clause[left:right]
        if not has_field(gap):
            cuts.append(right)
            continue
        separators=list(_SEPARATOR.finditer(gap))
        candidates=[item for item in separators if (item[0] in (',','，','、','그리고','및')
                    or _costs(gap[:item.start()]) or re.search(_COST_PART,gap[:item.start()]))
                    and has_field(gap[item.end():]) and not _costs(gap[item.end():])]
        if separators and not gap[separators[-1].end():].strip():
            if candidates and not has_field(gap[:candidates[0].start()]):
                raise PaymentQuestion('적용 월이나 계정 뒤에 정책 구분이 한 번 더 있어요. 각 정책의 범위를 쉼표로 구분해 주세요.',clause,'wording')
            cut=separators[-1].end()
        elif candidates:
            # In “설치비와 2월과 4월 청소차”, the second conjunction belongs to the month list.
            date_cuts=[item for item in candidates if _starts_period(gap[item.end():])]
            cut=(date_cuts[0] if ratios.has_unit(gap) and date_cuts else candidates[0]).end()
        else:
            raise PaymentQuestion('정책 사이에 적용 월이나 계정이 놓여 있어요. 쉼표로 정책별 범위를 구분해 주세요.',clause,'wording')
        cuts.append(left+cut)
    return list(zip(cuts,[*cuts[1:],len(clause)],strict=True))


def _scopes(plan,clause,replies):
    """Bind costs and any local period wording before producing payment cells."""
    spans=_policy_mentions(clause,plan['policies']) if 'policy' not in replies else []
    names={row['id']:row['name'] for row in plan['policies']}
    all_policies=bool(re.search(_ALL_POLICIES,clause))
    if 'policy' in replies:
        ids=monthly.policy_reply(replies['policy'],plan['policies'])
    elif all_policies:
        ids=list(names)
    else:
        ids=list(dict.fromkeys(pid for _,_,pid in spans))
    if not ids:
        raise PaymentQuestion('어느 정책의 지급처를 바꿀까요?',clause,'policy',list(names.values()))
    if len(spans)>1:
        prefix,between,suffix=clause[:spans[0][0]],clause[spans[0][1]:spans[-1][0]],clause[spans[-1][1]:]
        if re.search(r'또는|혹은|중에서|중\s*하나|둘\s*중',between):
            if _costs(between) or re.search(_COST_PART,between):
                raise PaymentQuestion('정책별 비용이 대안으로 제시됐어요. 적용할 정책 이름과 비용 항목을 함께 알려주세요.',clause,'wording')
            raise PaymentQuestion('대상이 대안으로 적혀 있어요. 지급처를 지정할 정책을 선택해 주세요.',clause,'policy',list(names.values()))
        local_periods=_has_period(between) or _has_period(prefix) and _has_period(suffix)
        local_accounts=_has_account(between,plan) or _has_account(prefix,plan) and _has_account(suffix,plan)
        local_costs=bool(_costs(between) or re.search(_COST_PART,between)) and 'component' not in replies
        if local_costs or local_periods or local_accounts:
            if all_policies or _costs(prefix) or len(ids)!=len(spans) and not (local_periods or local_accounts):
                raise PaymentQuestion('정책마다 적용할 비용을 정책 이름 바로 뒤에 적어 주세요.',clause,'wording')
            groups=[]
            sections=_scope_sections(clause,spans,plan,accounts=local_accounts) if local_periods or local_accounts else [
                (start,spans[i+1][0] if i+1<len(spans) else len(clause)) for i,(start,_,_) in enumerate(spans)]
            multiplicity={pid:sum(other==pid for _,_,other in spans) for pid in ids}
            for number,((start,end,pid),(begin,stop)) in enumerate(zip(spans,sections,strict=True),1):
                ref=pid if multiplicity[pid]==1 else f'{pid}@{number}'
                slot=f'component:{ref}'
                quote=clause[start:stop].strip()
                subject=names[pid] if multiplicity[pid]==1 else f'{names[pid]}의 요청 {number}번'
                costs=_cost_selection(replies.get(slot,clause[end:stop]),clause,slot,subject)
                section=clause[begin:stop].strip()
                groups.append(PaymentScope([pid],costs,clause[start:end],replies.get(slot,quote),
                                           section if local_periods else None,section if local_accounts else None,ref))
            return groups
    components=_cost_selection(replies.get('component',clause),clause,'component')
    if len(ids)>1 and len(components)>1 and re.search(r'각각',clause) and 'component' not in replies:
        raise PaymentQuestion('여러 정책에 같은 비용 항목을 적용할지, 정책마다 다른 비용을 적용할지 알려주세요.',clause,'component',_COST_CHOICES)
    return [PaymentScope(ids,components)]


def _stated_years(clause,today):
    years={match['year']:match[0] for match in CALENDAR_DATE.finditer(clause)}
    for match in RELATIVE_DATE.finditer(clause):
        if match['clock_year']:
            try:year=relative_month(match,today=today,allow_year_only=True).month[:4]
            except ValueError:continue
            years[year]=match[0].strip()
    return years


def _uses_bare_month(text):
    return bool(re.search(r'\d{1,2}\s*월',text) and not (CALENDAR_DATE.search(text) or RELATIVE_DATE.search(text)
                or re.search(r'매년|해마다|전체\s*기간',text)))


def _resolve_periods(plan,clause,groups,replies,today):
    clock=months(plan['start'],plan['months'])
    names={row['id']:row['name'] for row in plan['policies']}
    years=_stated_years(clause,today)
    if len(groups)>1 and not years and len({at[:4] for at in clock})>1 and all(
            scope.period_text and _uses_bare_month(scope.period_text) for scope in groups):
        if shared:=monthly.year_reply(replies.get('year','')):
            years[shared]=replies['year']
        elif not any(key.startswith(('year:','month:')) for key in replies):
            raise PaymentQuestion('정책별 월은 확인했어요. 공통으로 적용할 연도를 알려주세요. 연도가 다르면 정책별 연도를 적어 주세요.',clause,'year')
    resolved=[]
    for scope in groups:
        scoped_suffix=f':{scope.ref}' if scope.ref else ''
        local=scope.period_text is not None or bool(scoped_suffix and any(key+scoped_suffix in replies for key in _DATE_SLOTS))
        pid=scope.policies[0]
        text=scope.period_text or clause
        suffix=scoped_suffix if local else ''
        confirmed={key:replies[key+suffix] for key in _DATE_SLOTS if key+suffix in replies}
        inputs=confirmed.copy()
        basis=[]
        inherited=None
        # A correction is a new fully qualified month for this policy's section only.
        if local and 'month' in confirmed:
            text=confirmed.pop('month')
            basis.append(dict(kind='confirmed_month',to=monthly.month_reply(text)))
        elif local and not _has_period(text) and len(years)==1:
            year,quote=next(iter(years.items()))
            if 'month_of_year' not in confirmed:
                raise PaymentQuestion(f'{names[pid]}에는 {year}년 중 어느 달을 적용할까요?',clause,'month_of_year'+suffix)
            text=confirmed['month_of_year']
            inputs['month']=text
        if local and not confirmed.get('year') and len(years)==1 and _uses_bare_month(text):
            year,quote=next(iter(years.items()))
            confirmed['year']=year+'년'
            inputs['year']=quote
            inherited=year
        if local and not inputs.get('month'):
            inputs['month']=scope.period_text or clause
        # A linked year at the start of a separate section refers to the preceding policy's year.
        linked=RELATIVE_DATE.search(text)
        if local and linked and linked['anchor_year'] and not CALENDAR_DATE.search(text[:linked.start()]) and resolved:
            previous={clock[i] for i in resolved[-1][1]}
            if len({month[:4] for month in previous})==1:
                reference=max(previous)
                try:point=relative_month(linked,today=today,cutoff=reference,allow_year_only=True)
                except ValueError:pass
                else:
                    replacement=point.month.replace('-', '년 ')+'월' if len(point.month)==7 else point.month+'년'
                    text=text[:linked.start()]+replacement+text[linked.end():]
                    basis.append(dict(point.basis,to=point.month))
                    previous_quote=resolved[-1][3].get('month')
                    if previous_quote:inputs.setdefault('year',previous_quote)
        try:indices,calendar=grants.select_months(plan,text,confirmed,today,payment=True)
        except grants.GrantQuestion as error:
            prefix=f'{names[pid]}의 지급 월을 확인할게요. ' if local else ''
            slot=error.slot+suffix if error.slot in _DATE_SLOTS else error.slot
            raise PaymentQuestion(prefix+str(error),clause,slot) from error
        if inherited:
            basis.append(dict(kind='shared_year',base=inherited,to=clock[indices[0]]))
        resolved.append((scope,indices,[*basis,*calendar],inputs))
    return resolved


def _account_selection(plan,clause,replies,scope=None):
    text=scope.account_text if scope else clause
    suffix=f':{scope.ref}' if scope else ''
    subject=next((row['name'] for row in plan['policies'] if scope and row['id'] in scope.policies),None)
    if subject and '@' in scope.ref:subject+=f" 요청 {scope.ref.rsplit('@',1)[1]}번"
    opening=f'{subject}에 ' if subject else ''
    split_key='split'+suffix
    updates={key.removeprefix(split_key+'|'):quote for key,quote in replies.items() if key.startswith(split_key+'|')}
    if ratios.has_split(text) or updates:
        if re.search(r'대신|말고|일부만|분담액',text):
            raise PaymentQuestion(opening+'최종 계정별 분담률을 합계 100%로 적어 주세요.',clause,'wording')
        try:original=ratios.parse(text,plan)
        except ValueError as error:
            original=ratios.recover_pairs(text,plan)
            if not updates:
                total=sum((value for value,_ in original.values()),Decimal())
                detail=(f'이미 확인한 {total:f}%는 보존했어요. 나머지 {100-total:f}%의 계정과 비율을 알려주세요.'
                        if 0<total<100 else str(error))
                raise PaymentQuestion(opening+detail,clause,split_key) from error
        amendments={}
        for key,quote in updates.items():
            for fid,pair in _split_reply(quote,plan).items():
                if key==(fid if pair[0] is not None else ''):
                    amendments[fid]=pair
        explicit_updates={fid:pair for fid,pair in amendments.items() if pair[0] is not None}
        residual=[fid for fid,(value,_) in amendments.items() if value is None]
        if residual:
            if any(fid in original and original[fid][0] is not None for fid in residual):
                completed={fid:pair for fid,pair in original.items() if pair[0] is not None}|explicit_updates
                if not explicit_updates or sum(value for value,_ in completed.values())!=100:
                    raise PaymentQuestion(opening+'이 계정에는 이미 확정 비율이 있어요. 남은 몫을 맡을 다른 계정이나 최종 분담률을 알려주세요.',
                                          clause,split_key)
                amendments=explicit_updates
            original={fid:pair for fid,pair in original.items() if pair[0] is not None}
        replaces_all=(amendments==explicit_updates and sum(value for value,_ in explicit_updates.values())==100)
        original=amendments if replaces_all else original|amendments
        total=sum((value for value,_ in original.values() if value is not None),Decimal())
        remaining=[fid for fid,(value,_) in original.items() if value is None]
        remaining_account=remaining[0] if len(remaining)==1 else None
        if remaining:
            stated=[value for value,_ in original.values() if value is not None]
            if not stated or total>=100 or not remaining_account:
                detail=('이미 입력한 분담률 합계가 100% 이상이에요. 계정별 최종 비율을 알려주세요.' if total>=100
                        else '다른 계정에 배정할 비율을 알려주세요. 남은 몫을 맡을 계정은 보존합니다.')
                raise PaymentQuestion(opening+detail,clause,split_key)
            original[remaining_account]=(100-total,original[remaining_account][1])
            total=Decimal(100)
        if total!=100:
            missing=(f'남은 {100-total:f}%를 부담할 계정을 알려주세요. 여러 계정으로 나누려면 각각의 비율을 적어 주세요.'
                     if total<100 else '합계가 100%가 되도록 계정별 최종 비율을 알려주세요.')
            raise PaymentQuestion(opening+f'확인한 분담률은 합계 {total:f}%예요. '+missing,clause,split_key)
        shares={fid:float(value/100) for fid,(value,_) in original.items()}
        evidence={f'ratio|{fid}':quote for fid,(_,quote) in original.items()}
        if len(shares)==1:
            quote=next(iter(evidence.values()))
            evidence={'account':quote,'share':quote}
        return shares,evidence,remaining_account
    alternative=re.split(r'대신|말고',text,maxsplit=1)
    account_text=alternative[-1]
    funds=plan['funds']
    account_key='account'+suffix
    candidate=_account_reply(replies[account_key],plan) if account_key in replies else grants._accounts(account_text,plan)[0]
    if len(candidate)>1:
        raise PaymentQuestion(opening+'서로 다른 지급처가 함께 있어요. 이 비용을 지급할 계정 하나를 선택해 주세요.',
                              clause,account_key,[row['name'] for row in candidate])
    if len(candidate)!=1:
        raise PaymentQuestion(opening+'지급할 기존 재원 계정 하나를 알려주세요.',clause,account_key,[row['name'] for row in funds])
    account=candidate[0]
    if len(alternative)>1:
        prior,_=grants._accounts(alternative[0],plan)
        if len(prior)!=1 or prior[0]['id']==account['id']:
            raise PaymentQuestion('기존 지급처와 새 지급처를 계정명으로 구분해 주세요.',clause,'wording')
    share_key='share'+suffix
    if not replies.get(share_key) and len(alternative)>1 and not re.search(_ALL,text):
        scope_name=f'{subject}의 비용' if subject else '선택한 비용'
        raise PaymentQuestion(f"{scope_name} 전액을 {account['name']}에서 지급할까요? 일부만 옮기려면 재원별 최종 분담을 알려주세요.",
                              clause,share_key,[_ALL_REPLY])
    evidence={}
    if account_key in replies or scope:
        evidence['account']=replies.get(account_key,account_text.strip())
    if share_key in replies:
        evidence['share']=replies[share_key]
    elif scope:
        evidence['share']=text
    return {account['id']:1.},evidence,None


def entry_shares(entry):
    return entry['shares'] if 'shares' in entry else {entry['account']:1.}


def _values(entry):
    if 'shares' in entry:
        values={'_policy':', '.join(entry['policies']),'_cost':', '.join(entry['components']),
                '_period':', '.join(entry['months']),**{f'_ratio:{fid}':share for fid,share in entry['shares'].items()}}
        if 'delta_points' in entry.get('share_change',{}):
            values['_delta_points']=entry['share_change']['delta_points']
    else:
        values={'_account':entry['account'],'_policy':', '.join(entry['policies']),'_cost':', '.join(entry['components']),
                '_period':', '.join(entry['months']),'_share':1.}
    change=entry.get('share_change',{})
    if source_months:=change.get('copy_from'):
        values['_copy_period']=', '.join(source_months)
        if change.get('copy_policy'):
            values.update(_copy_policy=change['copy_policy'],_copy_cost=change['copy_cost'])
    return values


def current(plan):
    saved=plan['provenance'].get(PAYMENT_EDITS,{})
    if not saved:return {}
    clock={at:i for i,at in enumerate(months(plan['start'],plan['months']))}
    assignments=_assignments(plan)
    visible={}
    covered=set()
    for key,entry in reversed(list(saved.items())):
        rate=tuple(sorted(entry_shares(entry).items()))
        kept=defaultdict(list)
        count=0
        for pid in entry['policies']:
            for cost in entry['components']:
                for at in entry['months']:
                    cell=pid,cost,clock.get(at)
                    if cell not in covered and assignments.get(cell)==rate:
                        kept[pid,cost].append(at)
                        covered.add(cell)
                        count+=1
        if count==len(entry['policies'])*len(entry['components'])*len(entry['months']):
            visible[key]=entry
        else:
            for (pid,cost),selected in kept.items():
                partial=dict(entry,policies=[pid],components=[cost],months=selected,
                             calendar=[basis for basis in entry['calendar'] if basis['to'] in selected])
                visible[entry_key(plan,partial)]=partial
    return dict(reversed(list(visible.items())))


def prune(plan):
    if PAYMENT_EDITS in plan['provenance']:plan['provenance'][PAYMENT_EDITS]=current(plan)


def input_values(plan):
    payments={key+slot:value for key,entry in current(plan).items() for slot,value in _values(entry).items()}
    return payments|undo.input_values(plan)


def entry_key(plan,entry):
    return (f"pathway_payment:{plan['region']}:{plan['start']}:"
            f"{','.join(entry['policies'])}:{','.join(entry['components'])}:{','.join(entry['months'])}")


def _eligible_accounts(plan,scopes):
    finance=plan['financing']
    policy_ids={pid for scope in scopes for pid in scope.policies}
    components={cost for scope in scopes for cost in scope.components}
    return [row for row in plan['funds'] if policy_ids<=set(finance['eligibility'][row['id']])
            and components<=set(finance['eligible_components'][row['id']])]


def apply(plan,clause,*,replies=None,today):
    if plan.get('schema')==5:
        from clicomap.planning.policy_pathways_v5 import legacy,preserve

        updated,rows,entries,cells=apply(legacy(plan),clause,replies=replies,today=today)
        return preserve(plan,updated),rows,entries,cells
    changing_share=followup.recognizes(clause,plan)
    condition_words=ratios.UNREGISTERED_ACCOUNT.sub('',clause) if ratios.has_split(clause) else clause
    if re.search(r'가동률|참여율|교부액|이체|이관|감축\s*목표|최소|최대|않|제외|약\s*\d|(?:이상|이하|미만|초과|이내|이쪽|저쪽)',condition_words) or (
            re.search(r'분할|나눠|일부',clause) and not ratios.has_split(clause)):
        raise PaymentQuestion('비용별 지급처와 다른 조건 변경을 구분해 주세요. 지급처로 지정할 계정과 해당 비용 항목을 알려주세요.',clause,'wording')
    from .extraction_grounding import MONEY_NUM

    if re.search(rf'{MONEY_NUM}\s*원',clause) or ratios.invalid_syntax(followup.POINT.sub('',clause) if changing_share else clause):
        raise PaymentQuestion('계정별 분담에는 0~100%의 확정 비율을 적어 주세요. 고정 원화 지급액은 별도 조건입니다.',clause,'wording')
    replies=replies or {}
    amendments=followup.resolve(plan,clause,replies,today) if changing_share else []
    if amendments:
        scopes=[PaymentScope(edit.policies,edit.components,account_text=clause) for edit in amendments]
        accounts=[(edit.shares,edit.evidence,edit.remaining_account) for edit in amendments]
        groups=[(scope,edit.indices,edit.calendar,edit.scope_quotes) for scope,edit in zip(scopes,amendments,strict=True)]
    else:
        scopes=_scopes(plan,clause,replies)
        common=None if all(scope.account_text for scope in scopes) else _account_selection(plan,clause,replies)
        accounts=[_account_selection(plan,clause,replies,scope) if scope.account_text else common for scope in scopes]
        groups=_resolve_periods(plan,clause,scopes,replies,today)
    revised=promote(plan)
    finance=revised['financing']
    names={row['id']:row['name'] for row in plan['policies']}
    common_scopes=[scope for scope in scopes if not scope.account_text]
    common_eligible=_eligible_accounts(revised,common_scopes) if common_scopes else []
    chosen={}
    all_funds={row['id']:row['name'] for row in revised['funds']}
    existing=_assignments(revised)
    for position,((scope,indices,_,_),(shares,_,_)) in enumerate(zip(groups,accounts,strict=True),1):
        amendment=amendments[position-1] if amendments else None
        copying=bool(amendment and amendment.change.get('copy_from'))
        eligible=_eligible_accounts(revised,[scope]) if scope.account_text else common_eligible
        ineligible={fid for fid,value in shares.items() if value>0}-{row['id'] for row in eligible}
        if ineligible:
            if not eligible:
                prompt=('해당 정책·비용에 사용할 수 있는 계정이 등록돼 있지 않아요. 정책 또는 비용 범위를 확인해 주세요.' if scope.account_text
                        else '이 정책·비용을 모두 지급할 수 있는 공통 계정이 없어요. 정책마다 사용할 계정을 지정해 주세요.')
                raise PaymentQuestion(prompt,clause,'wording')
            field='split' if len(shares)>1 else 'account'
            slot=f'{field}:{scope.ref}' if scope.account_text else field
            if amendment:
                if not copying and ineligible=={amendment.remaining_account}:
                    slot=f'revision_remaining:{position}' if len(amendments)>1 else 'revision_remaining'
                else:
                    slot='wording'
            label=', '.join(dict.fromkeys(names[pid] for item in ([scope] if scope.account_text else common_scopes) for pid in item.policies))
            fund_names=', '.join(all_funds[fid] for fid in sorted(ineligible))
            prompt=f"{fund_names}의 사용 범위에 {label}의 해당 비용이 포함되지 않아요. 범위에 맞는 지급 계정을 알려주세요."
            raise PaymentQuestion(prompt,clause,slot,[row['name'] for row in eligible])
        cells={(pid,cost,index) for pid in scope.policies for cost in scope.components for index in indices}
        shares_key=tuple(sorted(shares.items()))
        if copying and any(existing.get(cell,shares_key)!=shares_key for cell in cells):
            raise PaymentQuestion('추가할 월에 이미 다른 분담률이 있어요. 다른 월을 선택하거나 적용할 최종 비율을 알려주세요.',
                                  clause,'extension_month')
        if any(cell in chosen and chosen[cell]!=shares_key for cell in cells):
            raise PaymentQuestion('같은 정책의 같은 비용·월에 지급 계정이 겹쳐요. 해당 기간의 최종 계정 하나를 알려주세요.',clause,'wording')
        chosen.update(dict.fromkeys(cells,shares_key))
    cells=set(chosen)
    declared=[rule for rule in finance['matching'] if not is_payment_rule(rule)]
    if any(cells & _cells(rule) for rule in declared):
        raise PaymentQuestion('이 정책·비용·기간에는 기존 매칭 조건이 있어요. 매칭을 유지할 수 있는 다른 대상 또는 기간을 알려주세요.',clause,'wording')
    if any(row['payment_krw']>0 and (cell:=(row['policy'],row['component'],row['month'])) in chosen
           and not dict(chosen[cell]).get(row['fund']) for row in finance['fixed_allocations']):
        raise PaymentQuestion('해당 비용에는 다른 계정에 확정 지급액이 있어요. 확정되지 않은 기간으로 알려주세요.',clause,'wording')
    assignment=existing|chosen
    finance['matching']=[*declared,*_compact_rules(assignment)]
    clock=months(plan['start'],plan['months'])
    entries=[]
    rows=[]
    for position,((scope,indices,calendar,period_inputs),(shares,account_inputs,remaining_account)) in enumerate(zip(groups,accounts,strict=True)):
        amendment=amendments[position] if amendments else None
        ids,costs=scope.policies,scope.components
        selected_months=[clock[i] for i in indices]
        entry=dict(name='·'.join(all_funds[fid] for fid in shares),policies=ids,components=costs,calendar=calendar,months=selected_months)
        if len(shares)==1:entry['account']=next(iter(shares))
        else:entry.update(shares=shares,account_names={fid:all_funds[fid] for fid in shares})
        if remaining_account:entry['remaining_share_account']=remaining_account
        key=entry_key(plan,entry)
        scope_replies={key:value for key,value in replies.items() if key in ('policy','component')}
        scope_replies.update(account_inputs)
        scope_replies.update(period_inputs)
        if scope.policy_quote:
            entry['policy_label']=names[ids[0]]
            scope_replies.update(policy=scope.policy_quote,component=scope.cost_quote)
        labels={'_account':'선택한 지급 계정','_policy':'대상 정책','_cost':'해당 비용 항목','_period':'적용 월','_share':'비용별 전액 지급 조건'}
        roles={'_account':('account',),'_policy':('policy',),'_cost':('component',),'_period':('month','year','month_of_year'),'_share':('share',)}
        if amendment:
            entry['share_change']=amendment.change
            entry['policy_label']=', '.join(names[pid] for pid in ids)
            labels['_delta_points']='기존 분담률의 증감 (%p)'
            roles['_delta_points']=()
            for axis in ('_policy','_cost','_period'):
                labels[axis]+=' · 기존 지급 조건에 연결'
            if amendment.change.get('copy_from'):
                labels['_copy_period']='분담률을 가져온 기존 적용 월'
                roles['_copy_period']=('source_month','source_year')
                if amendment.change.get('copy_policy'):
                    labels.update(_copy_policy='분담률을 가져온 기존 정책',_copy_cost='분담률을 가져온 기존 비용')
                    roles.update(_copy_policy=('source_policy',),_copy_cost=('source_component',))
        if 'shares' in entry:
            labels.update({f'_ratio:{fid}':f'{all_funds[fid]} 분담 비율' for fid in shares})
            roles.update({f'_ratio:{fid}':(f'ratio|{fid}',) for fid in shares})
        if remaining_account:
            suffix=f'_ratio:{remaining_account}'
            copied=amendment and amendment.change.get('copy_from')
            labels[suffix]=f'{all_funds[remaining_account]} 잔여 분담률'+(' (이전 비율 적용)' if copied else '(계산값)')
            roles[suffix]+=tuple(f'ratio|{fid}' for fid in shares if fid!=remaining_account)
        label=entry['name']+(' · '+entry['policy_label'] if scope.policy_quote else '')
        rows.extend(grants.source_rows(key,label,_values(entry),labels,roles,clause,scope_replies))
        entries.append((key,entry))
    records=revised['provenance'].setdefault(PAYMENT_EDITS,{})
    for key,entry in reversed(entries):
        records.pop(key,None)
        records[key]=entry
    return revised,rows,[entry for _,entry in entries],cells
