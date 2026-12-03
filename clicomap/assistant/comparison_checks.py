"""Independent confirmations for candidate rates and cost units."""

from .conversation_parse import SPECIES_KEYS
from .source_draft import evidenced_quotes


def rate_names(keys):
    unscoped={key.removeprefix('industrial_').removeprefix('vehicle_') for key in keys}
    return [species for species,key in SPECIES_KEYS.items() if key+'_pct' in unscoped]


def rate_check(keys, prompt, context):
    return dict(id='rate:'+','.join(sorted(keys)),kind='rate',keys=list(keys),prompt=str(prompt),context=context)


def pending_rate(key, value, candidates, quote, *, prefix=''):
    name,=rate_names([key])
    direction='증가율' if value<0 else '감축률'
    prompt=f'{prefix}{name} {direction} {abs(value):g}%를 어느 정책에 적용할까요?'
    if not candidates:
        prompt='현재 적용할 정책 후보가 없습니다. 어느 정책을 비교에 다시 포함할까요?'
    return rate_check([key],prompt,dict(rates={key:value},candidates=candidates,quote=quote))


def _rate_label(value):
    return f'{abs(value):g}%'+(' 증가' if value<0 else '')


def pending_value(key, values, candidates, quote, *, owners=()):
    from .short_comparison import LABELS

    species,=rate_names([key])
    subject=f'{LABELS[owners[0]]} {species}' if len(owners)==1 else species
    prepared=', '.join(_rate_label(value) for value in values)
    introduction=f'{prepared} 중 ' if prepared else ''
    return rate_check([key],f'{subject}에 적용할 비율을 {introduction}하나 알려주세요.',
                      dict(stage='value',options=list(values),candidates=candidates,quote=quote,owners=list(owners)))


def revise_candidates(check,candidates,*,prefix=''):
    context=check['context']
    key=check['keys'][0]
    excluded=context.get('excluded_owners',())
    candidates=[owner for owner in candidates if owner not in excluded]
    if context.get('stage')=='value':
        updated=pending_value(key,context['options'],candidates,context['quote'],owners=context['owners'])
        if prefix:
            updated['prompt']=prefix+updated['prompt']
    else:
        updated=pending_rate(key,context['rates'][key],candidates,context['quote'],prefix=prefix)
    updated['context'].update({name:context[name] for name in ('context_quotes','excluded_owners') if name in context})
    return updated


def cost_check(key, prompt, quote):
    return dict(id='cost:'+key,kind='cost',keys=[key],prompt=str(prompt),quote=quote)


def open_checks(pending):
    if not pending:
        return []
    if 'comparison_checks' in pending:
        checks=pending['comparison_checks']
    elif pending.get('origin')=='comparison_rate_owner' and pending.get('keys'):
        checks=[rate_check(pending['keys'],pending['prompt'],pending['context'])]
    elif len(keys:=pending.get('keys',[]))==1 and (quote:=pending.get('cost_scope_quote')):
        return [cost_check(keys[0],pending['prompt'],quote)]
    else:
        return []
    normalized=[]
    for check in checks:
        if check['kind']=='rate' and len(check['keys'])>1:
            # Previously saved turns could hold several pollutants under a shared prompt.
            context=check['context']
            normalized.extend(pending_rate(key,value,context['candidates'],context['quote'])
                              for key,value in context['rates'].items())
        else:
            normalized.append(check)
    return normalized


def as_prompt(check):
    from .short_comparison import LABELS

    context=check.get('context',{})
    if context.get('stage')=='value':
        choices=[_rate_label(value) for value in context['options']]
    else:
        choices=[LABELS[owner] for owner in context.get('candidates',())]
        if len(choices)>1:
            choices.append('두 후보 모두')
    return dict(prompt=check['prompt'],choices=choices,reason='확인된 조건은 저장하고 남은 조건을 확인합니다.')


def as_pending(checks,messages,carried=(),*,base=None):
    """Keep the existing prompt contract while storing each unresolved input."""
    head=checks[0]
    pending=dict(base or {},comparison_checks=checks)
    if not base:
        pending.update(keys=head['keys'],prompt=head['prompt'])
        if head['kind']=='rate':
            pending.update(origin='comparison_rate_owner',context=head['context'])
        else:
            pending['cost_scope_quote']=head['quote']
    quotes=(quote for entry in checks for quote in (
        [entry['context']['quote'],*entry['context'].get('context_quotes',())] if entry['kind']=='rate' else [entry['quote']]))
    draft=dict(pending.get('source_draft') or {})
    draft['source_quotes']=evidenced_quotes([*draft.get('source_quotes',()),*quotes],messages,carried)
    pending['source_draft']=draft
    return pending


def merge_checks(checks, fresh):
    """A newly stated issue supersedes the earlier one for the same fields."""
    by_id={check['id']:check for check in checks}
    for check in fresh:
        by_id[check['id']]=check
    return list(by_id.values())


def _respect_directions(patch,revised,candidates,directions):
    """Remove held/rejected proposals and keep positively addressed rates independent."""
    from .comparison_rates import RateOptions, field_for
    from .short_comparison import INDUSTRY, VEHICLE

    suppressed=[direction for direction in directions if direction.retain or direction.decline]
    if not suppressed:
        return {},{},False
    blocked={}
    assigned={}
    scopes={}
    for direction in directions:
        key=direction.key
        guards=set(direction.retain)|set(direction.decline)
        if guards:
            affected=(VEHICLE,INDUSTRY) if None in guards else guards
            fields={key,*(field_for(key,owner) for owner in affected)}
            for field in fields:
                blocked.setdefault(field,set()).add(direction.value)
                if patch.get(field)==direction.value:
                    patch.pop(field)
                if key=='nox_pct':
                    legacy=field.removesuffix(key)+'reduction_pct'
                    if patch.get(legacy)==direction.value:
                        patch.pop(legacy)
                assigned.pop(field,None)
        if direction.replacement is not None:
            owner=direction.decline[0]
            assigned[field_for(key,owner)]=(direction.replacement,direction.quote)
        if None in guards and direction.replacement is None:
            continue
        owners=[owner for owner in candidates if owner in direction.apply and owner not in guards]
        if owners:
            scopes[key]=owners
            if key not in revised:
                for owner in owners:
                    assigned[field_for(key,owner)]=(direction.value,direction.quote)

    for field,edit in list(revised.items()):
        if field in blocked and field not in scopes:
            values=tuple(value for value in edit.values if value not in blocked[field])
            if values:
                revised[field]=RateOptions(values,edit.quote)
            else:
                revised.pop(field)
    for field,(value,quote) in assigned.items():
        patch[field]=value
        revised[field]=RateOptions((value,),quote)
    return scopes,assigned,True


def bind_rate_clauses(patch, candidates, commands, text, *, revisions_only=False, directions=()):
    """Keep a policy name on a separate cost clause out of a rate's scope."""
    from .conversation_parse import RATE_FIELDS
    from .comparison_rates import alternatives, cost_owners, rate_parts
    from .emission_review_question import _OWNER
    from .extraction_grounding import grounded_numeric
    from .short_comparison import COMMON_EFFECT,INDUSTRY,VEHICLE,scoped_rates

    checks=[]
    quotes={}
    parts=[part for clause in commands for part in rate_parts(clause)]
    revised=alternatives(parts,text)
    directed,assigned,preserved=_respect_directions(patch,revised,candidates,directions)

    def named_owners(quote):
        cost_names={match.start() for match in cost_owners(quote)}
        names={match.lastgroup for match in _OWNER.finditer(quote) if match.start() not in cost_names}
        owners=[owner for owner in candidates if owner in names or
                ('industrial' if owner==INDUSTRY else 'vehicle') in names]
        if COMMON_EFFECT.search(quote) or 'all' in names:
            owners=owners or candidates
        return names,owners

    for field,edit in revised.items():
        key=field.removeprefix('industrial_').removeprefix('vehicle_')
        if key=='nox_pct':
            patch.pop(field.removesuffix('nox_pct')+'reduction_pct',None)
        if len(edit.values)==1:
            patch[field]=edit.values[0]
            if field!=key:
                quotes[field]=edit.quote
            continue
        patch.pop(field,None)
        if field==key:
            owners=directed.get(key)
            if owners is None:
                _,owners=named_owners(edit.quote)
        else:
            owner=INDUSTRY if field.startswith('industrial_') else VEHICLE
            owners=[owner] if owner in candidates else []
        checks.append(pending_value(field,edit.values,candidates,edit.quote,owners=owners))

    unscoped={key:patch[key] for key in patch.keys()&RATE_FIELDS
              if not key.startswith(('industrial_','vehicle_')) and (not revisions_only or key in revised)}
    for key,value in sorted(unscoped.items()):
        matches=[part for part in parts if grounded_numeric(key,value,part,part)]
        edit=revised.get(key)
        quote=edit.quote if edit else matches[-1] if matches else text
        names,owners=named_owners(quote) if matches or edit else (set(),[])
        if key in directed or key in assigned:
            owners=directed.get(key,[])
            names=set(owners)
        if not owners and not names and len(candidates)==1:
            owners=candidates
        patch.pop(key)
        if key=='nox_pct':
            patch.pop('reduction_pct',None)
            if 'industrial_nox_pct' not in patch:
                patch.pop('industrial_reduction_pct',None)
        if owners:
            for scoped,value in scoped_rates({key:value},owners).items():
                if scoped not in patch:
                    patch[scoped]=value
                    quotes[scoped]=quote
        else:
            checks.append(pending_rate(key,value,candidates,quote))
    checks.sort(key=lambda check:text.find(check['context']['quote']))
    return checks,quotes,preserved


def revise_pending_direction(check,directions,candidates,patch):
    """Honor an explicit withdrawal or retargeting of the pending rate only."""
    from .comparison_rates import field_for

    context=check['context']
    field=check['keys'][0]
    key=field.removeprefix('vehicle_').removeprefix('industrial_')
    is_value=context.get('stage')=='value'
    pending=context['options'] if is_value else [context['rates'][key]]
    updated=check
    for direction in directions:
        if key!=direction.key or direction.value not in pending:
            continue
        if any(patch.get(field_for(key,owner))==direction.value for owner in direction.apply if owner in candidates):
            # This turn supplied the previously outstanding policy explicitly.
            return None
        if (direction.replacement is not None and any(
                patch.get(field_for(key,owner))==direction.replacement for owner in direction.decline if owner in candidates)):
            return None
        if not direction.decline or direction.replacement is not None:
            continue
        if None in direction.decline or set(context.get('owners',()))&set(direction.decline):
            if not is_value:
                return None
            remaining=[value for value in pending if value!=direction.value]
            if not remaining:
                return None
            updated=pending_value(field,remaining,candidates,context['quote'],owners=context['owners'])
            pending=remaining
        else:
            excluded=list(dict.fromkeys([*context.get('excluded_owners',()),*direction.decline]))
            updated=revise_candidates(dict(updated,context=updated['context']|{'excluded_owners':excluded}),candidates)
        context=updated['context']
        context['context_quotes']=list(dict.fromkeys([*context.get('context_quotes',()),direction.quote]))
    return updated


def preservation_summary(directions,fields):
    from .comparison_rates import field_for
    from .short_comparison import LABELS

    kept=[]
    for direction in directions:
        species,=rate_names([direction.key])
        for owner in direction.retain:
            if owner and (rate:=fields.get(field_for(direction.key,owner))) is not None and rate!=direction.value:
                kept.append(f'{LABELS[owner]} {species}는 기존 {_rate_label(rate)}를 유지했습니다.')
    return ' '.join(dict.fromkeys(kept)) or '요청에서 제외한 감축률과 유지 조건은 그대로 두었습니다.'


def owns_prompt(pending):
    return bool(pending and (pending.get('origin')=='comparison_rate_owner' or pending.get('cost_scope_quote')))


def _reply_value(decision):
    if rate:=decision.get('rate_owner'):
        return rate['owners'],rate['rates']
    if cost:=decision.get('cost_reply'):
        return cost['value']
    if chosen:=decision.get('rate_choice'):
        return tuple(chosen['context']['rates'].values())
    return decision


def _select_rate_value(check,part,eligible,*,numbered):
    from .comparison_rates import owner_reply_prefix, qualified_reply, value_reply
    from .grounded_reply import choice_position
    from .short_comparison import rate_owner_reply

    context=check['context']
    key=check['keys'][0].removeprefix('industrial_').removeprefix('vehicle_')
    named,rest=owner_reply_prefix(part)
    if (phrase:=qualified_reply(rest,[key])) is None:
        return None
    fixed=[owner for owner in context['owners'] if owner in eligible]
    if context['owners'] and not fixed:
        return None
    if named and (named not in eligible or fixed and named not in fixed):
        return None
    # A selected percentage and its policy may be confirmed in the same reply.
    probe=dict(context,rates={key:None})
    stated=rate_owner_reply(probe,part,eligible,())
    if stated and stated['rates'][key] is not None:
        return dict(rate_owner=stated) if not fixed or fixed==stated['owners'] else None
    options=context['options']
    order=choice_position(phrase) if numbered else None
    value=options[order-1] if order and order<=len(options) else value_reply(phrase)
    if value is None or not -1000<=value<=100:
        return None
    if owners:=([named] if named else fixed or (eligible if len(eligible)==1 else [])):
        return dict(rate_owner=dict(owners=owners,rates={key:value},source_quote=context['quote'],choice_quote=part,
                                    context_quotes=context.get('context_quotes',[])))
    chosen=pending_rate(key,value,eligible,part)
    chosen['context'].update(context_quotes=[*context.get('context_quotes',()),context['quote']],
                             excluded_owners=context.get('excluded_owners',[]))
    return dict(rate_choice=chosen)


def read_reply(state,text):
    """Match each answer clause to an outstanding input, using the active prompt for ties."""
    from . import short_comparison as paired
    from .emission_review_question import DISPLAY,RESET,_CANCEL_PENDING,_comparison_clauses,_followup_parts,_mentions,_view_request

    pending=state.get('pending_recheck')
    checks=open_checks(pending)
    if not checks or state.get('route')!='comparison' or not paired.active(state['fields']) or RESET.search(text):
        return None
    head=checks[0]['id'] if owns_prompt(pending) else None

    def match(check,part):
        rate=check['kind']=='rate'
        key=check['keys'][0]
        if cancel:=_CANCEL_PENDING.fullmatch(part):
            subject=cancel['subject']
            if name:=cancel['pollutant']:
                if not rate or not any(SPECIES_KEYS[species]+'_pct'==key for species in _mentions(name)):
                    return None
            if (not subject or rate and subject=='감축률' or not rate and (
                    subject=='운영비' and key.endswith('operating') or subject=='절감액' and key.endswith('savings'))):
                return dict(cancelled=True)
        if rate:
            eligible=[owner for owner in check['context']['candidates'] if owner in paired.requested_candidates(state['fields'])]
            if check['context'].get('stage')=='value':
                return _select_rate_value(check,part,eligible,numbered=check['id']==head)
            choices=as_prompt(check)['choices'] if check['id']==head else ()
            if selection:=paired.rate_owner_reply(check['context'],part,eligible,choices):
                return dict(rate_owner=selection)
        else:
            recognized,value=paired.cost_amount_reply(part,key)
            if recognized:
                return dict(cost_reply=dict(key=key,value=value,quote=part))
        return None

    def choose(part):
        choices=[(check['id'],entry) for check in checks if (entry:=match(check,part))]
        return choices[0] if len(choices)==1 else next((item for item in choices if item[0]==head),None)

    decisions={}
    conflicts=set()
    remaining=[]
    if answer:=choose(text):
        decisions[answer[0]]=answer[1]
    else:
        for part,held in _followup_parts(text):
            if held:
                continue
            if answer:=choose(part):
                key,decision=answer
                if key in decisions and _reply_value(decisions[key])!=_reply_value(decision):
                    conflicts.add(key)
                    decisions.pop(key)
                elif key not in conflicts:
                    decisions[key]=decision
            else:
                remaining.append(part)
    if not (decisions or conflicts) or not (clauses:=_comparison_clauses(remaining)):
        return None
    changes,lookups=clauses
    cancelled=[key for key,item in decisions.items() if item.get('cancelled')]
    restore=bool(head and len(cancelled)==len(checks))
    view=_view_request(text,lookups)
    if not restore and not view:
        view=state.get(DISPLAY)
    rates={key:item['rate_owner'] for key,item in decisions.items() if 'rate_owner' in item}
    choices={key:item['rate_choice'] for key,item in decisions.items() if 'rate_choice' in item}
    costs={item['cost_reply']['key']:item['cost_reply'] for item in decisions.values() if 'cost_reply' in item}
    return dict(text='\n'.join(changes),commands=changes,view=view,rate_owners=rates,rate_choices=choices,cost_replies=costs,
                cancelled_checks=cancelled,conflicting_checks=sorted(conflicts),cancelled=restore)
