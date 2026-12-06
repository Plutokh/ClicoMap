"""Keep conversation turns and calculations tied to their original revisions."""

from copy import deepcopy


REPORT_KINDS = ('comparison','portfolio','requirements','calendar','capacity')
_TRACE_KEYS = ('message','interpreter','local_updates','ai_updates','applied_fields','proposals','failure_code',
               'cost_bindings','window_edit','window_fields','window_reply_source','retry_action','retried_question')
_SCOPE_FIELDS = ('region','region_code','region_name','place','site','site_name','facility','facility_name',
                 'port','berth','vessel','mode','intent','species','pollutant','evaluation_year','reference_year')
_BASIS_SUFFIXES = ('_unit','_period','_basis','_boundary','_scope')
PENDING_INPUTS = 'pending_confirmed_inputs'


def result_revision(state):
    return state.get('result_revision',state['revision'])


def _usable_extraction(result, extraction):
    return (isinstance(extraction,dict) and not extraction.get('read_only')
            and extraction.get('interpreter') in ('local','compatible_llm','local_fallback')
            and isinstance(extraction.get('message'),str)
            and extraction.get('applied_fields')==result['adapter_request']['fields'])


def _same_value(left, right):
    if type(left) is not type(right) and not all(type(value) in (int,float) for value in (left,right)):
        return False
    return left==right


def _model_fields(result):
    fields = result['adapter_request']['fields']
    if result['kind']=='regional_iam':
        from .policy_assessment_handoff import input_values

        return {**fields,**input_values(result['document']['context'])}
    if result['kind']!='pathway':
        if result['kind'] in ('comparison','portfolio') and fields.get('assessment_return'):
            from .policy_assessment_return import input_values as return_values

            return {**fields,**return_values(result)}
        if result['kind']=='comparison' and fields.get('short_policy_schedules'):
            from .policy_assessment_pair_calendar import schedule_values

            return {**fields,**schedule_values(fields)}
        return fields
    from . import pathway_existing_grants, pathway_monthly_edits, pathway_objectives, pathway_order_windows, pathway_payment_edits, pathway_year_targets, policy_assessment_return

    plan = result['document']['request']
    return {**fields, **pathway_order_windows.input_values(plan), **pathway_year_targets.input_values(plan),
            **pathway_objectives.input_values(plan), **pathway_monthly_edits.input_values(plan),
            **pathway_existing_grants.input_values(plan), **pathway_payment_edits.input_values(plan),
            **policy_assessment_return.input_values(result)}


def _matches_model(row, fields):
    return (isinstance(row,dict) and isinstance(row.get('key'),str) and row['key'] in fields
            and 'value' in row and _same_value(fields[row['key']],row['value'])
            and all(isinstance(row.get(key),str) and row[key].strip() for key in ('label','quote')))


def _confirmed_seal(revision, seal, rows):
    from clicomap.planning.documents import fingerprint

    return fingerprint(dict(revision=revision,result=seal,inputs=rows))


def _confirmed_inputs(previous, current, fields, candidates, *, schedule_fields=None):
    """Keep only confirmed source rows with the same value in applied inputs and the model."""
    extraction = current.get('extraction') or {}
    updates, applied = extraction.get('ai_updates'),extraction.get('applied_fields')
    if (extraction.get('interpreter')!='compatible_llm' or extraction.get('read_only')
            or not isinstance(applied,dict) or not isinstance(updates,dict)):
        return []
    if schedule_fields and all(_unchanged(applied,schedule_fields,key) for key in ('start','days','short_policy_schedules')):
        applied={**applied,**{key:value for key,value in fields.items() if key.startswith('pair_')}}
    from .source_draft import evidenced_quotes

    pending = (previous.get('pending_recheck') or {}).get('source_draft') or {}
    dispute = previous.get('input_disambiguation') or {}
    transcript = [*previous.get('messages',()),*current.get('messages',())]
    if retried := extraction.get('retried_question'):
        transcript.append(dict(role='user',content=retried))
    carried=(*pending.get('source_quotes',()),*dispute.get('source_quotes',()))
    quotes = set(evidenced_quotes((row['quote'] for row in candidates),transcript,carried))
    confirmation_fields=('option_number','basis_confirmation')
    selections = set(evidenced_quotes((quote for row in candidates for quote in
                                     (*row.get('context_quotes',()), row.get('scope_quote')) if quote),transcript,carried))
    matching = {}
    for row in candidates:
        key = row['key']
        bound_scope = 'scope_quote' in row or any(field in row for field in confirmation_fields)
        if bound_scope and row.get('scope_quote') not in selections:
            continue
        context=row.get('context_quotes',())
        if any(quote not in selections for quote in context):
            continue
        if (_matches_model(row,fields) and row['quote'] in quotes and key in applied and key in updates
                and _same_value(row['value'],applied[key]) and _same_value(row['value'],updates[key])):
            matching[key] = {name:deepcopy(row[name]) for name in ('key','label','value','quote')}
            if bound_scope:
                matching[key].update({field:row[field] for field in confirmation_fields if field in row},
                                     scope_quote=row['scope_quote'])
            if context:
                matching[key]['context_quotes']=deepcopy(context)
    return list(matching.values())


def _extends_request(previous, current, request):
    old, new = previous.get('question'),current.get('question')
    if not old or not new or not request or new==request:
        return False
    if new.startswith(old+'\n'):
        return True
    if len(new)==4000 and new.endswith(request):
        surviving = new[:-len(request)].rpartition('\n')[0]
        return len(surviving)>=64 and old.endswith(surviving)
    return False


def _unchanged(before, after, key):
    return (key not in before and key not in after or key in before and key in after and _same_value(before[key],after[key]))


def _schedule_fields(route, fields):
    return fields if (route=='comparison' and fields.get('short_policy_schedules')
                      and not fields.get('assessment_return')) else None


def _partial_model_fields(current, schedule):
    fields=current.get('fields',{})
    if schedule:
        from .policy_assessment_pair_calendar import schedule_values

        try:
            return {**fields,**schedule_values(schedule)}
        except (ValueError,KeyError,TypeError,OverflowError):
            return fields
    return fields


def _pending_inputs(previous, current, fields, request):
    """Retain proof across clarification turns within one calculation scope."""
    pending=previous.get(PENDING_INPUTS)
    if not pending or pending['route']!=current.get('route'):
        return {}
    if previous.get('question')!=current.get('question') and not _extends_request(previous,current,request):
        return {}
    old=pending['fields']
    if any(key in old and not _unchanged(old,fields,key) for key in (*_SCOPE_FIELDS,'policy')):
        return {}
    return {row['key']:row for row in pending['rows'] if _matches_model(row,fields)
            and all(_unchanged(old,fields,row['key']+suffix) for suffix in _BASIS_SUFFIXES)}


def pending_calculation(state):
    """Seal the previous calculation while an input change awaits confirmation."""
    if result := state.get('result'):
        return dict(revision=result_revision(state),seal=result['seal'])
    return state.get('fields',{}).get('pending_calculation')


def suspended_calculation(state):
    anchor = state.get('fields',{}).get('pending_calculation')
    if not isinstance(anchor,dict):
        return None
    return next((item for item in reversed(state.get('history', ()))
                 if item['revision']==anchor.get('revision') and item['result']['seal']==anchor.get('seal')),None)


def _carried_inputs(previous, current, result, request):
    former = previous.get('result')
    if previous.get('route')!=current.get('route') or not _extends_request(previous,current,request):
        return {}
    if former:
        revision = result_revision(previous)
    elif held := suspended_calculation(previous):
        revision,former = held['revision'],held['result']
    if not former or former['kind']!=result['kind']:
        return {}
    source = calculation_source(previous,former,revision=revision) or {}
    if not (rows:=source.get('confirmed_inputs')):
        return {}
    old, new = _model_fields(former),_model_fields(result)
    if not all(_unchanged(old,new,key) for key in _SCOPE_FIELDS):
        return {}
    return {row['key']:{**row,'source_revision':row.get('source_revision',source['revision'])}
            for row in rows if _matches_model(row,new)
            and all(_unchanged(old,new,row['key']+suffix) for suffix in _BASIS_SUFFIXES)}


def calculation_source(state, result=None, *, revision=None):
    """Find the interpretation recorded for this exact result and revision."""
    current = state.get('result')
    result = result or current
    if not result or not result.get('seal') or not result.get('adapter_request'):
        return None
    active = bool(current and current.get('seal')==result['seal'] and 'revision' in state)
    if revision is None and active:
        revision = result_revision(state)
    if revision is None:
        return None
    current_revision = active and result_revision(state)==revision
    entry = (state.get('calculation_input') if current_revision else
             next((item.get('calculation_input') for item in state.get('history',())
                   if item['revision']==revision and item['result']['seal']==result['seal']),None))
    if isinstance(entry,dict) and entry.get('revision')==revision and entry.get('seal')==result['seal']:
        evidence = {key:value for key,value in entry.items() if key in ('seal','revision')}
        if result['kind'] in REPORT_KINDS and _usable_extraction(result,entry.get('extraction')):
            evidence['extraction'] = entry['extraction']
        rows = entry.get('confirmed_inputs')
        fields = _model_fields(result)
        if (isinstance(rows,list) and rows and all(_matches_model(row,fields) and all(
                key not in row or type(row[key]) is int and 0<=row[key]<=revision
                for key in ('source_revision','confirmed_turn')) for row in rows)
                and entry.get('confirmed_seal')==_confirmed_seal(revision,result['seal'],rows)):
            evidence.update(confirmed_inputs=rows,confirmed_seal=entry['confirmed_seal'])
        if len(evidence)>2:
            return evidence
    extraction = state.get('extraction')
    if (result['kind'] in REPORT_KINDS and current_revision and state['revision']==revision
            and _usable_extraction(result,extraction)):
        captured = {key:deepcopy(extraction[key]) for key in _TRACE_KEYS if key in extraction}
        if steps := extraction.get('prior_steps'):
            captured['prior_steps'] = [{key:deepcopy(step[key]) for key in _TRACE_KEYS if key in step} for step in steps]
        return dict(revision=revision,seal=result['seal'],extraction=captured)
    return None


def bind_calculation_source(previous, current, candidates=(), *, request=''):
    source = calculation_source(current)
    if result := current.get('result'):
        revision = result_revision(current)
        if source is None:
            source = calculation_source(previous,result,revision=revision)
        if revision==current['revision'] and result.get('adapter_request'):
            actual=_model_fields(result)
            schedule=_schedule_fields(result['kind'],result['adapter_request']['fields'])
            kept = _carried_inputs(previous,current,result,request)
            kept.update(_pending_inputs(previous,current,actual,request))
            if candidates:
                kept.update((row['key'],row) for row in _confirmed_inputs(previous,current,actual,candidates,schedule_fields=schedule))
            if kept:
                rows = list(kept.values())
                source = dict(source or {},revision=revision,seal=result['seal'],confirmed_inputs=rows,
                              confirmed_seal=_confirmed_seal(revision,result['seal'],rows))
    pending=None
    if not current.get('result') and current.get('clarification'):
        schedule=_schedule_fields(current.get('route'),current.get('fields',{}))
        fields=_partial_model_fields(current,schedule)
        kept=_pending_inputs(previous,current,fields,request)
        if candidates:
            kept.update((row['key'],{**row,'confirmed_turn':current['revision']})
                        for row in _confirmed_inputs(previous,current,fields,candidates,schedule_fields=schedule))
        if kept:
            keys={*kept,*_SCOPE_FIELDS,'policy'}
            keys.update(key+suffix for key in kept for suffix in _BASIS_SUFFIXES)
            pending=dict(route=current['route'],fields={key:deepcopy(fields[key]) for key in fields.keys()&keys},
                         rows=deepcopy(list(kept.values())))
    if pending:
        current={**current,PENDING_INPUTS:pending}
    elif PENDING_INPUTS in current:
        current={key:value for key,value in current.items() if key!=PENDING_INPUTS}
    if source is not None:
        return {**current,'calculation_input':source}
    if 'calculation_input' in current:
        return {key:value for key,value in current.items() if key!='calculation_input'}
    return current


def retain_turn(state, text, body):
    """Record a reply while keeping the indices of any existing calculation."""
    held = deepcopy(state)
    if held.get('result'):
        held['result_revision'] = result_revision(state)
    held.update(revision=state['revision']+1,view_request='대화',interpreter='local',
                messages=[*state['messages'][-38:],dict(role='user',content=text),dict(role='assistant',content=body)])
    held['extraction'] = dict(message=text,interpreter='local',read_only=True,applied_fields={})
    held.pop('ai_reply',None)
    return held


def archive_result(state):
    """Store the current calculation once and keep any suspended policy available."""
    result=state.get('result')
    source=calculation_source(state)
    revision=state.pop('result_revision',state['revision'])
    if result is None:return
    history=[entry for entry in state.get('history',[]) if entry['revision']!=revision]
    history.append(dict(revision=revision,result=result,**({'calculation_input':source} if source else {})))
    pins={state.get('forecast_policy',{}).get('result_revision'),state.get('joint_case_history',{}).get('revision')}
    iam=state.get('fields',{}).get('iam_request',{})
    if reference:=iam.get('policy_handoff') or (iam.get('resume_project') or {}).get('policy_handoff'):
        pins.add(reference.get('revision'))
    recent=history[-10:]
    if not pins-{None}:
        state['history']=recent
        return
    kept=[entry for entry in history if entry['revision'] in pins]
    unpinned=[entry for entry in recent if entry['revision'] not in pins]
    limit=10-len(kept)
    keep_revisions={entry['revision'] for entry in [*kept,*unpinned[-limit:]]}
    state['history']=[entry for entry in history if entry['revision'] in keep_revisions]
