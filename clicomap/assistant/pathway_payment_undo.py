"""Restore or remove scoped payment rules using completed calculation records."""

from dataclasses import dataclass
from collections import defaultdict
from math import fsum
import re

from clicomap.planning.documents import fingerprint
from clicomap.planning.financing_contracts import is_payment_rule, promote
from clicomap.planning.pathway_service import months

from . import pathway_existing_grants as grants
from .conversation_state import result_revision, suspended_calculation


AUDIT = 'conversation_payment_undo'
_RESTORE = re.compile(r'되돌|원래(?:대로|로)|이전\s*(?:조건|비율|분담률)로|복원|원상\s*복구|(?:변경|수정|추가)\s*취소')
_REMOVE = re.compile(r'빼\s*(?:줘|주|도)|삭제|해제|없애|지워|제거')
_SUBJECT = re.compile(r'분담|부담률|지급처|지급\s*(?:비율|조건|규칙)|재원\s*배분')
_LATEST = re.compile(r'방금|직전|마지막|가장\s*최근')
_PLURAL = re.compile(r'모두|전부|한꺼번에|각각|(?:두|세|네|\d+\s*개)\s*정책')
_COUNT = re.compile(r'(한|두|세|네|\d+\s*개)\s*정책')
_COMPETING = re.compile(r'또는|혹은|중\s*하나|말고|아니라|(?:하지|돌리지|빼지|없애지|지우지)\s*(?:마|않)')


@dataclass(frozen=True)
class Query:
    policies: set[str]
    costs: set[str]
    periods: set[str] | None
    quotes: dict[str, str]


def mode(text):
    if not _SUBJECT.search(text):
        return None
    if re.search(r'어떻게|방법|뜻|이유|원리|기록(?:을)?\s*보여',text):
        return None
    if _RESTORE.search(text):
        return 'restore'
    if _REMOVE.search(text):
        return 'remove'
    return None


def _signature(plan):
    return (plan['region'],plan['start'],sorted((row['id'],row['name'],row['pool']) for row in plan['policies']))


def _plan(result):
    return result.get('document',{}).get('request') if result.get('kind')=='pathway' else None


def _rules(plan):
    from .pathway_payment_edits import _assignments

    clock=months(plan['start'],plan['months'])
    return {(pid,cost,clock[index]):shares for (pid,cost,index),shares in _assignments(plan).items()}


def _checked(entry):
    result=entry['result']
    if result.get('seal')!=fingerprint({key:value for key,value in result.items() if key!='seal'}):
        raise ValueError('저장된 계산 기록이 일치하지 않아 이전 분담률을 확인할 수 없어요.')
    return result


def _timeline(state,plan):
    if not state:
        return []
    if state.get('result'):
        anchor=dict(revision=result_revision(state),result=state['result'])
    else:
        anchor=suspended_calculation(state)
    if not anchor or not (active:=_plan(anchor['result'])) or _signature(active)!=_signature(plan) or _rules(active)!=_rules(plan):
        return []
    checkpoints={item['revision']:item for item in state.get('history',()) if item['revision']<anchor['revision']}
    selected=[anchor]
    newer=active
    for _,entry in sorted(checkpoints.items(),reverse=True):
        if not (record:=_plan(entry['result'])) or _signature(record)!=_signature(plan):
            break
        if not _rules(newer) and not newer['provenance'].get(AUDIT) and _rules(record):
            break
        selected.append(entry)
        newer=record
    return selected


def _query(plan,clause,replies,today):
    from .pathway_payment_edits import PaymentQuestion, _costs, _has_period, _policy_mentions

    policies={pid for _,_,pid in _policy_mentions(clause,plan['policies'])}
    costs=set(_costs(clause))
    clock=months(plan['start'],plan['months'])
    quotes={}
    if _COMPETING.search(clause):
        raise PaymentQuestion('되돌리거나 해제할 정책·비용·월을 하나의 조건으로 알려주세요.',clause,'wording')
    if reply:=replies.get('revision_scope:policy'):
        picked={pid for _,_,pid in _policy_mentions(reply,plan['policies'])}
        if policies and not picked<=policies:
            raise PaymentQuestion('앞서 지정한 정책 범위에서 골라 주세요.',clause,'revision_scope')
        policies=picked
        quotes['policy']=reply
    if reply:=replies.get('revision_scope:component'):
        picked=set(_costs(reply))
        if costs and not picked<=costs:
            raise PaymentQuestion('앞서 지정한 비용 항목 안에서 골라 주세요.',clause,'revision_scope')
        costs=picked
        quotes['component']=reply
    year=replies.get('revision_scope_year')
    if year:
        quotes['year']=year
    period_words=replies.get('revision_scope:month')
    if period_words:
        quotes['month']=period_words
    def calendar(text):
        if not _has_period(text):
            return None
        try:
            indices,_=grants.select_months(dict(plan,frozen_months=0),text,{'year':year} if year else {},today,payment=True)
        except grants.GrantQuestion as issue:
            slot='revision_scope_year' if issue.slot=='year' else 'revision_scope'
            raise PaymentQuestion(str(issue),clause,slot) from issue
        return {clock[index] for index in indices}

    periods=calendar(clause)
    if period_words:
        picked=calendar(period_words)
        if periods and not picked<=periods:
            raise PaymentQuestion('앞서 지정한 지급 월 안에서 골라 주세요.',clause,'revision_scope')
        periods=picked
    return Query(policies,costs,periods,quotes)


def _matches(cell,query):
    pid,cost,month=cell
    return ((not query.policies or pid in query.policies) and (not query.costs or cost in query.costs)
            and (query.periods is None or month in query.periods))


def _recent_change(timeline,query,clause):
    """Find the last applicable transition, including its exact before-image."""
    for after,before in zip(timeline,timeline[1:]):
        prev=_plan(before['result'])
        curr=_plan(after['result'])
        left,right=_rules(prev),_rules(curr)
        changed={cell for cell in left.keys()|right.keys() if left.get(cell)!=right.get(cell)}
        if changed and (_LATEST.search(clause) or any(_matches(cell,query) for cell in changed)):
            _checked(before)
            _checked(after)
            return before,after,left,right,changed
    return None


def current(plan):
    audit=plan['provenance'].get(AUDIT,())
    if not audit:
        return []
    actual=_rules(plan)
    clock=set(months(plan['start'],plan['months']))
    policies={row['id'] for row in plan['policies']}
    return [row for row in audit if row['policy'] in policies and all(
        at in clock and dict(actual.get((row['policy'],row['cost'],at),()))==row['after'] for at in row['months'])]


def _id(plan,row):
    return f"pathway_payment_undo:{plan['region']}:{plan['start']}:{row['policy']}:{row['cost']}:{','.join(row['months'])}"


def _values(row):
    values=dict(_action=row['action'],_policy=row['policy'],_component=row['cost'],_period=', '.join(row['months']))
    for fid,value in row['after'].items():
        values[f'_restored:{fid}']=value
    return values


def input_values(plan):
    return {_id(plan,row)+slot:value for row in current(plan) for slot,value in _values(row).items()}


def _select_cells(candidates,query,clause,replies,names):
    from .pathway_payment_edits import COST_NAMES, PaymentQuestion

    by_scope={}
    for pid,cost,month in sorted(candidates):
        by_scope.setdefault((pid,cost),[]).append(month)
    choices=[f"{names[pid]} · {COST_NAMES[cost]} · {', '.join(periods)}" for (pid,cost),periods in by_scope.items()]
    count=_COUNT.search(clause)
    exact_count=None
    if count:
        word=count[1]
        exact_count=int(word.split('개')[0]) if word[0].isdigit() else {'한':1,'두':2,'세':3,'네':4}[word]
    if reply:=replies.get('revision_scope:choice'):
        m=re.match(r'\d+',reply)
        if m and exact_count in (None,1) and 1<=int(m[0])<=len(choices):
            pair=list(by_scope)[int(m[0])-1]
            query.quotes.update({role:reply for role in ('policy','component','month') if role not in query.quotes})
            return {(*pair,month) for month in by_scope[pair]}
    named_policies={pid for pid,_ in by_scope}
    if query.periods and not query.periods<={month for _,_,month in candidates}:
        raise PaymentQuestion('지정한 월 중 일부에 맞는 지급 기록이 없어요. 되돌릴 월을 확인해 주세요.',clause,'wording')
    if query.policies and not query.policies<=named_policies:
        raise PaymentQuestion('지정한 정책에 맞는 지급 변경을 모두 찾지 못했어요. 정책을 확인해 주세요.',clause,'wording')
    if exact_count is not None and len(named_policies)!=exact_count:
        slot='revision_scope' if 0<exact_count<len(named_policies) else 'wording'
        raise PaymentQuestion('지정한 정책 수와 확인된 지급 기록이 달라요. 되돌릴 정책을 골라 주세요.',clause,slot,choices)
    authorized_group=bool(_PLURAL.search(clause) or len(query.policies)>1 or _LATEST.search(clause))
    if len(by_scope)>1 and not authorized_group and not (len(named_policies)==1 and query.costs):
        raise PaymentQuestion('어느 지급 조건을 되돌리거나 해제할까요? 정책 또는 비용 항목을 알려주세요.',
                              clause,'revision_scope',choices)
    return candidates


def _revive(plan,prior,selected,restored):
    from .pathway_payment_edits import PAYMENT_EDITS, current as payment_records, entry_key, entry_shares

    receipts=plan['provenance'].setdefault(PAYMENT_EDITS,{})
    for entry in payment_records(prior).values():
        rates=entry_shares(entry)
        for pid in entry['policies']:
            for cost in entry['components']:
                picked=[month for month in entry['months'] if (pid,cost,month) in selected
                        and dict(restored.get((pid,cost,month),()))==rates]
                if picked:
                    names={row['id']:row['name'] for row in plan['policies']}
                    restored_entry=dict(entry,policies=[pid],components=[cost],months=picked,policy_label=names[pid],
                                        calendar=[basis for basis in entry['calendar'] if basis['to'] in picked])
                    key=entry_key(plan,restored_entry)
                    receipts.pop(key,None)
                    receipts[key]=restored_entry


def apply(plan,clause,*,today,replies,state):
    from .pathway_payment_edits import COST_NAMES, PaymentQuestion, _cells, _compact_rules, current as payment_records
    from .pathway_payment_followup import FOCUS

    if plan.get('schema')==5:
        from clicomap.planning.policy_pathways_v5 import legacy,preserve

        updated,rows,notes,cells=apply(legacy(plan),clause,today=today,replies=replies,state=state)
        return preserve(plan,updated),rows,notes,cells
    action=mode(clause)
    if re.search(r'의무\s*매칭|법정\s*분담|실제\s*지급|교부액|총\s*예산|가동률',clause):
        raise PaymentQuestion('사용자가 지정한 지급 조건과 다른 변경은 구분해서 알려주세요.',clause,'wording')
    timeline=_timeline(state,plan)
    if not timeline:
        raise PaymentQuestion('현재 조건과 일치하는 저장 계산 기록이 필요해요. 이 계획을 다시 계산한 뒤 요청해 주세요.',clause,'wording')
    active=_checked(timeline[0])
    query=_query(plan,clause,replies or {},today)
    actual=_rules(plan)
    prior,restored=None,{}
    referenced=action=='restore' or bool(_LATEST.search(clause) or re.search(r'추가한|추가했던',clause))
    if referenced:
        transition=_recent_change(timeline,query,clause)
        if not transition:
            raise PaymentQuestion('되돌리거나 해제할 지급 변경의 전후 기록을 확인할 수 없어요.',clause,'wording')
        before,after,left,right,changed=transition
        prior=_plan(before['result'])
        if action=='restore' and _plan(after['result'])['provenance'].get(AUDIT)!=prior['provenance'].get(AUDIT):
            raise PaymentQuestion('해당 변경은 이미 되돌리거나 해제한 기록입니다. 다시 적용할 비율을 알려주세요.',clause,'wording')
        candidates={cell for cell in changed if _matches(cell,query)}
        if action=='remove':
            candidates={cell for cell in candidates if cell in right and cell not in left}
        changed_later=set()
        for newer,older in zip(timeline,timeline[1:]):
            if newer['revision']==after['revision']:
                break
            new,old=_rules(_plan(newer['result'])),_rules(_plan(older['result']))
            changed_later.update(cell for cell in new.keys()|old.keys() if new.get(cell)!=old.get(cell))
        if candidates & changed_later or any(actual.get(cell)!=right.get(cell) for cell in candidates):
            raise PaymentQuestion('그 지급 조건은 이후에 다시 바뀌었어요. 현재 유지할 최종 비율을 알려주세요.',clause,'wording')
        if action=='restore':
            restored={cell:left[cell] for cell in candidates if cell in left}
    else:
        candidates={cell for cell in actual if _matches(cell,query)}
    if not candidates:
        raise PaymentQuestion('지정한 범위에 해당하는 지급 변경이 없어요. 정책·비용·월을 확인해 주세요.',clause,'wording')

    names={row['id']:row['name'] for row in plan['policies']}
    selected=_select_cells(candidates,query,clause,replies or {},names)
    # A partition is a complete constraint. Removing one account needs new shares for the rest.
    if accounts:=grants._accounts(clause,plan)[0]:
        selected_accounts={row['id'] for row in accounts}
        residual={(pid,cost,at):record.get('remaining_share_account') for record in payment_records(plan).values()
                  for pid in record['policies'] for cost in record['components'] for at in record['months']}
        def exact_subset(cell):
            before,after=dict(actual.get(cell,())),dict(restored.get(cell,()))
            if before.keys()!=after.keys():
                return False
            changed={fid for fid in before if before[fid]!=after[fid]}
            allowed=set(before) if len(before)==2 else selected_accounts|{residual.get(cell)}
            return selected_accounts<=changed<=allowed

        if action=='remove' or not all(exact_subset(cell) for cell in selected):
            raise PaymentQuestion('계정 하나만 바꾸려면 다른 계정의 분담도 정해야 해요. 전체 비용 조건을 되돌리거나 최종 분담률을 알려주세요.',
                                  clause,'wording')

    clock={month:index for index,month in enumerate(months(plan['start'],plan['months']))}
    if any(at not in clock or clock[at]<plan['frozen_months'] for _,_,at in selected):
        raise PaymentQuestion('지급이 확정된 과거 월은 유지합니다. 변경할 미래 월을 알려주세요.',clause,'revision_scope')
    revised=promote(plan)
    finance=revised['financing']
    declared=[rule for rule in finance['matching'] if not is_payment_rule(rule)]
    cells={(pid,cost,clock[at]) for pid,cost,at in selected}
    if any(cells & _cells(rule) for rule in declared):
        raise PaymentQuestion('지정한 월에 기존 의무 매칭 조건이 있어요. 해당 조건은 유지합니다.',clause,'wording')
    for pid,cost,at in selected:
        shares=dict(restored.get((pid,cost,at),()))
        if any(fid not in finance['eligibility'] or part>0 and (pid not in finance['eligibility'][fid] or cost not in finance['eligible_components'][fid])
               for fid,part in shares.items()):
            raise PaymentQuestion('당시 지급 계정의 현재 사용 범위가 달라요. 사용 가능한 계정의 최종 비율을 알려주세요.',clause,'wording')
        if shares and any(row['payment_krw']>0 and (row['policy'],row['component'],row['month'])==(pid,cost,clock[at])
                          and not shares.get(row['fund']) for row in finance['fixed_allocations']):
            raise PaymentQuestion('이전 비율을 복원하면 확정 지급과 충돌해요. 확정 내역을 유지합니다.',clause,'wording')
    merged={**{cell:shares for cell,shares in actual.items() if cell not in selected},
            **{cell:restored[cell] for cell in selected if cell in restored}}
    finance['matching']=[*declared,*_compact_rules({(pid,cost,clock[at]):shares for (pid,cost,at),shares in merged.items()})]
    if prior:
        _revive(revised,prior,selected,restored)
    revised['provenance'][FOCUS]=[key for key,entry in payment_records(revised).items() if any(
        (pid,cost,at) in selected for pid in entry['policies'] for cost in entry['components'] for at in entry['months'])]

    # Group cells only when both partitions match. Each row can then show one exact formula.
    grouped={}
    for pid,cost,at in sorted(selected):
        grouped.setdefault((pid,cost,actual.get((pid,cost,at),()),restored.get((pid,cost,at),())),[]).append(at)
    rows=[]
    notes=[]
    audit=[]
    for (pid,cost,old,new),periods in grouped.items():
        comparison=allocation_totals(active['document'],pid,cost,periods)
        row=dict(action=action,policy=pid,cost=cost,months=periods,before=dict(old),after=dict(new),
                 comparison_revision=timeline[0]['revision'],comparison_paid=fsum(comparison.values()),
                 comparison_accounts=comparison)
        if prior:
            row['restore_revision']=before['revision']
        audit.append(row)
        verb='이전 분담률 복원' if new else '사용자 지정 분담 해제'
        scope=f"{names[pid]} · {COST_NAMES[cost]} · {', '.join(periods)}"
        notes.append(f'{scope} {verb}')
        roles=dict(_action=(),_policy=('policy',),_component=('component',),_period=('month','year'))
        labels=dict(_action=verb,_policy='대상 정책',_component='대상 비용',_period='변경할 지급 월')
        for fid in row['after']:
            roles[f'_restored:{fid}']=()
            labels[f'_restored:{fid}']=next(fund['name'] for fund in revised['funds'] if fund['id']==fid)+' 복원 비율'
        rows.extend(grants.source_rows(_id(plan,row),scope,_values(row),labels,roles,clause,query.quotes))
    revised['provenance'][AUDIT]=audit
    return revised,rows,notes,cells


def allocation_totals(doc,pid,cost,periods):
    positions={index for index,row in enumerate(doc['monthly']) if row['month'] in periods}
    amounts=defaultdict(list)
    for row in doc['allocation_ledger']:
        if (row['policy'],row['component'])==(pid,cost) and row['month'] in positions:
            amounts[row['fund']].append(row['payment_krw'])
    return {fid:fsum(values) for fid,values in sorted(amounts.items())}
