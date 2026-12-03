"""Resume an emission and cost model from a confirmed regional assessment."""
from copy import deepcopy
import math
import re

from . import policy_assessment_handoff as handoff
from . import policy_assessment_operations as operations
from . import policy_assessment_calendar as vehicle_calendar
from . import policy_assessment_pair_calendar as pair_calendar
from . import policy_assessment_effects as effects
from .conversation_state import archive_result, retain_turn
from .extraction_grounding import ALIASES, number_value

_ANCHOR = re.compile(r'원래|기존|이전|앞선|아까|같은\s*(?:조건|기간|지역)|그\s*조건|방금\s*바꾼|실행\s*계획')
_RECALCULATE = re.compile(r'재계산|다시\s*(?:계산|비교|산출|구해|봐|보여)|돌아가|되돌아가|반영|계산해|산출해')
_RESULT = re.compile(r'배출량?|감축|비용|사업비|지출|공공\s*지원|수량|집행비')
_BUDGET_MONTH = re.compile(r'(?:(?:교부|배정)\s*월(?:은|는)?\s*)?(20\d{2})\s*(?:년\s*|[-.])(0?[1-9]|1[0-2])\s*(?:월)?\s*(?:에|로|으로|이에요|입니다)?[.!]?')
_DURATION = re.compile(r'(\d{1,3}|한|두|세|네|다섯)\s*(개월|년|달)(?:간|\s*동안)?')
_PENDING = 'assessment_return_pending'
_TRACE = 'assessment_return'
_SUPPORT_SCOPE = '공공지원금 기준으로 계산'
_CANCEL = '재계산 취소'
_DIRECT_PAIR = re.compile(r'바꿔|옮겨|변경(?:해|하자|할게)|수정(?:해|하자|할게)|적용해|시행해|운영해|빼\s*줘|제외해|해제')

class ReturnQuestion(ValueError):
    def __init__(self, message, step=None, choices=()):
        super().__init__(message)
        self.step = step
        self.choices = choices


def _requested(text):
    from .regional_iam_conversation import CONCENTRATION_FOCUS, HEALTH_OUTCOME
    from .decision_context import wants_metric
    from .capacity_intake import extract

    if handoff.NEW_CASE.search(text) or not _RECALCULATE.search(text):
        return False
    if wants_metric(text,CONCENTRATION_FOCUS+'|'+HEALTH_OUTCOME):
        return False
    if extract(text)[1]['count_purpose']:
        return False
    return bool(_RESULT.search(text) and (_ANCHOR.search(text) or re.search(r'다시|재계산',text))
                or re.search(r'실행\s*계획.*(?:돌아가|재계산)',text))


def _direct_pair(state,text):
    from .regional_iam_conversation import requests_assessment

    if (state.get('route')!='comparison' or not state.get('result') or not _DIRECT_PAIR.search(text)
            or requests_assessment(text)):
        return None
    source=handoff.prior_plan(state)
    if not source or not source.get('pair_calendar'):
        return None
    context={}
    handoff.seed(context,source)
    return context if pair_calendar.recognizes(context,text,include_costs=False) else None


def _hold(state,text,context,pending,message,*,step=None,choices=()):
    answer = retain_turn(state,text,message)
    answer['clarification'] = dict(prompt=message,choices=list(choices),reason='배출·비용 계산에 적용할 조건을 확인합니다.')
    answer['fields'][_PENDING] = dict(pending,context=context,step=step)
    return answer


def _duration(context):
    period = context.get('period',())
    if len(period) != 1 or not (match := _DURATION.fullmatch(period[0].strip())):
        return None
    colloquial = {'한':1,'두':2,'세':3,'네':4,'다섯':5}
    return (colloquial.get(match[1]) or int(match[1])) * (12 if match[2]=='년' else 1)


def _budget(context):
    target = context['handoff_target']
    if not target.get('budget_changed'):
        return None
    amount = target.get('budget_krw')
    if amount is None:
        text = context['handoff_literals']['budget']['value']
        amount = number_value(text.rstrip().removesuffix('원'))
    if not math.isfinite(amount) or amount<0 or amount!=int(amount):
        raise ReturnQuestion('적용할 총예산을 0원 이상의 정수로 알려주세요.','scope')
    return int(amount)


def _change_budget(plan,amount,month):
    from clicomap.planning.pathway_service import months
    from .pathway_monthly_edits import set_budget

    clock = months(plan['start'],plan['months'])
    budget = plan['budget_krw']
    active = [index for index,value in enumerate(budget) if value]
    if amount==sum(budget):
        return None
    if month:
        if month not in clock:
            raise ReturnQuestion('평가 기간에 포함된 교부 월 하나를 알려주세요.','budget_month')
        index = clock.index(month)
    elif len(active)==1:
        index = active[0]
    else:
        raise ReturnQuestion(f'총예산을 {amount:,}원으로 바꾸려면 어느 한 달의 교부액을 조정할까요? '
                             '다른 월의 교부액은 유지합니다. 연도와 월을 알려주세요.','budget_month')
    if index<plan['frozen_months']:
        raise ReturnQuestion('해당 월의 지급이 확정됐어요. 총예산 변경분을 반영할 미래 교부 월을 알려주세요.','budget_month')
    after = budget[index]+amount-sum(budget)
    if after<0:
        raise ReturnQuestion('그 월의 교부액만으로는 입력한 총예산까지 줄일 수 없어요. '
                             '다른 월을 고르거나 월별 교부액을 실행계획에서 지정해 주세요.','budget_month')
    before = budget[index]
    try:
        set_budget(plan,[index],after)
    except ValueError as error:
        raise ReturnQuestion(str(error)+' 재원별 교부 조건은 실행계획의 입력표에서 수정할 수 있습니다.') from None
    return dict(month=clock[index],before=before,after=after,other=sum(budget)-after)


def _resize_pathway(plan,context,pending):
    from .pathway_horizon import HorizonQuestion, resize

    count = _duration(context)
    if count is None:
        raise ReturnQuestion('계획의 시작 월을 유지한다면 총 몇 개월로 계산할까요? 시작 월도 바꿔야 한다면 실행계획에서 새 달력과 단가를 확인해 주세요.','scope')
    if count==plan['months']:
        return plan
    if plan.get('schema',1)>=3:
        raise ReturnQuestion('재원 계정이 있는 계획은 새 기간의 교부액·확정 지급·소멸 월을 함께 확인해야 해요. 평가 기간을 실행계획 입력표에서 바꿀 수 있습니다.')
    try:
        return resize(plan,'평가 기간 '+str(count)+'개월\n'+'\n'.join(pending.get('horizon',())))
    except HorizonQuestion as error:
        raise ReturnQuestion(str(error),'horizon',error.choices) from None


def _subset_pathway(plan,selected):
    if not selected:
        raise ReturnQuestion('기존 실행계획에 연결할 정책 후보를 알려주세요.','scope')
    removed = [item for item in plan['policies'] if item['id'] not in selected]
    if not removed:
        return
    if (plan['frozen_months'] or plan.get('schema',1)>=3 or plan['rules'] or plan['observations']
            or any(item['existing'] for item in removed) or plan['provenance'].get('support_windows')):
        raise ReturnQuestion('후보에서 뺄 정책이 기존 설치분 또는 재원·실행 제약과 연결돼 있어요. '
                             '실행계획에서 해당 정책의 확정 실적과 재원 조건을 확인한 뒤 후보를 변경할 수 있습니다.')
    plan['policies'] = [item for item in plan['policies'] if item['id'] in selected]
    pools = {item['pool'] for item in plan['policies']}
    plan['source_limits'] = [item for item in plan['source_limits'] if item['pool'] in pools]


def _meta(context,request_text,state):
    from .decision_context import wants_metric

    source = context['policy_handoff']
    pollutants = [name for name,pattern in ALIASES.items() if wants_metric(request_text,pattern)]
    return dict(source_revision=source['revision'],source_kind=source['kind'],source_seal=source['seal'],
                from_assessment_revision=(state.get('result_revision') or state['revision']),
                outcome='배출·비용',pollutants=pollutants,policies=context['handoff_target']['policies'])


def _pathway_plan(original,context,pending,meta):
    plan = deepcopy(original['adapter_request']['fields']['pathway_request'])
    target,source = context['handoff_target'],context['policy_handoff']
    changed = (target['period']!='saved' or target.get('budget_changed') or target.get('execution_changed')
               or set(target['policies'])!={p['id'] for p in source['policies']})
    if changed and plan.get('comparisons'):
        raise ReturnQuestion('현재 계획에는 별도로 지정한 비교안이 있어요. 실행계획에서 어떤 안에 조건 변경을 적용할지 확인해 주세요.')
    if target['period']!='saved':
        plan = _resize_pathway(plan,context,pending)
    _subset_pathway(plan,target['policies'])
    if (budget := _budget(context)) is not None:
        budget_change = _change_budget(plan,budget,(pending.get('month') or {}).get('value'))
        if budget_change:
            meta['budget_change'] = budget_change
    rows=[]
    if target.get('execution_changed'):
        plan,rows,slots=operations.prepare(plan,context['handoff_operations'],pending.get('operation_replies',{}),source['policies'])
        meta['operation_slots']=slots
    plan['provenance'][_TRACE] = meta
    return plan,rows


def _native_inputs(original,context,question,meta,pending):
    from .conversation_models import _comparison_v1, comparison, comparison_snapshot
    from .portfolio import _portfolio_v1

    gateway = original['adapter_request']
    fields = deepcopy(gateway['fields'])
    document = original['document']
    source,target = context['policy_handoff'],context['handoff_target']
    selected = set(target['policies'])
    if not selected:
        raise ReturnQuestion('원래 비교에 들어 있는 정책 중 이번에 포함할 후보를 알려주세요.','scope')
    fields[_TRACE] = meta
    amount = _budget(context)
    if source['kind']=='portfolio':
        if not pending.get('support_quote') and re.search(r'총\s*(?:비용|사업비)|전체\s*(?:비용|사업비)',question):
            raise ReturnQuestion('이 조합에서 계산할 수 있는 비용은 공공지원 예약액이에요. 전체 설치비·민간부담·운영비가 필요하면 별도 근거가 필요합니다.',
                                 'support_scope',[_SUPPORT_SCOPE,_CANCEL])
        if target['period']!='saved':
            count = _duration(context)
            if count not in (12,24,36):
                raise ReturnQuestion('이 조합은 시작일을 유지하고 1~3년 단위로 비교할 수 있어요. 적용할 연수를 알려주세요.','scope')
            fields['years'] = count//12
        if amount is not None:
            fields['budget_million'] = amount/1_000_000
        for action,capacity in (('bus_pm_nox','bus_capacity'),('lng_boiler','boiler_capacity')):
            if action not in selected:
                fields[capacity] = 0
        location = dict(code=source['region'],name=source['region_name'])
        return _portfolio_v1,fields,dict(portfolio=document['source_snapshot'],regions=[location]),[]
    if target['period']!='saved' and not (context.get('handoff_calendar') or context.get('handoff_pair_calendar')):
        raise ReturnQuestion('새 기간에는 기존 시행일·효과 조건을 그대로 대응시키기 어려워요. 시작일·종료일과 시행 요일을 기존 비교의 실행 조건에서 확인해 주세요.')
    calendar_inputs=vehicle_calendar.apply(fields,context,meta)
    calendar_inputs+=pair_calendar.apply(fields,context,meta)
    if effects.supported(original):
        calendar_inputs+=effects.apply(fields,meta,pending,selected)
    if amount is not None:
        fields['budget_million'] = amount/1_000_000
    excluded = set(filter(None,fields.get('excluded_policies','').split('|')))
    excluded.update(item['id'] for item in source['policies'] if item['id'] not in selected)
    if excluded:
        fields['excluded_policies'] = '|'.join(sorted(excluded))
    adapter = _comparison_v1 if document['kind']=='policy_demo_comparison' else comparison
    return adapter,fields,comparison_snapshot(document),calendar_inputs


def _facts(meta,region,period,budget,actions):
    return dict(outcome=meta['outcome'],region=region,period=period,budget=budget,
                implementation=' / '.join(row['name'] for row in actions),
                month=(meta.get('budget_change') or {}).get('month'),source_revision=meta['source_revision'])


def _pathway_facts(plan,meta):
    from clicomap.planning.pathway_service import months

    calendar = months(plan['start'],plan['months'])
    period = f'{calendar[0]}~{calendar[-1]} · {len(calendar)}개월'
    budget = sum(plan['budget_krw'])
    values = _facts(meta,plan['region_name'],period,budget,plan['policies'])
    if (change:=meta.get('budget_change')) and (change['month'] not in calendar
            or plan['budget_krw'][calendar.index(change['month'])]!=change['after']
            or budget!=change['after']+change['other']):
        values['month']=None
    return values


def _native_proposed(original,context,fields,meta):
    source = context['policy_handoff']
    period = source['period_label']
    if source['kind']=='portfolio' and 'years' in fields:
        from clicomap.planning.portfolio_units import window

        start,end = window({**original['document']['request'],'years':fields['years']})
        period = f'{start.isoformat()}~{end.isoformat()} · {fields["years"]}년'
    budget = _budget(context)
    actions = [item for item in source['policies'] if item['id'] in meta['policies']]
    actual=vehicle_calendar.proposed_values(fields) if vehicle_calendar.has_basis(fields) else {}
    if actual:
        period=f"{actual['calendar_start']}~{actual['calendar_end']} · {actual['calendar_days']}일"
    elif pair_values:=pair_calendar.proposed_values(fields):
        actual=pair_values
        period=f"{actual['pair_window_start']}~{actual['pair_window_end']} · {actual['pair_window_days']}일"
    return {**_facts(meta,source['region_name'],period,budget if budget is not None else source['budget_krw'],actions),**actual}


def facts(result):
    """Read what the native engine actually used, keyed for calculation provenance."""
    kind = result['kind']
    plan = result['document']['request']
    meta = (plan['provenance'] if kind=='pathway' else result['adapter_request']['fields']).get(_TRACE)
    if not meta:
        return None
    if kind=='pathway':
        return _pathway_facts(plan,meta)
    if kind=='portfolio':
        from clicomap.planning.portfolio_units import window

        actions = [item for item in result['document']['unit_response']['actions'] if item['id'] in meta['policies'] or item['capacity']>0]
        budget,span=plan['budget_krw'],f"{plan['years']}년"
    else:
        from clicomap.planning.integrated_policy import window

        actions = [item for item in result['document']['candidates'] if item['id']!='baseline']
        budget=None if plan['budget_million'] is None else round(plan['budget_million']*1_000_000,6)
        span=f"{plan['days']}일" if plan['group']=='short' else f"{plan['years']}년"
    start,end=window(plan)
    return {**_facts(meta,plan['region_name'],f'{start.isoformat()}~{end.isoformat()} · {span}',budget,actions),
            **vehicle_calendar.realized_values(result),**pair_calendar.realized_values(result)}


def input_values(result):
    return {'assessment_return_'+key:value for key,value in (facts(result) or {}).items() if value is not None}


def _confirmation(values,state,text,pending,context,config,operation_inputs=()):
    from .source_draft import evidenced_quotes
    from .source_selection import select

    if config is None:
        return []
    typed = context.get('handoff_literals',{})
    opening = pending['opening']
    rows = [dict(key='assessment_return_outcome',value=values['outcome'],
                 label='다시 계산할 결과 범위',quote=opening)]
    for key in ('region','period','implementation','budget'):
        if key in typed and values.get(key) is not None:
            rows.append(dict(key='assessment_return_'+key,value=values[key],label=typed[key]['label'],quote=typed[key]['quote']))
    if (month := pending.get('month')) and values['month']==month['value']:
        rows.append(dict(key='assessment_return_month',value=month['value'],label='총예산 변경을 반영할 교부 월',quote=month['quote']))
    if pending.get('horizon'):
        for row in rows:
            if row['key']=='assessment_return_period':
                row['context_quotes']=pending['horizon']
    if pending.get('support_quote'):
        rows[0]['context_quotes']=[pending['support_quote']]
    if pending.get('separate_quote'):
        rows[0]['context_quotes']=[pending['separate_quote']]
    transcript=[*state['messages'],dict(role='user',content=text)]
    witnessed=set(evidenced_quotes((row['quote'] for row in rows),transcript))
    if opening not in witnessed:
        raise ReturnQuestion('재계산 요청의 원문이 남아 있지 않아요. 바뀐 조건으로 배출·비용을 다시 계산해 달라고 말씀해 주세요.')
    rows=[row for row in rows if row['quote'] in witnessed]
    evidence=tuple(quote for row in operation_inputs for quote in
                   (row['quote'],row.get('scope_quote'),*row.get('context_quotes',())) if quote)
    if set(evidenced_quotes(evidence,transcript))!=set(evidence):
        raise ReturnQuestion('일부 계산 조건의 원문을 현재 대화에서 확인하지 못했어요. 적용할 조건을 다시 알려주세요.')
    rows.extend(operation_inputs)
    raw='\n'.join(dict.fromkeys([text,*(row['quote'] for row in rows),
                             *(row['scope_quote'] for row in rows if row.get('scope_quote')),
                             *(quote for row in rows for quote in row.get('context_quotes',()))]))
    return select(raw,rows,'기존 정책 계산으로 되돌아가며 사용자가 지정한 계산 목적과 적용 조건을 원문과 대조하세요. '
                   '시작일·종료일·시행 요일·제외일을 구분하고, 기간·정책·예산이 제시되면 각각 확인하세요. '
                   '오염물질별 감축률, 정책별 활동 감소율, 비교의 기준 물질을 구분하세요.',config)


def try_respond(state,text,resources,*,config=None,today=None):
    from .conversation_models import NeedInput
    from .pathway_conversation import calculate
    from .pathway_horizon import horizon_reply
    from .provider import ProviderError
    from .regional_iam_conversation import local_spans

    if not state or state.get('route') not in ('regional_iam','comparison') or handoff.NEW_CASE.search(text):
        return None
    pending = state['fields'].get(_PENDING) or {}
    current = state['fields'].get('iam_request') or {}
    current = current if current.get('policy_handoff') else current.get('resume_project') or {}
    direct=None
    if not current.get('policy_handoff') and not pending:
        direct=_direct_pair(state,text)
        if direct:
            current=direct
    if not current.get('policy_handoff') and not pending:
        return None
    new = bool(direct or _requested(text))
    if pending and text in (_CANCEL,'변경 취소','기간 변경 취소'):
        stopped=retain_turn(state,text,'재계산을 취소했어요. 앞서 검토한 내용은 그대로 볼 수 있습니다.')
        stopped['fields'].pop(_PENDING,None)
        stopped['clarification']=None
        return stopped
    if not pending and not new:
        return None
    context = deepcopy(pending.get('context') or current)
    pending = {key:deepcopy(value) for key,value in pending.items() if key!='context'}
    source = context['policy_handoff']
    edit_scope = False
    effect_reply=pending.get('step')=='comparison_effect'
    if new:
        pending = ({key:pending[key] for key in ('effect_rows','effect_keys','effect_owner_rows') if key in pending}
                   if effect_reply else {})
        pending['opening']=text
        edit_scope = True
    elif effect_reply:
        edit_scope=handoff.is_scope_edit(context,text)
    elif pending['step']=='operation':
        index,need=pending['operation_index'],pending['operation_need']
        policies=[item for item in source['policies'] if item['id'] in context['handoff_target']['policies']]
        if operations.matches_reply(text,need,policies):
            reply=pending.setdefault('operation_replies',{}).setdefault(str(index),{})
            reply[need]=text
            if need=='month' and today:
                reply['month_today']=today
        elif replacements:=operations.split_turn(text,today)[0]:
            context['handoff_operations'][index:index+1]=replacements
            pending.pop('operation_replies',None)
        elif handoff.is_scope_edit(context,text):
            edit_scope=True
        else:
            return None
    elif pending['step']=='budget_month' and (match := _BUDGET_MONTH.fullmatch(text)):
        pending['month']=dict(value=f'{match[1]}-{int(match[2]):02d}',quote=text)
    elif pending['step']=='horizon' and horizon_reply(text):
        pending.setdefault('horizon',[]).append(text)
    elif pending['step']=='support_scope' and text==_SUPPORT_SCOPE:
        pending['support_quote']=text
    elif pending['step']=='pair_decision' and re.fullmatch(r'(?:각각|따로|별도로|대안별로|개별로)(?:\s*(?:보고\s*싶어|비교|계산)(?:해\s*줘|할게요|해주세요)?)?[.!?]?',text):
        pending['separate_quote']=text
    elif pending['step'] not in ('scope','budget_month') and not handoff.is_scope_edit(context,text):
        return None
    elif not local_spans(text,resources) and not handoff.is_scope_edit(context,text) and not handoff.resolve(text,resources['regions'])[0]:
        return None
    else:
        edit_scope = True
        pending.pop('month',None)
    record = handoff.stored_record(state,source)
    if not record and (state.get('result') or {}).get('seal')==source['seal'] and handoff.prior_plan(state):
        record=dict(result=state['result'])
    if record is None:
        return _hold(state,text,context,pending,'이 대화에서 원래 계산 기록을 확인하지 못했어요. 이전 실행계획이나 비교 기록을 열어서 계산할 수 있습니다.')
    original=record['result']
    target = context['handoff_target']
    emission_inputs=False
    if (new or effect_reply) and effects.supported(original):
        owner_rows=pending.get('effect_owner_rows',[])
        bound=effects.bind_owner(text,owner_rows,target['policies']) if owner_rows else None
        if bound is not None:
            if not bound:
                return _hold(state,text,context,pending,effects.OWNER_PROMPT,step='comparison_effect')
            rows,unassigned,issue=bound,[],None
            pending.pop('effect_owner_rows',None)
            edit_scope=False
        else:
            rows,unassigned,issue=effects.intake(text,resources['regions'],today,pending.get('effect_keys',[]),
                                                 opening=new,selected=target['policies'])
        if issue:
            return _hold(state,text,context,pending,issue,step='comparison_effect')
        if effect_reply and not (rows or unassigned or edit_scope):
            return None
        if rows:
            staged={row['key']:row for row in pending.get('effect_rows',[])}
            if any(row['key']=='primary_pollutant' for row in rows) and not any(row['key']=='joint_review_species' for row in rows):
                staged.pop('joint_review_species',None)
            staged.update((row['key'],row) for row in rows)
            pending['effect_rows']=list(staged.values())
            emission_inputs=any(row['key'].endswith('_pct') for row in rows)
        if unassigned:
            pending['effect_owner_rows']=unassigned
        elif bound is None and owner_rows:
            provided={row['key'].split('_',1)[1] if row['key'].startswith(('industrial_','vehicle_')) else row['key']
                      for row in rows if row['key'].endswith('_pct')}
            left=[row for row in owner_rows if row['key'] not in provided]
            if left:
                pending['effect_owner_rows']=left
            else:
                pending.pop('effect_owner_rows',None)
    if edit_scope:
        if issue := handoff.update(context,text,local_spans(text,resources),resources['regions'],context.get('outcome_focus','concentration'),
                                   None,today=today,emission_inputs=emission_inputs):
            return _hold(state,text,context,pending,issue,step='scope')
    if pending.get('effect_owner_rows'):
        return _hold(state,text,context,pending,effects.OWNER_PROMPT,step='comparison_effect')
    if source.get('pair_calendar') and not pending.get('separate_quote') and re.search(
            r'동시\s*(?:시행|집행)|함께\s*(?:시행|집행)|합산\s*(?:효과|비용|감축량)|공동\s*(?:집행비|사업비)',pending['opening']):
        return _hold(state,text,context,pending,'함께 집행하는 효과와 비용에는 공통 배출원·비용 배분 근거가 필요합니다. 두 정책을 대안별로 계산할까요?',
                     step='pair_decision',choices=['각각 비교','재계산 취소'])
    if target['region']!=source['region']:
        return _hold(state,text,context,pending,'바꾼 지역에 적용할 재고·단가·효과 근거를 확인해야 해요. '
                     f"기존 {source['region_name']}의 조건을 적용하려면 “지역은 원래대로”라고 답해 주세요.",step='scope')
    if target.get('execution_changed') and (source['kind']!='pathway' or not context.get('handoff_operations')
                                            or context.get('handoff_unmapped_operation')):
        return _hold(state,text,context,pending,'주민 노출 검토에서 바꾼 가동 조건의 적용 정책·월 또는 실제 시행일을 실행계획에서 확인해야 해요. '
                     '기존 가동 조건으로 계산하려면 “원래 실행 조건으로”라고 답해 주세요.',step='scope')
    if re.search(r'최대화|최소화|최적화|최적\s*조합|최소\s*(?:비용|지출)\s*기준',pending['opening']):
        return _hold(state,text,context,pending,'원래 실행 방식과 최적화 기준을 바꾸려면 적용할 감축 목표나 우선 물질을 실행계획에서 확인해 주세요. '
                     '기존 기준으로 배출·비용을 다시 계산할 수 있습니다.')
    question='\n'.join(dict.fromkeys([original['adapter_request']['question'],pending['opening'],text]))[-4000:]
    meta=_meta(context,pending['opening'],state)
    try:
        if source['kind']=='pathway':
            plan,operation_inputs=_pathway_plan(original,context,pending,meta)
            proposed=_pathway_facts(plan,meta)
            checked=_confirmation(proposed,state,text,pending,context,config,operation_inputs)
            seed=deepcopy(state)
            archive_result(seed)
            seed.update(question=question,result=None,fields={})
            answer=calculate(seed,plan,original.get('observation_context'))
        else:
            adapter,fields,material,calendar_inputs=_native_inputs(original,context,question,meta,pending)
            proposed=_native_proposed(original,context,fields,meta)
            checked=_confirmation(proposed,state,text,pending,context,config,calendar_inputs)
            result=adapter(fields,material,question,original['adapter_request']['today'])
            answer=deepcopy(state)
            archive_result(answer)
            answer.update(revision=state['revision']+1,route=source['kind'],result=result,question=question,
                          fields=deepcopy(result['adapter_request']['fields']),clarification=None)
        if facts(answer['result'])!=proposed:
            raise ReturnQuestion('확인한 조건과 모델에 적용된 조건이 일치하지 않아요. 기존 분석은 기록에 남아 있습니다.')
    except operations.OperationQuestion as error:
        pending.update(operation_index=error.index,operation_need=error.need)
        return _hold(state,text,context,pending,str(error),step='operation',choices=error.choices)
    except ReturnQuestion as error:
        return _hold(state,text,context,pending,str(error),step=error.step,choices=error.choices)
    except NeedInput as error:
        if effects.supported(original):
            keys=(error.input_context or {}).get('effect_keys') or ([error.field] if error.field and error.field.endswith('_pct') else [])
            if keys:
                pending['effect_keys']=keys
                return _hold(state,text,context,pending,error.prompt,step='comparison_effect',choices=error.choices)
        return _hold(state,text,context,pending,error.prompt,choices=error.choices)
    except ProviderError as error:
        answer=_hold(state,text,context,pending,'AI 입력 확인에 실패했어요. 같은 요청을 다시 확인할 수 있습니다.')
        answer['interpreter']='llm_rejected'
        answer['extraction'].update(interpreter='llm_rejected',failure_code=error.code,retryable_source_selection=True)
        return answer
    except (ValueError,TypeError,KeyError) as error:
        notice=str(error) if isinstance(error,ValueError) else '이전 실행 기록과 새 조건을 연결할 수 있는지 확인이 필요해요.'
        return _hold(state,text,context,pending,notice)
    result=answer['result']
    applied=facts(result)
    note=f"이전 계산 기록 {source['revision']}에서 {applied['region']} · {applied['period']} · {applied['implementation']} 조건을 이어받아 다시 계산했습니다."
    if applied['budget'] is not None:
        note+=f" 적용한 {'공공지원 한도' if source['kind']=='portfolio' else '예산'}는 {applied['budget']:,.0f}원입니다."
    if 'calendar_active' in applied:
        from clicomap.planning.calendar_count import weekday_label

        note+=f" 달력 {applied['calendar_days']}일 중 {weekday_label(applied['calendar_weekdays'])} 기준으로 {applied['calendar_active']}일 시행합니다."
    if pair_basis:=pair_calendar.basis(result['adapter_request']['fields']):
        counts=[f"{name} {len(applied['pair_'+key+'_active_dates'])}일" for key,name in pair_basis['names'].items()]
        note+=' 공통 평가 기간에서 정책별 시행일은 '+', '.join(counts)+'입니다.'
    if meta.get('operation_slots'):
        from .pathway_monthly_edits import current,display_value

        entries=current(result['document']['request'])
        changes=[f"{row['label']} · {', '.join(row['months'])} · "+'/'.join(f"{display_value(row['field'],value):g}{row.get('unit','%')}" for value in dict.fromkeys(row['applied']))
                 for key in meta['operation_slots'] if (row:=entries.get(key))]
        if changes:
            note+='\n\n'+'\n'.join('- '+item for item in changes)
    answer['messages']=[*state['messages'][-38:],dict(role='user',content=text),dict(role='assistant',content=note+'\n\n'+result['summary'])]
    applied_rows={row['key']:row['value'] for row in checked}
    interpreter='compatible_llm' if checked else 'local'
    answer['interpreter']=interpreter
    answer['extraction']=dict(message=text,interpreter=interpreter,ai_updates=applied_rows,applied_fields=applied_rows,
                              proposals=[dict(row,status='accepted',reason='원문 확인 후 기존 계산기에 적용') for row in checked])
    answer['view_request']='분석'
    return answer
