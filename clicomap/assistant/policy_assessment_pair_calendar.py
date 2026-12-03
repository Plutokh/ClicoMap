"""Carry a common date window and independently scoped implementation rules."""
from copy import deepcopy
from datetime import date,timedelta
import re

from clicomap.planning.calendar_count import count_days
from clicomap.planning.integrated_policy import window
from clicomap.planning.short_policy_schedules import FIELD,resolve

from . import calendar_count_question as dates
from . import policy_assessment_calendar as single
from .policy_dates import FULL_DATE,without_source_dates
from .short_comparison import VEHICLE,INDUSTRY

_RULES=(VEHICLE,INDUSTRY)
_LABELS={VEHICLE:'차량 운행제한',INDUSTRY:'사업장 가동조정'}
_OWNERS={VEHICLE:r'(?:차량\s*(?:운행\s*)?(?:제한|규제)|차량|자동차|도로\s*교통)',
         INDUSTRY:r'(?:사업장\s*(?:가동\s*)?조정|사업장|공장|산업\s*가동\s*조정)',
         'all':r'(?:두\s*(?:정책|대안|후보)(?:\s*모두)?|모든\s*정책|공통)(?:\s*으로)?'}
_OWNER=re.compile(r'(?<![가-힣])(?:'+'|'.join('(?P<'+key+'>'+words+')' for key,words in _OWNERS.items())+
                  r')\s*(?:(?:은|는|의|도|만)(?![가-힣])|(?=\s*(?:시행|운영|평일|주말|매일|시작|종료|일당|일\s*운영비|제외일)))')
_SEPARATOR=re.compile(r'\n|[;；]|[.!?](?=\s|$)|[,，]\s*(?=평가\s*기간|공통\s*기간|예산|비교\s*기간)|\s+(?:그리고|한편|별도로)\s+')
_WINDOW=r'(?:평가(?:\s*기간|(?=을|는))|비교\s*기간|전체\s*기간|공통\s*기간|시행\s*기간|(?:시작|종료|끝)(?:일|월|은|는))'
_RULE_ONLY=re.compile(r'평일|주말|매일|요일|공휴일|제외일|(?:날짜|일)\s*(?:빼|제외|쉬)')
_DATE_OWNER=re.compile(r'(?:차량|사업장|공장|두\s*정책|두\s*대안|둘\s*다|모두|공통)'
                       r'(?:\s*(?:으로요?|만요?|이요|이예요|이에요|요))?[.!?]?')
_SCOPE_EXPORT='pair_calendar'
DRAFT='short_pair_calendar_draft'
_CANCEL_RULE=re.compile(r'(?:시행\s*)?(?:기간|날짜|요일)?\s*(?:제한|설정|조건|일정)?\s*(?:해제|삭제|없애|원래대로)(?:해줘|주세요|요)?[.!?]?')
_DURATION=r'(?:\d+\s*(?:일|주|개월)(?:\s*동안|간|로)|이틀|사흘|일주일|한\s*달)'
_WEEK_TAIL=re.compile(r'(?<=[가-힣])(?:으로|로)\s*(?:바꿔|변경|설정|수정|조정)(?:해)?\s*(?:줘요?|주세요|요)?\s*$')
_ACTIVITY=re.compile(r'(?:활동량|가동\s*(?:량|시간))\s*(?:이|가|을|를|은|는|:)?\s*'
                     r'(?:(?:감소|감축)\s*(-?\d+(?:\.\d+)?)\s*%|(-?\d+(?:\.\d+)?)\s*%\s*(?:감소|감축))')


def seed(result):
    if result['kind']!='comparison':
        return None
    doc=result['document']
    request=doc['request']
    if doc['kind']!='integrated_policy_comparison' or request['group']!='short':
        return None
    rows=[row for row in request['candidates'] if row['id']!='baseline']
    fields=result['adapter_request']['fields']
    saved=fields.get(FIELD)
    if not saved and (len(rows)!=2 or {row['id'] for row in rows}!=set(_RULES)):
        return None
    start,end=window(request)
    if not saved and any(row['active_days']!=request['days'] for row in rows):
        return None
    return dict(start=start.isoformat(),end=end.isoformat(),rules=(
        {row['id']:deepcopy(saved[row['id']]) for row in rows} if saved else
        {row['id']:dict(weekdays=list(range(7)),excluded=[]) for row in rows}),
        days=request['days'],names={row['id']:row['name'] for row in rows},
        active_dates={row['id']:(row['active_dates'] if request.get('schedule_version') else
                      [(start+timedelta(days=i)).isoformat() for i in range(row['active_days'])]) for row in rows})


def _identify(phrase):
    if re.search(r'두\s*(?:정책|대안)|둘\s*다|모두|공통',phrase):
        return 'all'
    if re.search(_OWNERS[VEHICLE],phrase):
        return VEHICLE
    if re.search(_OWNERS[INDUSTRY],phrase):
        return INDUSTRY
    return None


def _schedule_words(text):
    masked,_=without_source_dates(text)
    return bool(FULL_DATE.search(masked) or dates.RANGE.search(masked) or _RULE_ONLY.search(masked) or re.search(_WINDOW+'|'+_DURATION,masked)
                or dates.OTHER_RULE.search(masked) or single._DAY_EXCLUDE.search(masked))


def _clauses(text):
    # Split at policy labels within a sentence, preserving the original text of each condition.
    for phrase in (part.strip() for part in _SEPARATOR.split(text) if part.strip()):
        owners=list(_OWNER.finditer(phrase))
        if not owners:
            yield None,phrase,phrase
            continue
        if prefix:=phrase[:owners[0].start()].strip():
            yield None,prefix,prefix
        for i,owner in enumerate(owners):
            end=owners[i+1].start() if i+1<len(owners) else len(phrase)
            raw=phrase[owner.start():end].strip()
            value=phrase[owner.end():end].strip()
            yield owner.lastgroup,raw,value


def scoped_activity(text):
    """Read an explicit activity reduction tied to its policy clause."""
    from .novice_language import InputIssue

    matches={}
    for scope,raw,value in _clauses(text):
        if scope not in _RULES:
            continue
        key='vehicle_activity_pct' if scope==VEHICLE else 'industrial_activity_pct'
        for item in _ACTIVITY.finditer(value):
            matches.setdefault(key,[]).append((float(item[1] or item[2]),raw))
    values={}
    issues=[]
    for key,rows in matches.items():
        if len({value for value,_ in rows})>1:
            issues.append(InputIssue('같은 정책의 활동 감소율이 여러 개입니다. 적용할 값 하나를 알려주세요.',key))
        else:
            values[key]=rows[-1]
    return values,issues


def recognizes(context,text,*,include_costs=True):
    if not context.get('policy_handoff',{}).get(_SCOPE_EXPORT):
        return False
    packet=context.get('handoff_pair_calendar') or {}
    if packet.get('missing_owner') and _DATE_OWNER.fullmatch(text.strip()):
        return True
    if packet.get('pending') and (dates.YEAR.fullmatch(text) or dates.MONTH_DAY_REPLY.fullmatch(text)):
        return True
    return _schedule_words(text) or include_costs and any(any(single._numeric_controls(value)) for _,_,value in _clauses(text))


def _new_packet(base):
    boundary={key:base[key] for key in ('start','end','days') if base.get(key) is not None}
    if 'end' in boundary:
        boundary.pop('days',None)
    return dict(window=boundary,rules=deepcopy(base['rules']),evidence={},
                pending={},errors={},costs={},cost_errors={},last_text='')


def _remember(packet,scope,changed,items,raw,owner_quote=None):
    if not changed:
        return
    evidence=packet['evidence'].setdefault(scope,{})
    witnesses={row['key']:row['quote'] for row in items}
    if 'end' in changed or set(changed)&{'days','months'}:
        for key in ('end','days','months'):
            if key not in changed:
                evidence.pop(key,None)
    for key in changed:
        if key not in ('start','end','days','months','weekdays','excluded','partial_start','partial_end','month_start','month_end'):
            continue
        quote=raw if scope!='window' else witnesses.get(key,raw)
        previous=evidence.pop('partial_'+key,None) or evidence.pop('month_'+key,None)
        context_quotes=list(dict.fromkeys(part for part in (previous and previous['quote'],owner_quote) if part and part!=quote))
        evidence[key]=dict(quote=quote,**(dict(context_quotes=context_quotes) if context_quotes else {}))


def _timing(fields):
    return {key:fields[key] for key in ('end','days','months') if key in fields}


def _window(packet):
    values=packet['window']
    return count_days(values['start'],**_timing(values),weekdays=list(range(7)))


def _role_and_period(changes):
    keys={'start','end','days','months','partial_start','partial_end','month_start','month_end'}
    return bool(set(changes)&keys)


def _read(fields,text,pending):
    masked,conflict=without_source_dates(text)
    if conflict:
        raise ValueError('자료 날짜와 시행 날짜를 구분해 주세요.')
    masked,inline=single._inline_exclusions(masked,fields)
    if _RULE_ONLY.search(masked):
        masked=_WEEK_TAIL.sub('',masked).rstrip()
    if pending=='excluded' and dates.EXCLUDED_DATES.fullmatch(masked.strip().rstrip('.!?')):
        inline=[dates._token(item[0]) for item in FULL_DATE.finditer(masked)]
        masked=' '*len(masked)
    if dates.EXCLUDE.search(masked) and not dates.EXCLUDED_DATES.search(masked) and not single._RESET_DAYS.search(masked):
        return {},[],'excluded'
    changes,items=dates._changes(fields,masked,pending)
    if inline is not None or single._RESET_DAYS.search(text):
        changes.update(excluded=inline or [],holiday_dates_required=False)
    elif 'excluded' in changes and single._ADD_EXCLUSION.search(text):
        changes['excluded']=sorted({*fields.get('excluded',()),*changes['excluded']})
    return changes,items,None


def _merge_rule(old,changes,common):
    # The shared parser can resolve an explicit next-year endpoint against the comparison beginning.
    working=old
    if 'partial_end' in changes and 'end_year_offset' in changes and common.get('start') and 'start' not in old and 'start' not in changes:
        working={**old,'start':common['start']}
    combined=dates._merge(working,changes)
    if working is not old:
        combined.pop('start',None)
    if 'days' in combined or 'months' in combined:
        if 'start' not in combined:
            return combined,'start'
        period=count_days(combined['start'],**_timing(combined),weekdays=list(range(7)))
        combined['end']=period['end']
        combined.pop('days',None)
        combined.pop('months',None)
    if 'start' not in combined and 'partial_start' in combined:
        return combined,'start_year'
    if 'partial_end' in combined and 'end' not in combined:
        return combined,'end_year'
    if 'month_start' in combined or 'month_end' in combined:
        return combined,'start_day' if 'month_start' in combined else 'end_day'
    return combined,'excluded' if combined.get('holiday_dates_required') else None


def _owners_for(scope,selected):
    return selected if scope=='all' else [scope]


def _label(key):
    return _LABELS.get(key,'공통 평가 기간')


def _single_prompt(scope,key):
    if key in dates.PROMPTS:
        return _label(scope)+' · '+dates.PROMPTS[key]
    if key in ('start_day','end_day'):
        return _label(scope)+' · 시행을 '+('시작할' if key=='start_day' else '끝낼')+' 날의 일자를 알려주세요.'
    return _label(scope)+'의 시행 날짜와 요일을 확인해 주세요.'


def _eligible_choices(packet,selected):
    return [key for key in selected if key in packet['rules']]


def update(context,text,*,capture_costs=True):
    """Stage each authored clause and retain every unrelated applied condition."""
    if not recognizes(context,text,include_costs=capture_costs):
        return False,None,text
    base=context['policy_handoff'][_SCOPE_EXPORT]
    packet=context.setdefault('handoff_pair_calendar',_new_packet(base))
    selected=_eligible_choices(packet,context['handoff_target']['policies'])
    if not selected:
        selected=list(base['rules'])
    packet['last_text']=text
    parts=list(_clauses(text))
    residual=[]
    owner_quotes={}
    rules_only={}
    if packet.get('missing_owner') and _DATE_OWNER.fullmatch(text.strip()) and (chosen:=_identify(text)):
        missing=packet.pop('missing_owner')
        rules_only={item['raw']:item['rule'] for item in missing if 'rule' in item}
        parts=[(chosen,item['raw'],item['value']) for item in missing]
        owner_quotes={chosen:text}
    for scope,raw,value in parts:
        if not value:
            residual.append(raw)
            continue
        numeric,error=single._numeric_controls(value) if capture_costs else ({},None)
        if not (_schedule_words(value) or numeric or error or (
                packet['pending'] and (dates.YEAR.fullmatch(value) or dates.MONTH_DAY_REPLY.fullmatch(value)))):
            residual.append(raw)
            continue
        pending=list(packet['pending'])
        bare=value.strip().rstrip('.!?')
        if scope is None and len(pending)==1 and (dates.YEAR.fullmatch(value) or dates.MONTH_DAY_REPLY.fullmatch(value)
                or packet['pending'][pending[0]] in ('start','end','start_day','end_day') and FULL_DATE.fullmatch(bare)
                or packet['pending'][pending[0]]=='excluded' and dates.EXCLUDED_DATES.fullmatch(bare)):
            scope=pending[0]
        if scope in _RULES and scope not in selected:
            packet['unselected']=scope
            packet['errors']['selection']=_label(scope)+'은 현재 비교 대상에서 빠져 있어요. 이 정책을 다시 포함할지 확인해 주세요.'
            continue
        if scope is None and (_RULE_ONLY.search(value) or numeric or error) and not re.search(_WINDOW,value):
            if len(selected)==1:
                scope=selected[0]
            else:
                entry=dict(raw=raw,value=value)
                if entry not in packet.setdefault('missing_owner',[]):
                    packet['missing_owner'].append(entry)
                continue
        scope=scope or 'window'
        owners=_owners_for(scope,selected)
        if scope=='window' and re.search(_WINDOW,value) and _RULE_ONLY.search(value):
            # Common window wording can also contain a weekday restriction. Keep the window
            # and ask which policy the weekday constraint belongs to below.
            owners=['window']
        for key in owners:
            if key not in packet['rules'] and key!='window':
                continue
            old=packet['window'] if key=='window' else packet['rules'][key]
            try:
                changes,items,miss=(deepcopy(rules_only[raw]),[],None) if raw in rules_only else _read(old,value,packet['pending'].get(key))
                if key=='window':
                    local_rule={name:changes.pop(name) for name in ('weekdays','excluded','holiday_dates_required') if name in changes}
                    if local_rule:
                        packet.setdefault('missing_owner',[]).append(dict(raw=raw,value=value,rule=local_rule))
                    if changes and _role_and_period(changes):
                        # Starting on a new date with no other boundary retains the previous end.
                        packet['window']=dates._merge(old,changes)
                        _remember(packet,key,changes,items,raw)
                        miss=dates._missing({**packet['window'],'weekdays':list(range(7))})
                elif scope=='all' and _role_and_period(changes):
                    # “Both policies start/end” sets common bounds. Rule changes still apply to each policy.
                    common_changes={name:value for name,value in changes.items()
                                    if name not in ('weekdays','excluded','holiday_dates_required')}
                    packet['window']=dates._merge(packet['window'],common_changes)
                    _remember(packet,'window',common_changes,items,raw,owner_quotes.get(scope))
                    common_missing=dates._missing({**packet['window'],'weekdays':list(range(7))})
                    if common_missing:
                        packet['pending']['window']=common_missing
                    else:
                        packet['pending'].pop('window',None)
                    local_changes={name:changes[name] for name in ('weekdays','excluded','holiday_dates_required') if name in changes}
                    merged,next_miss=_merge_rule(old,local_changes,packet['window'])
                    packet['rules'][key]=merged
                    _remember(packet,key,local_changes,items,raw,owner_quotes.get(scope))
                    miss=miss or next_miss
                else:
                    if _CANCEL_RULE.fullmatch(value):
                        changes=deepcopy(base['rules'][key])
                        packet['evidence'].pop(key,None)
                        old={}
                    merged,next_miss=_merge_rule(old,changes,packet['window'])
                    packet['rules'][key]=merged
                    _remember(packet,key,changes,items,raw,owner_quotes.get(scope))
                    miss=miss or next_miss
                if error:
                    packet['cost_errors'].setdefault(key,{})[error[0]]=_label(key)+' · '+error[1]
                if numeric and key!='window':
                    for variable,row in numeric.items():
                        if variable not in ('investment','operating','savings'):
                            raise ValueError('차량·사업장 비교에서는 두 정책의 활동 감소율을 따로 확인해 주세요.')
                        packet['costs'].setdefault(key,{})[variable]=dict(row,quote=raw)
                        if key in packet['cost_errors']:
                            packet['cost_errors'][key].pop(variable,None)
            except (ValueError,OverflowError,KeyError) as problem:
                packet['errors'][key]=_label(key)+' · '+str(problem)
            else:
                packet['errors'].pop(key,None)
                if miss:
                    packet['pending'][key]=miss
                else:
                    packet['pending'].pop(key,None)
    refresh(context)
    return True,question(context),' '.join(residual)


def question(context):
    packet=context['handoff_pair_calendar']
    selected=set(context['handoff_target']['policies'])
    if issue:=next((message for key,message in packet['errors'].items() if key in selected|{'window','selection'}),None):
        return issue
    if issue:=next((message for key,items in packet['cost_errors'].items() if key in selected for message in items.values()),None):
        return issue
    if packet.get('missing_owner'):
        return '이 요일·제외일 또는 일 단가를 차량, 사업장, 두 정책 모두 중 어디에 적용할까요?'
    if pending:=next(((scope,key) for scope,key in packet['pending'].items() if scope in selected|{'window'}),None):
        return _single_prompt(*pending)
    return packet.get('resolution_error')


def refresh(context):
    packet=context['handoff_pair_calendar']
    origin=context['policy_handoff'][_SCOPE_EXPORT]
    target=context['handoff_target']
    if packet.get('unselected') in target['policies']:
        packet.pop('unselected',None)
        packet['errors'].pop('selection',None)
    changed=[key for key,rule in packet['rules'].items() if rule!=origin['rules'][key] or key in packet['costs']]
    if changed:
        target['candidate_calendar_changes']=changed
    else:
        target.pop('candidate_calendar_changes',None)
    packet.pop('resolution_error',None)
    try:
        span=_window(packet)
    except (ValueError,KeyError,OverflowError) as problem:
        target['period']='changed'
        context['period']=[packet['last_text']]
        if not packet['pending']:
            packet['resolution_error']='공통 평가 시작일·종료일을 확인해 주세요. '+str(problem)
        return
    target['period']='saved' if (span['start'],span['end'])==(origin.get('start'),origin.get('end')) else 'changed'
    context['period']=[f"{span['start']}~{span['end']} · {span['total']}일"]
    try:
        chosen={key:name for key,name in origin['names'].items() if key in target['policies']}
        if chosen:
            resolve(span['start'],span['total'],_rules(packet),chosen)
    except (ValueError,OverflowError) as problem:
        packet['resolution_error']=str(problem)


def restore(context,key):
    origin=context['policy_handoff'].get(_SCOPE_EXPORT)
    packet=context.get('handoff_pair_calendar')
    if not packet or not origin:
        return
    if key=='period':
        packet['window']=dict(start=origin['start'],end=origin['end'])
        for collection in ('pending','errors','evidence'):
            packet[collection].pop('window',None)
    else:
        packet['rules']=deepcopy(origin['rules'])
        packet.pop('missing_owner',None)
        packet['costs']={}
        packet['cost_errors']={}
        for collection in ('pending','errors','evidence'):
            packet[collection]={name:value for name,value in packet[collection].items() if name=='window'}
    refresh(context)


def _rules(packet):
    return {key:{name:value for name,value in rule.items() if name in ('start','end','weekdays','excluded')}
            for key,rule in packet['rules'].items()}


def stage_opening(draft,text,previous,selected):
    """Use the same rules while collecting inputs, before any result exists."""
    if not draft:
        explicit=any(_RULE_ONLY.search(value) or single._DAY_EXCLUDE.search(value)
                     or scope in _RULES and _schedule_words(value)
                     for scope,_,value in _clauses(text))
        if not explicit:
            return None,None,{},[]
        origin={key:previous[key] for key in ('start','days') if key in previous}
        origin['names']=_LABELS
        origin['rules']=deepcopy(previous.get(FIELD,{key:dict(weekdays=list(range(7)),excluded=[]) for key in _RULES}))
        draft=dict(policy_handoff={_SCOPE_EXPORT:origin},handoff_pair_calendar=_new_packet(origin),
                   handoff_target={'policies':selected})
    else:
        draft['handoff_target']['policies']=selected
    packet=draft['handoff_pair_calendar']
    if not update(draft,text,capture_costs=False)[0]:
        refresh(draft)
    pending=question(draft)
    if not packet['pending'].get('window'):
        missing=dates._missing({**packet['window'],'weekdays':list(range(7))})
        if missing:
            pending=_single_prompt('window',missing) if not pending or pending==packet.get('resolution_error') else pending
    if pending:
        return draft,pending,{},[]
    span=_window(packet)
    rules={key:value for key,value in _rules(packet).items() if key in selected}
    fields=dict(start=span['start'],days=span['total'],**{FIELD:rules})
    values=schedule_values(fields)
    sources=[]
    for scope,items in packet['evidence'].items():
        for name,item in items.items():
            role=name.removeprefix('partial_').removeprefix('month_')
            key='pair_'+scope+'_'+role
            if key not in values or any(row['key']==key for row in sources):
                continue
            label={'start':'시작일','end':'종료일','days':'일수','weekdays':'시행 요일','excluded':'제외된 날짜'}[role]
            sources.append(dict(key=key,value=values[key],label=_label(scope)+' '+label,**item))
    return draft,None,fields,sources


def schedule_values(fields):
    """Expose canonical schedule values for source confirmation and audit."""
    rules=fields.get(FIELD)
    if not rules:
        return {}
    span=count_days(fields['start'],days=fields['days'],weekdays=list(range(7)))
    result=dict(pair_window_start=span['start'],pair_window_end=span['end'],pair_window_days=span['total'])
    for key,item in resolve(span['start'],span['total'],rules,{key:_LABELS[key] for key in rules}).items():
        for name,value in (('start',item['start']),('end',item['end']),('days',item['total']),
                           ('weekdays',item['weekdays']),('excluded',item['excluded_days'])):
            result[f'pair_{key}_{name}']=value
    return result


def apply(fields,context,meta):
    origin=context['policy_handoff'].get(_SCOPE_EXPORT)
    if not origin:
        return []
    packet=context.get('handoff_pair_calendar') or _new_packet(origin)
    span=_window(packet)
    chosen={key:name for key,name in origin['names'].items() if key in context['handoff_target']['policies']}
    rules={key:value for key,value in _rules(packet).items() if key in chosen}
    expected=resolve(span['start'],span['total'],rules,chosen)
    fields.update(start=span['start'],days=span['total'],short_policy_schedules=rules)
    for key in ('calendar_end','start_month','reference_period','traffic_calendar','traffic_week','traffic_months','traffic_recheck'):
        fields.pop(key,None)
    # Preserve the source adapter's cost-column ownership after excluding one candidate.
    if 'industrial_'+'operating' in fields or len(origin['names'])>1:
        fields['short_pair_scope']='road_industry_v1'
    for key,entries in packet['costs'].items():
        if key in chosen:
            prefix='industrial_' if key==INDUSTRY else ''
            fields.update({prefix+name:item['value'] for name,item in entries.items()})
    meta[_SCOPE_EXPORT]=dict(original=deepcopy(origin),
        active={key:item['active_dates'] for key,item in expected.items()},names=chosen,
        numeric={key:list(entries) for key,entries in packet['costs'].items() if key in chosen})
    values=proposed_values(fields)
    inputs=[]
    for scope,items in packet['evidence'].items():
        for key,item in items.items():
            role=key.removeprefix('partial_').removeprefix('month_')
            field='pair_'+scope+'_'+role
            if field in values and all(row['key']!='assessment_return_'+field for row in inputs):
                unit={'start':'시작일','end':'종료일','days':'일수','weekdays':'시행 요일','excluded':'제외일'}[role]
                inputs.append(dict(key='assessment_return_'+field,label=_label(scope)+' '+unit,value=values[field],**item))
    for key,entries in packet['costs'].items():
        if key in chosen:
            for variable,item in entries.items():
                inputs.append(dict(key='assessment_return_pair_'+key+'_'+variable,**item))
    return inputs


def basis(fields):
    return fields.get('assessment_return',{}).get(_SCOPE_EXPORT)


def proposed_values(fields):
    if not (source:=basis(fields)):
        return {}
    schedule=resolve(fields['start'],fields['days'],fields[FIELD],source['names'])
    end=(date.fromisoformat(fields['start'])+timedelta(days=fields['days']-1)).isoformat()
    result=dict(pair_window_start=fields['start'],pair_window_end=end,pair_window_days=fields['days'])
    for key,item in schedule.items():
        for name in ('start','end','weekdays'):
            result[f'pair_{key}_{name}']=item[name]
        result[f'pair_{key}_days']=item['total']
        result[f'pair_{key}_excluded']=item['excluded_days']
        result[f'pair_{key}_active_dates']=item['active_dates']
    for key,entries in source['numeric'].items():
        for variable in entries:
            result[f'pair_{key}_{variable}']=fields[('industrial_' if key==INDUSTRY else '')+variable]
    return result


def realized_values(result):
    fields=result['adapter_request']['fields']
    if not basis(fields):
        return {}
    actual=proposed_values(fields)
    plan=result['document']['request']
    if {row['id'] for row in plan['candidates'] if row['id']!='baseline'}!=set(basis(fields)['names']):
        return {}
    first,last=window(plan)
    actual.update(pair_window_start=first.isoformat(),pair_window_end=last.isoformat(),pair_window_days=plan['days'])
    for row in plan['candidates']:
        key=row['id']
        if key=='baseline':
            continue
        name=f'pair_{key}_active_dates'
        if actual.get(name)!=row['active_dates']:
            return {}
        for variable in basis(fields)['numeric'].get(key,()):
            actual[f'pair_{key}_{variable}']=row[variable]
    return actual
