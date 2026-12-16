"""A conversation is an editable calculation request, never an executable prompt."""
from .conversation_state import archive_result

from copy import deepcopy
from datetime import date
from functools import partial
import json
import re

from .conversation_models import CAPABILITIES,MODELS,NeedInput,validate_result
from .conversation_parse import local,validate,llm_patch,NUMBERS,RATE_FIELDS


def new_state():
    return dict(messages=[],fields={},route=None,clarification=None,result=None,revision=0,history=[],question='',interpreter='local')


def _say(state,text):
    state['messages'].append(dict(role='assistant',content=text))
    state['messages']=state['messages'][-40:]
    return state


def _pending_field(prompt):
    for field,pattern in [('reduction_pct','NOx 순감축|감축 목표를'),('budget_million','총지출 예산|공공지원금 합계 예산|예약액을 포함한 전체 예산'),('days','시행 일수'),('years','평가할 연수'),
        ('initial_ug_m3','시작 실내'),('outside_ug_m3','실외 PM'),('hours','평가할 시간'),('base_cadr','기준 유효'),
        ('policy_cadr','대안 유효'),('volume_m3','실 체적'),('quantity','사용량'),('base_content','기준 제품'),('policy_content','대안 제품')]:
        if re.search(pattern,prompt):return field
    return None


def _valid_updates(patch,regions,blocked=(),*,day_scope=None):
    kept={}
    for key,value in patch.items():
        if key in blocked:continue
        try:validate({key:value},regions,day_scope=day_scope)
        except (ValueError,TypeError,OverflowError):continue
        kept[key]=value
    return kept


def _extract_with_recheck(text, fields, regions, config, audit, *, voc_density_target=None, calendar_effect=False):
    from .extraction_grounding import capture_audit
    from .provider import Connection, ProviderError
    from .source_selection import SelectionError

    def extract(**kwargs):
        with capture_audit() as proposals:
            try:
                if voc_density_target:
                    kwargs['voc_density_target']=voc_density_target
                if calendar_effect:
                    kwargs['calendar_effect']=True
                route, updates = llm_patch(text, fields, regions, config, **kwargs)
                statuses = {row['status'] for row in proposals}
                if not updates and 'rejected' in statuses and 'omitted' not in statuses:
                    raise ValueError('원문에서 확인한 AI 제안이 없습니다.')
                return route, updates
            finally:
                audit[:] = proposals

    try:
        route, updates = extract()
    except ValueError as error:
        if isinstance(error, SelectionError):
            raise
        correctable = error.code in {'schema_mismatch', 'output_format', 'output_incomplete'} if isinstance(error, ProviderError) else any(
            row['status'] == 'rejected' for row in audit)
        if not isinstance(config, Connection) or not correctable:
            raise
        hint = [dict(key=row['key'], reason=row['reason']) for row in audit if row['status'] == 'rejected'][:6]
        return extract(repair_hint=hint or [{'reason': '반환 형식 오류. 원문에 근거한 조건만 스키마에 맞게 반환.'}])
    omitted = {row['key']:row['reason'] for row in audit if row['status']=='omitted'}
    if not omitted or not isinstance(config, Connection):
        return route, updates
    first_audit = list(audit)
    try:
        _, recovered = extract(repair_hint=[dict(key=key,reason=reason) for key,reason in omitted.items()])
    except (ValueError,OSError,TypeError,KeyError):
        audit[:] = first_audit
        return route, updates
    audit[:] = first_audit + [row for row in audit if row['key'] in omitted]
    return route, {**updates,**{key:value for key,value in recovered.items() if key in omitted}}


def _respond(state,text,resources,*,use_llm=False,config=None,today=None,comparison_focus=None,comparison_turn=None,report_edit=None):
    s=deepcopy(state or new_state())
    if s.get('emission_intent'):
        from .emission_review_question import _clear_intent

        _clear_intent(s)
    calendar_effect=s.pop('read_calendar_effect_input',False)
    s.pop('policy_tradeoff',None)
    previous_guidance=s.pop('scope_guidance',None)
    if not isinstance(text,str) or not 1<=len(text.strip())<=4000:raise ValueError('질문을 1~4,000자로 입력하세요.')
    user_text=text.strip();today=today or date.today().isoformat();date.fromisoformat(today)
    from .capacity_intake import asks_paid_count, notice_regions
    from .report_attachment import support_count_text

    text=comparison_turn['text'] if comparison_turn else support_count_text(user_text)

    if s.get('fields',{}).get('quantity_mode') == 'support_count_v1' and asks_paid_count(text):
        from .conversation_state import retain_turn
        from .region_intake import resolve

        saved = (s.get('result') or {}).get('document',{})
        request = saved.get('request',{})
        region, region_issue = resolve(text,resources['regions'])
        asked_years = {int(year) for year in re.findall(r'(?<!\d)(20\d{2})\s*년',text)}
        same_scope = not region_issue and region in (None,request.get('region')) and asked_years <= {request.get('program_year')}
        if same_scope and (outcome := saved.get('reported_support_outcome')):
            reply = (f"{request['region_name']} {request['program_year']}년 공표 지원 실적은 {outcome['units']:,}대입니다. "
                     '지급이 완료된 대수나 실제 지출은 지급·정산 자료에서 추가 확인할 수 있습니다.')
        else:
            reply = ('이 분석에 실제 지급 대수는 들어 있지 않습니다. 지급 실적을 확인하려면 '
                     '해당 지역·연도의 보조금 지급 또는 사업 정산 자료를 연결해야 합니다.')
        return retain_turn(s,user_text,reply)
    old=s.get('result')
    archive_result(s)
    s['result']=None;s['revision']+=1
    s['messages'].append(dict(role='user',content=user_text))
    prior_prompt=(s.get('clarification') or {}).get('prompt','')
    prior_choices=(s.get('clarification') or {}).get('choices',[])
    old_fields=deepcopy(s.get('fields',{}));old_route=s.get('route')
    regions = notice_regions(text, resources['regions'], old_fields)
    if regions is not resources['regions']:
        resources = {**resources, 'regions': regions}
    if 'vehicle_scope' in old_fields.get('unmodeled_conditions','').split('|') and text=='공개 근거·대용값으로 예비 비교':
        prompt='차량을 어떤 방식으로 개선하려고 하나요? 차량 교체, 배출저감장치 설치, 운행제한 중 검토할 수단과 대상 차종을 알려주세요.'
        s['clarification']=dict(prompt=prompt,choices=[],reason='대용값 동의로 미확인 정책 수단을 결정하지 않습니다.')
        return _say(s,prompt)
    if s.get('explanation_only_scope') and (re.search(r'새\s*질문|처음부터',text) or
            re.search(r'차량\s*(?:운행)?\s*(?:제한|규제)|통행\s*규제|사업장\s*가동\s*조정',text)
            and not re.search(r'단열|창호|같이|함께|추가',text)):
        old_fields.pop('execution_scope',None);s.pop('explanation_only_scope',None)
    from .interpretation import retain_steps

    steps=deepcopy(s.get('extraction_history',[]))
    if old_extraction := s.get('extraction'):
        if not old_extraction.get('read_only') and old_extraction.get('interpreter') in ('local','compatible_llm','local_fallback'):
            steps.append({k:deepcopy(v) for k,v in old_extraction.items() if k!='prior_steps'})
    s['extraction_history']=retain_steps(steps,old_fields)
    s['extraction']=dict(message=user_text,interpreter='local',local_updates={},ai_updates={},proposals=[],conflicts=[],
                         applied_fields={},prior_steps=deepcopy(s['extraction_history']))
    from . import comparison_checks

    previous_recheck=s.pop('pending_recheck',None)
    pending_evidence=((previous_recheck or {}).get('source_draft') or {}).get('source_quotes',())
    comparison_queue=comparison_checks.open_checks(previous_recheck) if old_route=='comparison' else []
    queued_costs={check['keys'][0]:check for check in comparison_queue if check['kind']=='cost'}
    if comparison_queue and comparison_checks.owns_prompt(previous_recheck):
        previous_recheck=None
    pending_keys=(previous_recheck or {}).get('keys',[])
    density_target=pending_keys[0] if old_route=='voc' and pending_keys in (['base_density'],['policy_density']) else None
    from .voc_intake import allows_short_air_edit
    from .policy_constraints import unpack

    traffic_context = old_route == 'comparison' and (
        old_fields.get('policy') == 'vehicle_restriction' or 'vehicle_restriction' in unpack(old_fields.get('included_policies'))
        or bool(old_fields.get('traffic_scheme')) or bool(old_fields.get('short_pair_scope'))
    )
    industry_context = old_route == 'comparison' and 'industrial_operation' in (
        {old_fields.get('policy')} | unpack(old_fields.get('included_policies')))
    route,patch,issues=(local(text,resources['regions'],None,today,portfolio_context=old_route=='portfolio',
        shore_context=old_route=='shore',traffic_context=traffic_context,industry_context=industry_context,voc_context=old_route=='voc',
        voc_density_target=density_target,voc_short_airborne=old_route=='voc' and allows_short_air_edit(old_fields),
        boiler_uptake_context=old_route=='portfolio' and 'boiler_planned_quantity' in old_fields,
        support_count_context=old_fields.get('quantity_mode')=='support_count_v1') if text else (None,{},[]))
    from . import short_comparison as paired
    from . import emission_review_question as result_view
    pair_quotes = {}
    pair_context_quotes = {}
    rate_owners=(comparison_turn or {}).get('rate_owners',{})
    rate_choices=(comparison_turn or {}).get('rate_choices',{})
    cancelled_checks=set((comparison_turn or {}).get('cancelled_checks',()))
    conflicting_checks=set((comparison_turn or {}).get('conflicting_checks',()))
    resolved_rates={}
    if rate_owners:
        from .extraction_grounding import grounded_numeric

        route='comparison'
        for check_id,rate_owner in rate_owners.items():
            resolved_rates[check_id]=[]
            for key,held in rate_owner['rates'].items():
                revised_value=patch.pop(key,None)
                if key=='nox_pct':
                    patch.pop('reduction_pct',None)
                intended=paired.scoped_rates({key:held if revised_value is None else revised_value},rate_owner['owners'])
                resolved_rates[check_id].extend(intended)
                for scoped_key,value in intended.items():
                    if scoped_key in patch:
                        continue
                    patch[scoped_key]=value
                    if revised_value is None:
                        pair_quotes[scoped_key]=rate_owner['choice_quote']
                        pair_context_quotes[scoped_key]=[*rate_owner.get('context_quotes',()),rate_owner['source_quote']]
                    else:
                        pair_quotes[scoped_key]=next((part for part in comparison_turn['commands']
                            if grounded_numeric(key,value,part,part)),user_text)
                        pair_context_quotes[scoped_key]=[rate_owner['choice_quote']]
    if comparison_focus:
        route,patch,issues='comparison',{'primary_pollutant':comparison_focus['value']},[]
        old_fields.pop('joint_review_species',None)

    pair_opening = paired.opening(text) and not any(key in patch for key in ('years','traffic_scheme'))
    pair_active = old_route=='comparison' and paired.active(old_fields) and not paired.FRESH.search(text) and patch.get('group')!='long'
    pair_scope = pair_opening or pair_active and route in (None,'comparison')
    presentation=None
    explicit_criterion=bool(comparison_focus or patch.get('primary_pollutant'))
    if old_route=='comparison' and route in (None,'comparison') and not paired.FRESH.search(text):
        presentation=(comparison_turn['view'] if comparison_turn else result_view.requested_display(text,patch)) or s.get(result_view.DISPLAY)
    if presentation:
        s[result_view.DISPLAY]=presentation
        if presentation['species'] and not comparison_focus:
            criteria=result_view.criterion_species(text)
            explicit_criterion=bool(criteria)
            if len(criteria)==1:
                patch['primary_pollutant']=criteria[0]
                patch.pop('joint_review_species',None)
                old_fields.pop('joint_review_species',None)
            elif not criteria:
                patch.pop('primary_pollutant',None)
                patch.pop('joint_review_species',None)
    else:
        s.pop(result_view.DISPLAY,None)
    pair_calendar_sources = []
    pair_calendar_prompt = None
    preserved_rate = False
    preserved_costs=set()
    covered_rate_checks=set()
    owned = {}
    new_comparison_checks=[]
    cost_issues=[]
    if pair_scope:
        from .policy_constraints import unpack
        route = 'comparison'
        if pair_opening:
            patch.update(group='short', **{paired.KEY:paired.VERSION})
        if (not ({'primary_pollutant','joint_review_species'}&patch.keys())
                and (not (presentation and presentation['species']) or explicit_criterion)
                and (asked_species:=paired.requested_pollutant(text))):
            patch['primary_pollutant']=asked_species
        if 'primary_pollutant' in patch and 'joint_review_species' not in patch and paired.FOCUS_CHANGE.search(text):
            old_fields.pop('joint_review_species',None)
        removed, added = paired.excluded_aliases(text), paired.included_aliases(text)
        if removed or added:
            patch['excluded_policies'] = '|'.join(sorted(unpack(patch.get('excluded_policies'))|removed))
            patch['included_policies'] = '|'.join(sorted((unpack(patch.get('included_policies'))|added)-removed))
        owned, cost_issues = paired.owned_costs(text,untouched=preserved_costs)
        if pair_active and (comparison_turn or presentation or RATE_FIELDS&patch.keys()
                            or owned or cost_issues or preserved_costs) and not paired.SINGLE_CANDIDATE.search(text):
            # Naming the owner of an edited input does not narrow the roster.
            patch.pop('policy',None)
        confirming_effect=(previous_recheck or {}).get('origin')=='model_missing_input' and (
            (previous_recheck or {}).get('context',{}).get('effect_keys') or
            set(pending_keys)&{'industrial_activity_pct','vehicle_activity_pct'})
        from .comparison_rates import rate_directions

        basis_parts=(comparison_turn or {}).get('view') or {}
        authored='\n'.join(part for part,_ in result_view._followup_parts(user_text)
                           if part not in basis_parts['basis_clauses']) if basis_parts.get('basis_clauses') else user_text
        directions=list(rate_directions(authored)) if (pair_active or pair_opening) and '%' in authored else []
        protecting=any(direction.retain or direction.decline for direction in directions)
        inspect_rates=(comparison_turn or comparison_queue or protecting or not confirming_effect and not paired.is_review(text))
        if pair_opening or pair_active and inspect_rates:
            commands=comparison_turn['commands'] if comparison_turn else [part for part,held in result_view._followup_parts(text) if not held]
            candidates=paired.candidates_after_edit(old_fields if pair_active else {},patch)
            unbound,rate_quotes,preserved_rate=comparison_checks.bind_rate_clauses(
                patch,candidates,commands,user_text,revisions_only=not pair_active,directions=directions)
            if preserved_rate and not explicit_criterion:
                patch.pop('primary_pollutant',None)
            new_comparison_checks.extend(comparison_checks.revise_candidates(check,candidates) for check in rate_choices.values())
            new_comparison_checks.extend(unbound)
            pair_quotes.update(rate_quotes)
            allowed=set(candidates)
            for check in comparison_queue:
                check_id=check['id']
                if check_id in cancelled_checks or check_id in rate_choices:
                    continue
                if check['kind']=='cost':
                    if check_id in conflicting_checks:
                        message=f"{paired.COST_LABELS[check['keys'][0]]}에 적용할 금액을 하나만 알려주세요."
                        new_comparison_checks.append(dict(check,prompt='금액이 두 개 이상입니다. '+message))
                    continue
                invalid_selection=check_id in resolved_rates and set(rate_owners[check_id]['owners'])-allowed
                if invalid_selection:
                    for key in resolved_rates.pop(check_id):
                        patch.pop(key,None);pair_quotes.pop(key,None);pair_context_quotes.pop(key,None)
                pending_check=check
                if check_id not in resolved_rates and directions:
                    pending_check=comparison_checks.revise_pending_direction(check,directions,candidates,patch)
                    if pending_check is None:
                        covered_rate_checks.add(check_id)
                        continue
                if check_id not in resolved_rates and (invalid_selection or check_id in conflicting_checks or
                                                        check['context']['candidates']!=candidates or pending_check is not check):
                    prefix=('선택하신 정책은 후보에서 제외됩니다. ' if invalid_selection else
                            '적용할 정책이나 감축률을 여러 가지로 말씀하셨습니다. ' if check_id in conflicting_checks else '')
                    new_comparison_checks.insert(0,comparison_checks.revise_candidates(pending_check,candidates,prefix=prefix))
        if pair_active and basis_parts.get('basis_clauses'):
            from .comparison_basis import inherited_changes
            from .novice_language import InputIssue

            reference=old or next((entry['result'] for entry in reversed(s['history'])
                                   if result_view.supports(entry['result']) and
                                   entry['result']['document']['request']['region']==old_fields.get('region')),None)
            inherited,unresolved_basis=inherited_changes(reference,basis_parts,comparison_turn['commands'])
            for key,(value,quote,source) in inherited.items():
                if (key in patch and patch[key]!=value) or (key in owned and owned[key][0]!=value):
                    patch.pop(key,None)
                    owned.pop(key,None)
                    issues.append(InputIssue('같은 조건에 적은 값이 서로 다릅니다. 적용할 값을 하나 알려주세요.',key))
                    continue
                if key in paired.COST_KEYS:
                    owned[key]=(value,quote)
                else:
                    patch[key]=value
                    pair_quotes[key]=quote
                pair_context_quotes[key]=[source]
            if unresolved_basis:
                issues.append(InputIssue('바꿀 값을 어느 정책의 감축률, 비용 항목 또는 예산에 적용할지 알려주세요.'))
        if pair_active:
            from .source_draft import evidenced_quotes

            cost_replies=(comparison_turn or {}).get('cost_replies',{})
            for key,cost_reply in cost_replies.items():
                value,quote=cost_reply['value'],cost_reply['quote']
                if value is None:
                    cost_issues.append(paired.cost_unit_issue(key))
                elif key in owned and owned[key][0]!=value:
                    from .novice_language import InputIssue

                    owned.pop(key)
                    cost_issues.append(InputIssue('같은 후보의 비용에 두 금액이 있습니다. 적용할 금액을 하나만 알려주세요.',key))
                else:
                    owned[key]=(value,quote)
                    earlier=queued_costs[key]['quote']
                    pair_context_quotes[key]=evidenced_quotes([earlier],s['messages'],pending_evidence)
        if owned or cost_issues or preserved_costs:
            for key in paired.BASE_COSTS|preserved_costs:
                patch.pop(key,None)
            patch.update({key:value for key,(value,_) in owned.items()})
            for key,(value,quote) in owned.items():
                if quote not in user_text and comparison_turn:
                    # Clause separators can be normalized before parsing, but evidence must be literal.
                    quote=next((part for part in comparison_turn['commands']
                                if (match:=paired.owned_costs(part)[0].get(key)) and match[0]==value),user_text)
                pair_quotes[key]=quote
            issues.extend(cost_issues)
        from . import policy_assessment_pair_calendar as pair_calendar
        scoped_activity,activity_issues=pair_calendar.scoped_activity(text)
        for key,(value,quote) in scoped_activity.items():
            patch.setdefault(key,value)
            if patch[key]==value:
                pair_quotes[key]=quote
        issues.extend(activity_issues)
        if not paired.is_review(text):
            candidates=paired.requested_candidates({**old_fields,
                'excluded_policies':patch.get('excluded_policies',old_fields.get('excluded_policies',''))})
            draft=deepcopy(s.get(pair_calendar.DRAFT)) if pair_active else None
            schedule_before=old_fields if pair_active else {}
            draft,pair_calendar_prompt,schedule,pair_calendar_sources=pair_calendar.stage_opening(draft,text,schedule_before,candidates)
            if draft:
                s[pair_calendar.DRAFT]=draft
                calendar_keys={'traffic_week','traffic_calendar','traffic_months','traffic_recheck',
                               'calendar_end','calendar_recheck','start_month','period_months','start','days'}
                issues=[issue for issue in issues if not (keys:=set(getattr(issue,'input_keys',()))) or not keys<=calendar_keys]
                for key in calendar_keys:
                    patch.pop(key,None)
                    if key not in ('start','days'):
                        old_fields.pop(key,None)
                patch.update(schedule)
    # A new ranking criterion is a continuation, including across the legacy
    # comparison/portfolio boundary. Never drop the place, budget or horizon.
    from .extraction_grounding import priority_species, repeated_limits
    repeated_targets = old_route=='portfolio' and any(key.endswith('_minimum_tonnes') for key in repeated_limits(text))
    target_pending = old_route=='portfolio' and any(
        key.endswith('_minimum_tonnes') for key in (previous_recheck or {}).get('limit_conflicts',{}))
    if (repeated_targets or target_pending) and route in (None,'comparison') and not patch.get('policy'):
        route=old_route
    priority=set(priority_species(text,include_targets=not repeated_targets))
    dust_types = {'PM10', 'PM2.5', 'TSP'}
    joint_dust = None
    if re.search(r'직접\s*(?:나오는|배출되는)\s*먼지', text) and re.search(r'같이|함께|동시에|둘\s*다', text):
        from .extraction_grounding import positive_species
        from .novice_language import InputIssue

        named = set(positive_species(text))
        if named and not named & dust_types:
            issue = InputIssue('직접 배출 먼지는 PM2.5, PM10, 총먼지 중 무엇을 뜻하나요?',
                               'primary_pollutant', 'portfolio_goal')
            issue.joint_species = sorted(named)
            issues.insert(0, issue)
    elif (previous_recheck or {}).get('joint_species') and not re.search(r'새\s*질문|처음부터|다른\s*정책', text):
        from .extraction_grounding import positive_species

        confirmed_dust = set(positive_species(text)) & dust_types
        joined = len(confirmed_dust) > 1 and bool(re.search(r'둘\s*다|함께|같이|모두|각각', text))
        if len(confirmed_dust) == 1 or joined:
            joint_dust = '|'.join((*previous_recheck['joint_species'], *sorted(confirmed_dust)))
            patch['joint_review_species'] = joint_dust
            route = old_route
    priority_followup=bool(old_route in ('comparison','portfolio') and len(priority)==1 and
        re.search(r'말고|대신|초점|우선.*바|기준.*바',text) and not re.search(r'새\s*질문|처음부터|다른\s*정책',text))
    if priority_followup:
        species=next(iter(priority));route=old_route
        patch['portfolio_goal' if old_route=='portfolio' else 'primary_pollutant']=species
    effect_inputs=RATE_FIELDS|{'activity_pct','vehicle_activity_pct','industrial_activity_pct','reduction_pct','industrial_reduction_pct'}
    effect_followup=bool(old_route=='comparison' and effect_inputs&patch.keys() and
        set(patch)<=(effect_inputs|{'policy','primary_pollutant','view_purpose','portfolio_goal'}) and
        not re.search(r'새\s*질문|처음부터|다른\s*정책|(?:사업장|차량|정책)만|단독|하나만',text))
    if (old_route=='comparison' and not old_fields.get('policy') and effect_inputs&patch.keys()
            and not re.search(r'새\s*질문|처음부터|다른\s*정책|(?:사업장|차량|정책)만|단독|하나만',text)):
        patch.pop('policy',None)  # A named candidate's rate update keeps the comparison roster.
    if re.search(r'새\s*질문|처음부터|다른\s*정책',text):
        route,patch,issues=local(text,resources['regions'],None,today)
    if old_route in ('comparison','portfolio') and route in (None,old_route) and not patch.get('region') and re.search(r'서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충청|전라|경상|제주|뉴욕|런던|도쿄',text):
        issues.append('대상 시도와 시군구를 함께 알려주세요. 지역만으로 기존 계산을 다시 실행하지 않습니다.')
        route=old_route
    pending=_pending_field(prior_prompt)
    if s.get('pending_fixed_quantity'):pending=s['pending_fixed_quantity']+'_quantity'
    if previous_recheck and len(previous_recheck['keys'])==1:pending=previous_recheck['keys'][0]
    from .target_basis import (AVERAGE_FIELDS,TOTAL_FIELDS,framed_targets,goal_basis_reply,legacy_frame_inputs,
                               legacy_goal_companion,mask_goal_spans,merge_legacy_goals)

    limit_source=None
    goal_sources=[]
    goal_spans=[]
    framed_fields=set()
    saved_basis=(previous_recheck or {}).get('goal_basis',{})
    same_policy=(not re.search(r'새\s*질문|처음부터|다른\s*정책',text)
                 and (not patch.get('policy') or patch.get('policy')==old_fields.get('policy')))
    if route=='portfolio' or same_policy and old_route=='portfolio' and route in (None,'comparison'):
        from .conversation_parse import LABELS
        from .conversation_state import retain_turn
        from .dialogue_updates import _parts
        from .source_draft import evidenced_quotes

        goals,goal_issues,goal_sources,goal_spans,species=legacy_frame_inputs(text,LABELS)
        framed_fields={TOTAL_FIELDS[item] for item in species}
        if framed_fields:
            patch.pop('minimum_tonnes',None)
            for field in framed_fields:
                patch.pop(field,None)
            issues=[issue for issue in issues if not framed_fields.intersection(getattr(issue,'input_keys',()))]
            for fields in (patch,old_fields):
                if encoded:=fields.get('feasibility_recheck'):
                    kept=[item for item in json.loads(encoded) if item['field'] not in framed_fields]
                    if kept:
                        fields['feasibility_recheck']=json.dumps(kept,ensure_ascii=False,separators=(',',':'))
                    else:
                        fields.pop('feasibility_recheck',None)
            if (previous_recheck or {}).get('context',{}).get('field') in framed_fields:
                previous_recheck=None
            patch.update(goals)
            issues.extend(goal_issues)
            route='portfolio'
        if same_policy and (draft:=saved_basis.get(pending)) and 'value' in draft:
            replies=[(frame,clause) for clause in _parts(text) if (frame:=goal_basis_reply(clause))]
            if replies:
                frame,confirmation=replies[0]
                quote=draft['quote']
                values=[amounts[0]/1000 for item,_,amounts,kind in framed_targets(quote)
                        if item==draft['species'] and kind=='annual']
                field=AVERAGE_FIELDS[draft['species']] if frame=='average' else pending
                value=draft['value']
                if (any(other!=frame for other,_ in replies) or values!=[value]
                        or not evidenced_quotes([quote],state['messages'])
                        or field in patch and patch[field]!=value):
                    return retain_turn(state,text,prior_prompt)
                patch[field]=value
                route='portfolio'
                goal_sources.append(dict(key=field,value=value,label=LABELS[field],quote=quote,
                                         scope_quote=confirmation,basis_confirmation=frame))
    if same_policy and (offered:=(previous_recheck or {}).get('limit_options',{}).get(pending)):
        from .conversation_parse import LABELS
        from .conversation_state import retain_turn
        from .dialogue_updates import _parts
        from .grounded_reply import limit_reference
        from .source_draft import evidenced_quotes

        values=offered['values']
        references=[(position,clause) for clause in _parts(text) if (position:=limit_reference(clause,len(values),pending)) is not None]
        if references:
            position,confirmation=references[0]
            recovered={}
            if 'basis' in offered:
                _,basis_issues,_,_,_=legacy_frame_inputs(offered['quote'],LABELS)
                recovered={issue.input_keys[0]:issue.limit_options for issue in basis_issues if hasattr(issue,'limit_options')}
            else:
                repeated_limits(offered['quote'],alternatives=recovered)
            if (any(other!=position for other,_ in references) or type(position) is not int or not 1<=position<=len(values)
                    or recovered.get(pending)!=offered or not evidenced_quotes([offered['quote']],state['messages'])):
                return retain_turn(state,text,'앞서 제시한 값 중 적용할 하나의 번호나 값과 단위를 알려주세요.\n\n'+prior_prompt)
            value=values[position-1]
            if pending in patch and patch[pending]!=value:
                return retain_turn(state,text,'고른 번호와 함께 적은 값이 달라요. 최종값을 하나만 알려주세요.\n\n'+prior_prompt)
            patch[pending]=value
            if pending=='years':
                patch['group']='long'
            if route in (None,'comparison','portfolio') and not patch.get('policy'):
                route=old_route
            limit_source=dict(key=pending,label=LABELS[pending],value=value,quote=offered['quote'],
                              option_number=position,scope_quote=confirmation)
    typed_target_reply = False
    if (pending and pending not in saved_basis and pending.endswith(('_minimum_tonnes','_annual_average_tonnes'))
            and pending in (previous_recheck or {}).get('limit_conflicts',{})):
        from .extraction_grounding import reduction_limit_reply

        tonnes = reduction_limit_reply(text)
        if tonnes is not None:
            patch[pending]=tonnes
            route=old_route
            typed_target_reply=True
    from .feasibility_intake import choices as feasibility_choices,nonincrease,resolve_mass_role,declared_mass,update_cap_check,INTENT
    mass_entry=declared_mass(text)
    if mass_entry and mass_entry['field'] in framed_fields:
        mass_entry=None
    if previous_recheck and previous_recheck.get('context',{}).get('declared_target') and re.search(r'새\s*질문|처음부터|다른\s*정책',text):
        previous_recheck=None;pending=None
        old_fields.pop('feasibility_recheck',None)
    confirmed_mass=None
    if previous_recheck and previous_recheck.get('origin')=='feasibility_recheck':
        item=previous_recheck['context'];resolved=False
        if item['kind'] in ('ambiguous_mass_role','invalid_mass'):
            answer=resolve_mass_role(item,text)
            if answer['status']=='confirmed_reduction':patch[item['field']]=answer['tonnes'];resolved=True
            elif answer['status']=='absolute_emission_cap_unavailable':
                if item.get('declared_target'):
                    item=dict(item,confirmed_cap=True,amount=answer['amount'],unit=answer['unit'])
                else:
                    previous_recheck['prompt']='배출량 상한은 기준 배출량과 평가 범위가 필요합니다. 현재 감축 목표로 바꾸지 않습니다. 감축 목표라면 물질·양·단위를 명시해 주세요.'
        elif item['kind'].startswith('nonincrease_'):
            positive,_,released=nonincrease(text)
            if item['field'] in positive:patch[item['field']]=0.;resolved=True
            elif item['species'] in released:
                old_fields.pop(item['field'],None);patch['released_nonincrease']='|'.join(sorted(set(filter(None,old_fields.get('released_nonincrease','').split('|')))|set(released)));resolved=True
        if resolved:
            if item.get('declared_target'):
                route=old_route or (route if route=='portfolio' or patch.get('policy') else None)
                confirmed_mass=(item['species'],patch[item['field']])
            else:
                route=old_route or 'portfolio';patch.pop('policy',None);patch.pop('specialist_kind',None)
            remaining=[x for x in json.loads(old_fields.get('feasibility_recheck','[]')) if x['field']!=item['field']]
            if remaining:old_fields['feasibility_recheck']=json.dumps(remaining,ensure_ascii=False,separators=(',',':'))
            else:old_fields.pop('feasibility_recheck',None)
            patch.pop('feasibility_recheck',None)
            issues=[i for i in issues if getattr(i,'feasibility_context',None)!=item]
            previous_recheck=None;pending=None
        else:
            if item.get('declared_target'):
                kept=_valid_updates(patch,resources['regions'],{'minimum_tonnes',item['field'],'feasibility_recheck'})
                if item.get('confirmed_cap'):
                    scope_keys={'region','days','years','start','calendar_end','period_months','policy','execution_focus'}
                    scope_changed=any(old_fields.get(key)!=kept[key] for key in scope_keys&kept.keys())
                    item=update_cap_check(item,text,scope_changed)
                    previous_recheck.update(context=item,prompt=item['prompt'])
                old_fields.update(kept)
                old_fields['feasibility_recheck']=json.dumps([item],ensure_ascii=False,separators=(',',':'))
                s['extraction'].update(local_updates=deepcopy(kept),applied_fields=deepcopy(old_fields))
                if previous_guidance:s['scope_guidance']=previous_guidance
            s['fields']=old_fields;s['route']=old_route;s['pending_recheck']=previous_recheck
            prompt=previous_recheck['prompt'];s['clarification']=dict(prompt=prompt,choices=feasibility_choices(item),reason='감축량과 배출상한 또는 제약의 적용 여부를 임의로 정하지 않습니다.')
            return _say(s,prompt)
    if mass_entry and not confirmed_mass:
        field=mass_entry['field']
        if 'tonnes' in mass_entry:
            patch[field]=mass_entry['tonnes']
        elif not any(getattr(issue,'feasibility_context',{}).get('field')==field for issue in issues):
            from .novice_language import InputIssue

            patch.pop(field,None);patch.pop('minimum_tonnes',None)
            old_fields.pop(field,None);old_fields.pop('minimum_tonnes',None)
            patch['feasibility_recheck']=json.dumps([mass_entry],ensure_ascii=False,separators=(',',':'))
            issue=InputIssue(mass_entry['prompt'],field)
            issue.feasibility_context=mass_entry
            issues.append(issue)
            if previous_guidance:s['scope_guidance']=previous_guidance
    simple=re.fullmatch(r'\s*(-?\d+(?:\.\d+)?)\s*%?\s*',text)
    if simple and pending=='budget_million':
        s['fields']=old_fields;s['route']=old_route
        prompt='금액 단위를 함께 알려주세요. 예: 예산50만원, 예산5천만원. 숫자만으로 백만원·만원을 정하지 않습니다.'
        s['clarification']=dict(prompt=prompt,choices=[],reason='예산 단위를 임의로 추정하지 않습니다.')
        s['pending_recheck']={**(previous_recheck or {}),'keys':['budget_million'],'prompt':prompt};return _say(s,prompt)
    if pending=='budget_million' and re.fullmatch(r'[\d,.영공일이삼사오육칠팔구십백천만억조\s]+(?:원)?',text):
        _,money_patch,money_issues=local('예산 '+text,resources['regions'],None,today,portfolio_context=old_route=='portfolio')
        if 'budget_million' in money_patch:patch['budget_million']=money_patch['budget_million'];issues.extend(money_issues)
        else:
            s['fields']=old_fields;s['route']=old_route
            prompt='금액 단위를 함께 알려주세요. 예: 예산50만원, 예산5천만원. 숫자만으로 백만원·만원을 정하지 않습니다.'
            s['clarification']=dict(prompt=prompt,choices=[],reason='미확인 금액 때문에 이전 지역·기간·후보 조건을 지우지 않습니다.')
            s['pending_recheck']={**(previous_recheck or {}),'keys':['budget_million'],'prompt':prompt};return _say(s,prompt)
    budget_slot_reply=None
    if pending=='budget_million':
        from .novice_language import budget_reply

        budget_slot_reply=budget_reply(text)
        if budget_slot_reply is not None:patch.setdefault('budget_million',budget_slot_reply)
    if pending=='unit_support_krw' and 'unit_support_krw' not in patch:
        from .capacity_intake import unit_reply
        value=unit_reply(text)
        if value is not None:
            patch['unit_support_krw']=value
            if not re.search(r'예산|합계|총액',text):patch.pop('budget_million',None);patch.pop('tariff',None)
    if simple and '%' in text and pending in ('boiler_quantity','boiler_capacity','bus_quantity','bus_capacity','boiler_applicants'):
        prompt='신청 비율과 설치·지원 대수를 구분해야 합니다. 실제 효과를 계산할 가구·대수를 숫자로 알려주세요.'
        s['fields']=old_fields;s['route']=old_route;s['clarification']=dict(prompt=prompt,choices=[],reason='비율 숫자를 실제 가구·대수로 자동 대입하지 않습니다.')
        s['pending_recheck']=dict(keys=[pending],prompt=prompt,origin=(previous_recheck or {}).get('origin','model_missing_input'))
        return _say(s,prompt)
    if simple and pending in NUMBERS:patch[pending]=float(simple[1])
    previous_input=previous_recheck or {}
    missing_effect_keys=previous_input.get('context',{}).get('effect_keys',[])
    activity_recheck=pending in ('industrial_activity_pct','vehicle_activity_pct')
    if pair_active and previous_input.get('origin')=='model_missing_input' and (missing_effect_keys or activity_recheck):
        quotes,effect_issues=paired.bind_effect_reply(text,patch,missing_effect_keys or [pending])
        pair_quotes.update(quotes)
        issues.extend(effect_issues)
        if not effect_issues and (effect_inputs|{'primary_pollutant','joint_review_species','included_policies','excluded_policies'})&patch.keys():
            previous_recheck=None
    if (pending=='boiler_quantity' and 'boiler_quantity' not in patch and
            ('boiler_planned_quantity' in old_fields or previous_input.get('origin')=='report_year_recheck')):
        count=re.fullmatch(r'(\d{1,3}(?:,\d{3})+|\d+)\s*대\s*(?:입니다|이에요|이요|로|요)?[.!]?',text)
        if count:
            patch['boiler_quantity']=float(count[1].replace(',',''))
    from .capacity_intake import transition as capacity_transition
    if report_edit:
        for key in report_edit.cleared:
            old_fields.pop(key,None)
        patch = dict(report_edit.updates, year=report_edit.year, quantity_mode='support_count_v1')
        s['question'] = report_edit.question
        previous_recheck = None
        capacity_question = None
    else:
        old_fields,patch,capacity_question=capacity_transition(old_fields,patch,text,previous_recheck,old)
    if patch.get('quantity_mode') in ('effects_requested','support_count_v1'):route='portfolio'
    if capacity_question:
        capacity_question=deepcopy(capacity_question);capacity_field=capacity_question.pop('field','boiler_quantity');capacity_origin=capacity_question.pop('origin','capacity_effect_quantity')
        s['fields']=old_fields|patch;s['route']='portfolio';s['question']=(s.get('question','')+'\n추가 조건: '+text)[-4000:]
        s['extraction'].update(local_updates=deepcopy(patch),applied_fields=deepcopy(s['fields']))
        s['clarification']=capacity_question
        s['pending_recheck']=dict(keys=[capacity_field],prompt=capacity_question['prompt'],origin=capacity_origin)
        return _say(s,capacity_question['prompt'])
    if previous_recheck and '신청 가구' in previous_recheck['prompt']:
        for uptake_key in ('boiler_quantity','boiler_capacity'):
            if previous_recheck['keys']==[uptake_key] and uptake_key in patch:
                patch.setdefault('uptake_basis','confirmed_execution')
    if old_route in ('comparison','portfolio') and patch.get('view_purpose') and route in (None,'specialist') and not re.search(r'새\s*질문|처음부터|다른\s*정책',text):
        if route is None or patch.get('specialist_kind')=='history':route=old_route;patch.pop('specialist_kind',None)
    choices={'설명용 목표·비용 가정 사용','설명용 실내 조건 사용','보조 실내 조건을 가정해 계산','자료 기준 기간으로 비교',
        '보유 배출 기준연도로 검토','연단위로 비교','효과만 먼저 보기','감축 목표를 직접 입력할게요',
        '차량 후보 비용에 적용','사업장 후보 비용에 적용','두 후보에 같은 비용 적용'}
    choices.update({'공개 근거·대용값으로 예비 비교','현장 물량을 입력할게요','연결된 차량 장치·LNG 보일러로 검토',
        '합산 공공지원금 예산으로 검토','1년 투자로 검토','3년 투자로 검토'})
    from .traffic_intake import CONFIRM as TRAFFIC_CONFIRM
    choices.update({TRAFFIC_CONFIRM,'평일만 시행','매일 시행'})
    if route is None and old_route and (patch or simple or text in choices or re.search(r'같은\s*조건|다시\s*계산|조건.*바|기간.*바',text)):
        route=old_route
    # A terse parameter update continues the current model; topic switches don't.
    if old_route and re.fullmatch(r'(?:예산|운영비|초기비|절감액|기간|단가|전기요금|할인율).{0,45}',text):route=old_route
    if text=='지원되는 분석을 볼게요':route='help'
    if text=='전체 사업비 판단과 별도로 VOC 물질수지만 비교':route='voc';patch['voc_scope']='material_only'
    if text=='단기 실행으로 검토':route='comparison';patch.update(group='short')
    if text=='장기 투자로 검토':route='comparison';patch.update(group='long')
    if text in ('설명용 목표·비용 가정 사용','설명용 실내 조건 사용','보조 실내 조건을 가정해 계산'):
        patch['illustrative']=True
    if text=='자료 기준 기간으로 비교':patch['reference_period']=True
    if text=='보유 배출 기준연도로 검토':patch['base_year']=int(max(resources['capss'].year))
    if text=='연단위로 비교':patch['start']=(old_fields.get('start') or today)[:4]+'-01-01'
    if text=='합산 공공지원금 예산으로 검토':
        from .portfolio import COST_INPUTS
        for key in COST_INPUTS:
            if key!='unit_support_krw' or old_fields.get('quantity_mode')!='support_count_v1':old_fields.pop(key,None)
    from .capacity_intake import PUBLIC_EFFECT_COST
    if text==PUBLIC_EFFECT_COST:
        old_fields.pop('unit_support_krw',None);patch.update(quantity_mode='effects_requested',budget_scope='public_support_reserve')
        route='portfolio'
    if text=='연결된 차량 장치·LNG 보일러로 검토':
        old_fields.pop('execution_vehicle',None);old_fields.pop('execution_scope',None)
    if text=='효과만 먼저 보기':
        old_fields.pop('budget_million',None);patch['objective']='max_reduction'
        if old_route=='portfolio':patch['execution_mode']='fixed'
    if text in ('차량 후보 비용에 적용','사업장 후보 비용에 적용','두 후보에 같은 비용 적용'):
        patch.pop('policy',None)
        pending_cost=s.pop('pending_cost',{})
        if text!='사업장 후보 비용에 적용':patch.update(pending_cost)
        if text!='차량 후보 비용에 적용':patch.update({'industrial_'+k:v for k,v in pending_cost.items()})
    if re.search(r'가정.*(?:빼|지워|제외)',text):old_fields.pop('illustrative',None)
    report_plan = None
    if patch.get('quantity_mode')=='support_count_v1':
        from .report_attachment import annual_support_budget, selected_rows, support_plan_candidate, support_report_year, support_scope_issue

        if issue:=support_scope_issue(text):
            issues=[item for item in issues if not set(getattr(item,'input_keys',()))&set(issue.input_keys)]
            issues.insert(0,issue)
        elif selected_rows(text) and patch.get('execution_focus') == 'boiler':
            from .capacity_intake import extract as capacity_extract

            explicit = capacity_extract(text.partition('\n\n')[2], context=True)[0]
            if year := support_report_year(text):
                patch['year'] = year
            if (candidate := support_plan_candidate(text)) and 'boiler_quantity' not in explicit:
                patch['boiler_quantity'] = candidate['value']
                report_plan = candidate
            if (candidate := annual_support_budget(text)) and 'budget_million' not in explicit:
                patch['budget_million'] = candidate['value']
    s['extraction']['local_updates']=deepcopy(patch)
    note='보류 중이던 변경을 취소했습니다. ' if cancelled_checks else ''
    if preserved_rate:
        note+=comparison_checks.preservation_summary(directions,old_fields)+' '
    if preserved_costs:
        note+='유지하거나 제외하기로 한 비용에는 기존 값을 사용했습니다. '
    from .region_intake import is_region_reply

    region_reply=set(patch)=={'region'} and is_region_reply(text,patch['region'],resources['regions'])
    direct_reply=text in prior_choices or region_reply or joint_dust is not None or typed_target_reply or limit_source is not None or bool(goal_sources)
    if old_route in ('comparison','portfolio') and route==old_route:
        edit_end=r'(?:으로|로)\s*(?:바꿔|변경해|수정해|줄여|늘려)\s*(?:줘요?|주세요)?[.!]?$'
        if ('days' in patch or 'years' in patch) and set(patch)<={'days','years','group'}:
            direct_reply |= bool(re.fullmatch(r'(?:시행\s*|평가\s*)?기간만\s*(?:\d+\s*(?:일|주|년)|하루|이틀|사흘|나흘|닷새|일주일)\s*'+edit_end,text))
        if 'budget_million' in patch and set(patch)<={'budget_million','view_purpose'}:
            from .extraction_grounding import MONEY_NUM
            direct_reply |= bool(re.fullmatch(r'예산만\s*'+MONEY_NUM+r'\s*원\s*'+edit_end,text))
    if old_fields.get('capacity_mode')=='site' and {'bus_capacity','boiler_capacity'}&patch.keys() and set(patch)<={'bus_capacity','boiler_capacity','specialist_kind'}:direct_reply=True
    if simple and pending in NUMBERS and pending!='budget_million':direct_reply=True
    if pending=='unit_support_krw':
        from .capacity_intake import unit_reply
        if unit_reply(text) is not None:direct_reply=True
    if pending=='years' and set(patch)<={'years','group'} and patch.get('years') is not None and re.fullmatch(r'\d+\s*년(?:으로|동안|투자로)?',text):direct_reply=True
    if budget_slot_reply is not None and set(patch)=={'budget_million'} and patch['budget_million']==budget_slot_reply:
        direct_reply=True
    if pending in ('bus_quantity','boiler_quantity') and simple and set(patch)=={pending}:direct_reply=True
    source_checked = False
    if comparison_focus and use_llm and config is not None:
        from .conversation_state import retain_turn
        from .provider import ProviderError
        from .source_draft import with_evidence
        from .source_selection import select

        try:
            question=with_evidence(text,[comparison_focus['quote']],s['messages'])
            validated=select(question,[comparison_focus],
                             '앞서 말한 물질을 사용자가 새 비교 기준으로 선택했는지 확인하세요. '
                             '선택지 1번은 저장 결과 보기, 2번은 비교 기준으로 바꾸기입니다.',config)
        except (ProviderError,ValueError) as error:
            held=retain_turn(state,text,'새 비교 기준을 확인하지 못했어요. 같은 선택으로 다시 확인할 수 있어요.')
            held['interpreter']='llm_rejected'
            held['extraction'].update(interpreter='llm_rejected',failure_code=getattr(error,'code','source_mismatch'),
                                      retryable_source_selection=True)
            return held
        s['extraction'].update(ai_updates={'primary_pollutant':comparison_focus['value']},interpreter='compatible_llm',
                               proposals=[dict(row,status='accepted',reason='물질과 비교 기준 변경을 원문으로 확인')
                                          for row in validated])
        source_checked=True
    from .provider import Connection

    if limit_source and not any(row['key']==limit_source['key'] for row in goal_sources):
        goal_sources.append(limit_source)
    if goal_sources and use_llm and isinstance(config,Connection) and not issues:
        from .provider import ProviderError
        from .source_selection import select
        from .source_draft import with_evidence

        try:
            source_text=with_evidence(text,(row['quote'] for row in goal_sources),s['messages'],reply_label='확인 답변: ')
            select(source_text,goal_sources,
                   '원문의 적용 조건을 확인하세요. 누적 최소 목표는 톤, 연평균 최소 목표는 톤/년입니다. '
                   '선택 답변이 있으면 후보 순서나 기간 기준을 확인하세요. 연평균 목표에 기간을 곱하는 것은 계산 엔진의 역할입니다.',config)
        except (ProviderError,ValueError) as exc:
            error=exc if isinstance(exc,ProviderError) else ProviderError('source_mismatch')
            held=retain_turn(state,text,'AI가 이번 선택을 확인하지 못했어요. 기존 조건과 후보를 보관했습니다.\n\n'+prior_prompt)
            held['interpreter']='llm_rejected'
            held['extraction'].update(interpreter='llm_rejected',failure_code=error.code)
            return held
        s['extraction'].update(ai_updates={row['key']:row['value'] for row in goal_sources},interpreter='compatible_llm',
                               proposals=[{**row,'status':'accepted','reason':'원문과 기간 기준 또는 후보 순서 대조'}
                                          for row in goal_sources])
        source_checked=True

    if (use_llm and isinstance(config,Connection) and not source_checked and not issues
            and patch.get('quantity_mode',old_fields.get('quantity_mode'))=='support_count_v1'):
        from .capacity_intake import edit_amount_candidates
        from .report_attachment import selected_rows, support_amount_candidates

        report_sources=list(support_amount_candidates(text,patch))
        if not report_sources and selected_rows(text):
            for key in ('budget_million','unit_support_krw'):
                report_sources.extend(support_amount_candidates(text,patch,keys=(key,)))
        if report_plan:
            report_sources.append(report_plan)
        sources=report_sources
        if report_edit:
            sources=[dict(key='year',label='보고서 적용 기준 연도',value=report_edit.year,quote=report_edit.quote)]
        elif (not sources and not direct_reply
                and ((old or {}).get('kind')=='capacity' or 'boiler_quantity' in patch)):
            sources=edit_amount_candidates(text,patch,old_fields)
        if sources:
            from .provider import ProviderError
            from .source_selection import select

            source_checked=True
            instruction=('이번 요청에서 기존 사업보고서의 어느 연도를 적용해 달라고 했는지 확인하세요.' if report_edit else
                         '선택한 사업보고서의 행에서 사업 예산, 대당 지원금, 당초 계획 대수를 구분하세요. 쪽 번호나 연도를 대수로 쓰지 마세요.'
                         if report_sources else '사용자 문장에서 이번 차례에 명시한 총예산, 대당 지원금, 지원 계획 대수를 각각 확인하세요.')
            try:
                approved=select(text,sources,instruction,config)
            except ProviderError as error:
                s['extraction'].update(interpreter='local_fallback',failure_code=error.code)
            else:
                s['extraction'].update(interpreter='compatible_llm',ai_updates={row['key']:row['value'] for row in approved},
                    proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                                    reason='원문에서 적용 연도를 확인' if report_edit else '원문에서 사업 예산·단가·계획 물량의 역할을 확인') for row in approved])
    uptake_fields={'boiler_planned_quantity','boiler_applicants','boiler_quantity','boiler_execution_stage'}
    uptake_review=(route=='portfolio' and 'boiler_planned_quantity' in (old_fields.keys()|patch.keys())
                   and bool(uptake_fields&patch.keys()))
    only_cost_checks=pair_scope and all(any(issue is cost_issue for cost_issue in cost_issues) for issue in issues)
    if use_llm and isinstance(config,Connection) and not source_checked and (text not in choices or pair_calendar_sources) and (not issues or only_cost_checks) and (
            uptake_review or pair_scope and not paired.is_review(text)):
        from .provider import ProviderError
        from .source_selection import select
        from .source_draft import with_evidence
        from .conversation_parse import LABELS as FIELD_LABELS

        if uptake_review:
            grounded = (uptake_fields|{'region','years','start','budget_million'})&patch.keys()
            if patch.get('uptake_basis')=='needs_recheck':
                grounded.discard('boiler_quantity')
            instruction = '보일러 당초 계획 대수, 신청 가구 수와 확인한 실행 대수의 역할을 구분하세요. 신청 가구 수를 설치 대수로 쓰지 마세요.'
        else:
            grounded = ({'region','days','start','budget_million','primary_pollutant','joint_review_species','excluded_policies','included_policies'}|effect_inputs|set(owned))&patch.keys()
            grounded.difference_update(key for issue in cost_issues for key in getattr(issue,'input_keys',()))
            instruction = '차량 제한과 사업장 가동조정의 단기 비교입니다. 공통 예산 한도와 후보별 비용, 시행 일수와 감축 가정을 각각 확인하세요.'
            instruction += ' 정정한 비율은 최종값을, 후보가 여러 개면 사용자가 확인한 비율을 원문과 대조하세요.'
            if preserved_rate:
                instruction += ' 제외하거나 유지하라고 한 정책별 비율은 신규 변경으로 판단하지 마세요.'
            if comparison_turn:
                instruction+=' 결과 조회에만 적힌 정책·수치에는 시행 조건을 부여하지 마세요.'
                if ((comparison_turn.get('view') or {}).get('basis_clauses')):
                    instruction+=' 출처를 묻는 구절의 수치는 새 입력으로 선택하지 마세요.'
            if pair_calendar_sources:
                grounded-={'start','days'}
                instruction+=' 공통 평가 기간보다 후보의 개별 시행 기간과 요일이 좁을 수 있습니다. 각각 적힌 정책에만 적용하세요.'
        default_quote=text if text in user_text else user_text
        if comparison_turn and len(comparison_turn['commands'])>1:
            from .extraction_grounding import grounded_numeric

            for key in (grounded&NUMBERS)-pair_quotes.keys():
                if part:=next((part for part in comparison_turn['commands']
                              if grounded_numeric(key,patch[key],part,part)),None):
                    pair_quotes[key]=part
        sources = [dict(key=key,value=patch[key],quote=pair_quotes.get(key,default_quote),label=paired.COST_LABELS.get(key,FIELD_LABELS.get(key,key)))
                   for key in sorted(grounded) if patch[key] not in ('',None)]
        for row in sources:
            if context_quotes:=pair_context_quotes.get(row['key']):
                row['context_quotes']=context_quotes
        if not uptake_review:
            sources.extend(pair_calendar_sources)
        if sources:
            try:
                source_text=with_evidence(user_text,(quote for row in sources for quote in (row['quote'],*row.get('context_quotes',()))),
                                          s['messages'],pending_evidence)
                approved = select(source_text,sources,instruction,config)
            except (ProviderError,ValueError) as exc:
                from .conversation_state import result_revision

                error=exc if isinstance(exc,ProviderError) else ProviderError('source_mismatch')
                held = deepcopy(state or new_state())
                if held.get('result'):
                    held['result_revision'] = result_revision(held)
                subject = '보일러 계획·신청·실행 물량' if uptake_review else '기간·효과·비용'
                prompt = f'이번 변경에서 확인할 {subject}을 다시 알려주세요. 확인된 기존 조건을 유지했습니다.'
                held['revision'] += 1
                held.update(view_request='대화',clarification=dict(prompt=prompt,choices=[],reason='원문에 연결한 입력을 확인하지 못했습니다.'),
                            extraction=dict(message=user_text,interpreter='llm_rejected',failure_code=error.code,
                                            applied_fields={},**({'read_only':True} if uptake_review else {})))
                held['messages'].append(dict(role='user',content=user_text))
                return _say(held,prompt)
            verified = {row['key']:row['value'] for row in approved}
            s['extraction'].update(ai_updates=verified,interpreter='compatible_llm',
                                   proposals=[dict(key=row['key'],value=row['value'],quote=row['quote'],status='accepted',
                                                   reason='시행 조건과 범위를 사용자 원문에서 확인') for row in approved])
            source_checked = True
    if pair_calendar_prompt:
        source_checked=True
    if text and use_llm and config is not None and text not in choices and not direct_reply and not issues and not source_checked and not (pair_scope and paired.is_review(text)):
        audit=[]
        try:
            ai_route,ai=_extract_with_recheck(text,old_fields,resources['regions'],config,audit,
                                              voc_density_target=density_target,calendar_effect=calendar_effect)
            if presentation and presentation['species'] and not explicit_criterion:
                for key in {'primary_pollutant','joint_review_species'}&ai.keys():
                    ai.pop(key)
                    for proposal in audit:
                        if proposal['key']==key and proposal['status']=='accepted':
                            proposal.update(status='ignored',reason='결과 표시 물질만 요청하여 기존 계산 기준 유지')
            from .portfolio_parse import supports_suggested_route

            proposed_fields={**ai,**patch}
            if ai_route=='portfolio' and route!=ai_route and not supports_suggested_route(text,proposed_fields):
                audit.append(dict(key='route',value=ai_route,quote='',status='ignored',
                    reason='원문에서 자동 배분 모델을 적용할 실행 수단이나 최적화 목표가 확인되지 않음'))
                ai_route=None
                # An inferred screen type must not persist as a choice of model
                # on the next turn when the current policy is outside its scope.
                for proposal in audit:
                    key=proposal['key']
                    route_only = key in ('view_purpose','portfolio_goal') or key.endswith('minimum_tonnes')
                    if route_only and key in ai and key not in patch:
                        ai.pop(key)
                        proposal.update(status='ignored',reason='유지한 정책 경로의 계산 조건이 아님')
            has_comparison_subject=bool(proposed_fields.get('policy') or
                old_route=='comparison' and (old_fields.get('policy') or old_fields.get('traffic_scheme')))
            if (ai_route=='comparison' and route in (None,'specialist','help')
                    and (proposed_fields.get('execution_scope')=='outside_supported_menu' or not has_comparison_subject)):
                audit.append(dict(key='route',value=ai_route,quote='',status='ignored',
                    reason='이번 질문 또는 이어받은 조건에 이 계산의 대상 정책이 확인되지 않음'))
                ai_route=None
            s['extraction'].update(ai_updates=deepcopy(ai),proposals=deepcopy(audit),interpreter='compatible_llm')
            for key in patch.keys()&ai.keys():
                same=patch[key]==ai[key]
                if isinstance(patch[key],(int,float)) and isinstance(ai[key],(int,float)):
                    import math
                    same=math.isclose(patch[key],ai[key],rel_tol=1e-9,abs_tol=1e-9)
                if not same:s['extraction']['conflicts'].append(dict(field=key,local=patch[key],ai=ai[key],used='local'))
            patch={**ai,**patch}
            if route is None:route=ai_route
            elif route=='comparison' and ai_route=='portfolio':route=ai_route
        except (ValueError,OSError,TypeError,KeyError) as exc:
            from .provider import ProviderError
            from .voc_intake import GROUNDED_FIELDS as VOC_INPUTS
            if (route == 'voc' or route is None and old_route == 'voc') and VOC_INPUTS & patch.keys():
                failure = exc if isinstance(exc, ProviderError) else ProviderError('schema_mismatch')
                prompt = ('AI가 이번 VOC 입력을 모두 확인하지 못했습니다. 사용량·함유량·배출분율 중 '
                          '바꿀 항목을 다시 보내 주시면 함께 적용하겠습니다.')
                if failure.code != 'schema_mismatch':
                    prompt = str(failure)+' '+prompt
                s.update(fields=old_fields, route=old_route or 'voc', clarification=dict(
                    prompt=prompt, choices=[], reason='확인된 기존 값은 보존하고 이번 수정은 보류합니다.'))
                if previous_recheck:
                    s['pending_recheck'] = previous_recheck
                s['extraction'].update(interpreter='llm_rejected', failure_code=failure.code)
                return _say(s, prompt)
            s['extraction']['interpreter']='local_fallback'
            s['extraction']['proposals']=deepcopy(audit)
            safe_error=exc if isinstance(exc,ProviderError) else ProviderError('timeout') if isinstance(exc,TimeoutError) else ProviderError('connection') if isinstance(exc,OSError) else None
            s['extraction']['failure_code']=safe_error.code if safe_error else 'condition_grounding'
            rejected=[proposal for proposal in s['extraction']['proposals'] if proposal['status']=='rejected']
            if safe_error or not rejected or any(proposal['key'] not in patch for proposal in rejected):
                reason=str(safe_error) if safe_error else 'AI가 제안한 조건의 원문·숫자·단위 대응을 확인하지 못했습니다.'
                note=reason+' 로컬에서 확인한 문장 조건으로 이어서 검토합니다. '
            from .novice_language import InputIssue
            from .conversation_parse import LABELS
            for proposal in s['extraction']['proposals']:
                key=proposal.get('key')
                if (proposal.get('status')=='rejected' and key in ('start','objective','group','specialist_kind','voc_basis','voc_program')
                        and key not in patch):
                    prompt='사업을 시작할 연·월·일을 알려주세요. 말씀하신 다른 조건은 유지했습니다.' if key=='start' else LABELS.get(key,key)+'의 뜻을 원문과 대응하지 못했습니다. 사용할 조건을 직접 다시 알려주세요.'
                    issues.append(InputIssue(prompt,key))
    if priority_followup or effect_followup:route=old_route
    fresh=bool(re.search(r'새\s*질문|처음부터',text))
    from .funding_intake import NUMBERS as FUND_NUMBERS,TEXT as FUND_TEXT,adjust_context as fiscal_adjust
    financial_only=bool((FUND_NUMBERS|FUND_TEXT)&patch.keys()) and set(patch)<=(FUND_NUMBERS|FUND_TEXT|{'budget_million','calendar_mode'})
    if old_route and financial_only and not fresh:route=old_route
    constraint_only=bool({'unmodeled_conditions','released_conditions'}&patch.keys()) and set(patch)<={'policy','unmodeled_conditions','released_conditions'}
    if old_route and constraint_only and not fresh:
        route=old_route;patch.pop('policy',None)
    unparsed_followup=bool(old_route and route is None and not patch and not fresh and text not in choices)
    if unparsed_followup:route=old_route
    if previous_guidance and not fresh and old_route in ('help',None,'specialist') and route=='comparison' and not patch.get('policy'):
        if re.match(r'^\s*(?:그럼\s*|아니[요, ]*|이번엔\s*)?(?:\d+\s*년|내년|올해|기간|예산|비용|대상\s*지역)',text):
            route=old_route
    from .vehicle_policy_intake import explicit_selection
    resolving_vehicle_scope=('vehicle_scope' in old_fields.get('unmodeled_conditions','').split('|') and explicit_selection(text))
    changed=(old_route is not None and route!=old_route and not resolving_vehicle_scope) or bool(re.search(r'새\s*질문|처음부터|다른\s*정책',text))
    if old_route=='shore' and old_fields.get('shore_mode')!='published_record_v1' and patch.get('shore_mode')=='published_record_v1':
        changed=True;fresh=True;previous_recheck=None  # An explicit record selection supersedes the previous site request.
    region_edit=set(patch)=={'region'} and (region_reply or len(text)<=30) and old_route in ('comparison','portfolio')
    if patch.get('region') and old_fields.get('region') and patch['region']!=old_fields['region'] and not region_edit and not re.search(r'같은\s*조건|지역만|지역을.*바',text):changed=True
    if changed:
        from .active_reply import discard_questions

        discard_questions(s)
        pending_scope={k:old_fields[k] for k in {'unmodeled_conditions','waived_conditions','evidence_preference','decision_context','execution_vehicle','execution_scope',*FUND_NUMBERS,*FUND_TEXT} if k in old_fields} if not fresh else {}
        old_fields=pending_scope;s.pop('pending_cost',None);s.pop('pending_fixed_quantity',None)
        s['extraction_history']=[];s['extraction']['prior_steps']=[]
    if route=='voc':
        from .novice_language import InputIssue
        from .voc_intake import AIR_REFERENCE_FIELD, PAINT_REF_FIELDS, VOLUME_FIELD, VOLUME_LABELS, merge_content_bases

        if patch.get('evidence_preference')=='observed_only':
            old_fields.pop(AIR_REFERENCE_FIELD,None)
            patch.pop(AIR_REFERENCE_FIELD,None)
        if (patch.get(AIR_REFERENCE_FIELD)=='uncontrolled_coating' and previous_recheck
                and previous_recheck.get('origin')=='model_missing_input'
                and set(previous_recheck['keys']) <= {'base_airborne','policy_airborne'}):
            previous_recheck=None  # The model checks the selection's scope without storing a user fraction.

        for ref_key in PAINT_REF_FIELDS:
            content_key = ref_key.removesuffix('_ref')
            if content_key in patch:
                old_fields.pop(ref_key,None)
            elif ref_key in patch and patch[ref_key] != old_fields.get(ref_key):
                old_fields.pop(content_key,None)
                old_fields.pop(content_key+'_basis',None)
                old_fields.pop(content_key.replace('_content','_density'),None)
                if old_fields.get(VOLUME_FIELD)=='paint_test' and VOLUME_FIELD not in patch:
                    patch[VOLUME_FIELD] = 'unconfirmed'
                # A release fraction from the previous material is not transferable.
                old_fields.pop(content_key.replace('_content','_airborne'),None)

        if old_fields.get(VOLUME_FIELD)=='mismatch' and patch.get(VOLUME_FIELD) in VOLUME_LABELS:
            fresh_volume = 'quantity' in patch or {'base_quantity','policy_quantity'}<=patch.keys()
            fresh_content = all(key in patch or key+'_ref' in patch for key in ('base_content','policy_content'))
            if not (fresh_volume and fresh_content):
                patch[VOLUME_FIELD] = 'mismatch'
                issues.append(InputIssue('앞서 사용량과 함유량의 부피 기준이 달랐습니다. 같은 기준으로 맞춘 기준·대안 사용량과 함유량을 함께 알려주세요.',VOLUME_FIELD))
        if 'quantity' in patch and {'base_quantity','policy_quantity'}&old_fields.keys():
            if re.search(r'양쪽|둘\s*다|동일|같은\s*사용량|기준과\s*대안',text):
                for key in ('base_quantity','policy_quantity','base_quantity_unit','policy_quantity_unit'):old_fields.pop(key,None)
            else:issues.append(InputIssue('사용량을 기준·대안 중 어느 쪽에 적용할까요? 예: 대안 사용량1200L, 또는 양쪽 사용량1200L. 서로 다른 기존 사용량을 한 값으로 바꾸지 않습니다.','quantity','quantity_unit','base_quantity','policy_quantity'))
        merge_content_bases(old_fields,patch)
        if previous_recheck and previous_recheck['keys']==['voc_basis'] and {'base_content_basis','policy_content_basis'}<=patch.keys():
            previous_recheck=None
        if density_target and previous_recheck:
            side=density_target.split('_')[0]
            combined=old_fields|patch
            basis=combined.get(side+'_content_basis',combined.get('voc_basis'))
            supplied_unit=patch.get(side+'_quantity_unit',patch.get('quantity_unit'))
            if supplied_unit and supplied_unit==('kg' if basis=='mass' else 'L'):
                previous_recheck=None
        if patch.get('voc_basis') and old_fields.get('voc_basis') and patch['voc_basis']!=old_fields['voc_basis'] and not {'base_content','policy_content'}<=patch.keys():
            issues.append(InputIssue('함유량 단위체계를 변경하려면 기준·대안 함유량도 같은 단위로 다시 알려주세요. 이전 g/L와 질량% 수치를 자동 환산하지 않습니다.','voc_basis','base_content','policy_content'))
    from .calendar_intake import adjust_context
    old_fields,patch=adjust_context(old_fields,patch,text)
    old_fields,patch=fiscal_adjust(old_fields,patch,text)
    from .traffic_intake import adjust as traffic_adjust
    old_fields,patch=traffic_adjust(old_fields,patch)
    if old_fields.get('traffic_scheme') and patch.get('policy') not in (None,'vehicle_restriction'):
        from .traffic_intake import NUMBERS as TRAFFIC_NUMBERS,TEXT as TRAFFIC_TEXT
        for key in TRAFFIC_NUMBERS|TRAFFIC_TEXT:old_fields.pop(key,None)
    explicit_priority=bool(patch.get('portfolio_goal') and re.search(r'우선|최우선|최대화|가장\s*(?:많이|큰)',text))
    if old_fields.get('feasibility_mode')==INTENT and (patch.get('objective') or patch.get('execution_mode')=='fixed' or explicit_priority):
        for key in ('feasibility_mode','feasibility_evidence','feasibility_scope'):old_fields.pop(key,None)
        if old_fields.get('view_purpose')=='feasibility':old_fields.pop('view_purpose',None)
    if patch.get('feasibility_evidence')=='site_required':old_fields.pop('feasibility_scope',None)
    from .conversation_parse import SPECIES_KEYS
    removed=set(filter(None,old_fields.get('released_nonincrease','').split('|')))|set(filter(None,patch.get('released_nonincrease','').split('|')))
    explicit_positive,_,_=nonincrease(text)
    for species,key in SPECIES_KEYS.items():
        field=key+'_minimum_tonnes'
        if species in removed and species in patch.get('released_nonincrease','').split('|'):old_fields.pop(field,None)
        if field in explicit_positive:removed.discard(species)
    if removed:patch['released_nonincrease']='|'.join(sorted(removed))
    elif 'released_nonincrease' in old_fields:old_fields.pop('released_nonincrease',None);patch.pop('released_nonincrease',None)
    if patch.get('evidence_preference')=='observed_only':
        old_fields.pop('portfolio_basis',None);old_fields.pop('illustrative',None)
        old_fields.pop('shore_proxy_basis',None)
        old_fields.pop('inventory_proxy_basis',None);patch.pop('inventory_proxy_basis',None)
    if patch.get('evidence_preference')=='scenario_allowed':patch['portfolio_basis']='references_confirmed'
    excluded=unpack(old_fields.get('excluded_policies'))|unpack(patch.get('excluded_policies'))
    included=unpack(patch.pop('included_policies',None))
    excluded-=included
    if included:old_fields.pop('policy',None)
    if excluded or included or 'excluded_policies' in patch or 'excluded_policies' in old_fields:
        patch['excluded_policies']='|'.join(sorted(excluded))
        s['extraction']['local_updates'].pop('included_policies',None)
        s['extraction']['local_updates']['excluded_policies']=patch['excluded_policies']
    for values in (old_fields,patch):
        if values.get('policy') in excluded:values.pop('policy',None)
    if s['extraction']['ai_updates'].get('policy') in excluded:
        s['extraction']['ai_updates'].pop('policy',None)
        for proposal in s['extraction']['proposals']:
            if proposal.get('key')=='policy':proposal.update(status='ignored',reason='사용자가 명시적으로 제외한 정책')
    pending_conditions=unpack(old_fields.get('unmodeled_conditions'))|unpack(patch.get('unmodeled_conditions'))
    if explicit_selection(text):pending_conditions.discard('vehicle_scope')
    released=unpack(patch.pop('released_conditions',None));pending_conditions-=released
    waived=(unpack(old_fields.get('waived_conditions'))|released)-pending_conditions
    if waived or released or 'waived_conditions' in old_fields:
        patch['waived_conditions']='|'.join(sorted(waived));s['extraction']['local_updates']['waived_conditions']=patch['waived_conditions']
    if pending_conditions or released or 'unmodeled_conditions' in old_fields:
        patch['unmodeled_conditions']='|'.join(sorted(pending_conditions))
        s['extraction']['local_updates'].pop('released_conditions',None)
        s['extraction']['local_updates']['unmodeled_conditions']=patch['unmodeled_conditions']
    s.update(route=route,clarification=None,interpreter='local')
    day_scope = {**old_fields,**patch} if route=='comparison' else None
    if pair_scope:
        valid_edits=_valid_updates(patch,resources['regions'],day_scope=day_scope) if (resolved_rates or owned.keys()&queued_costs.keys()) else {}
        resolved_ids=cancelled_checks|covered_rate_checks
        resolved_ids.update(check_id for check_id,keys in resolved_rates.items() if all(key in valid_edits for key in keys))
        resolved_ids.update(check['id'] for key,check in queued_costs.items() if key in owned and key in valid_edits)
        typed_issues=[]
        for issue in cost_issues:
            keys=getattr(issue,'input_keys',())
            if len(keys)!=1 or keys[0] not in paired.COST_KEYS:
                continue
            key=keys[0]
            prior=queued_costs.get(key)
            quote=prior['quote'] if prior else user_text
            if comparison_turn and len(comparison_turn['commands'])>1 and key not in comparison_turn.get('cost_replies',{}):
                quote=next((part for part in comparison_turn['commands'] if any(
                    key in getattr(item,'input_keys',()) for item in paired.owned_costs(part)[1])),quote)
            new_comparison_checks.append(comparison_checks.cost_check(key,issue,quote))
            typed_issues.append(issue)
            patch.pop(key,None)
        issues=[issue for issue in issues if not any(issue is typed for typed in typed_issues)]
        comparison_queue=comparison_checks.merge_checks(
            [check for check in comparison_queue if check['id'] not in resolved_ids],new_comparison_checks)
    else:
        comparison_queue=[]
    new_conflicts = {issue.input_keys[0]:str(issue) for issue in issues if getattr(issue,'limit_conflict',False)}
    previous_conflicts = (previous_recheck or {}).get('limit_conflicts',{}) if not changed else {}
    resolved = _valid_updates(patch,resources['regions'],day_scope=day_scope) if previous_conflicts else {}
    resolved_keys=set(resolved)
    resolved_keys.update(other for key in resolved if (other:=legacy_goal_companion(key)))
    conflicts = {key:prompt for key,prompt in previous_conflicts.items() if key not in resolved_keys}
    conflicts.update(new_conflicts)
    if conflicts:
        if not issues:
            from .novice_language import InputIssue
            focus,prompt = next(iter(conflicts.items()))
            issue = InputIssue(prompt,focus)
            issue.limit_conflict = True
            issues.append(issue)
        for key in conflicts:
            patch.pop(key,None)
    if issues:
        unresolved_region=any('시군구' in issue or '대상 지역' in issue for issue in issues)
        unresolved_period=not getattr(issues[0],'limit_conflict',False) and bool(re.search(r'개월|분기|연수|기간',issues[0]))
        issue_keys=list(getattr(issues[0],'input_keys',()))
        if not issue_keys and not unresolved_region and not unresolved_period and re.search(r'우선.*물질|물질.*우선|절충안',issues[0]):issue_keys=['portfolio_goal','primary_pollutant']
        if unresolved_region:old_fields.pop('region',None)
        blocked=({'years','days','start','group'} if unresolved_period else set())|({'region'} if unresolved_region else set())|set(issue_keys)
        kept=_valid_updates(patch,resources['regions'],blocked,day_scope=day_scope)
        s['fields']=merge_legacy_goals(old_fields,kept)
        if 'region' in blocked and route in ('help',None,'specialist'):
            from .policy_navigation import guidance

            if scoped:=guidance(text,None if fresh else previous_guidance):
                s['scope_guidance']=scoped
        if report_question:=getattr(issues[0],'report_question',None):
            s['question']=report_question
        elif kept:s['question']=text if changed or not s.get('question') else (s['question']+'\n조건 재확인 입력: '+text)[-4000:]
        s['extraction']['local_updates']=deepcopy(kept);s['extraction']['applied_fields']=deepcopy(s['fields'])
        context=getattr(issues[0],'feasibility_context',None)
        choices = feasibility_choices(context) if context else []
        if len(issues)>1 and not context and not getattr(issues[0],'limit_conflict',False):
            choices = ['지원되는 분석을 볼게요']
        s['clarification']=dict(prompt=issues[0],choices=choices,reason='모호한 조건은 재확인하고, 유효한 다른 조건은 유지합니다.')
        keys=issue_keys or (['years'] if unresolved_period else ['region'] if unresolved_region else [])
        if report_question and 'budget_million' in keys:
            keys=[*keys,'boiler_fund_krw']
        if keys:
            s['pending_recheck']=dict(keys=keys,prompt=issues[0],**({'origin':'feasibility_recheck','context':context} if context else {'origin':'voc_recheck'} if getattr(issues[0],'voc_recheck',False) else {}))
            if getattr(issues[0], 'joint_species', None):
                s['pending_recheck']['joint_species'] = issues[0].joint_species
                s['pending_recheck']['keys'].append('joint_review_species')
        if conflicts:
            if not keys:
                focus = next(iter(conflicts))
                s['pending_recheck'] = dict(keys=[focus],prompt=conflicts[focus])
            s['pending_recheck']['limit_conflicts'] = conflicts
            offered = {key:value for key,value in (previous_recheck or {}).get('limit_options',{}).items()
                       if key in conflicts and key not in new_conflicts}
            offered.update((issue.input_keys[0],issue.limit_options) for issue in issues if getattr(issue,'limit_options',None))
            if offered:
                s['pending_recheck']['limit_options'] = offered
            basis = {key:value for key,value in saved_basis.items() if key in conflicts and key not in new_conflicts}
            basis.update((issue.input_keys[0],issue.goal_basis) for issue in issues if getattr(issue,'goal_basis',None))
            if basis:
                s['pending_recheck']['goal_basis'] = basis
            s['view_request'] = '대화'
            s['extraction']['applied_fields'] = {}
            if old and state and not changed:
                from .conversation_state import result_revision
                s['result'],s['result_revision'] = old,result_revision(state)
                s['history'] = deepcopy(state['history'])
        if comparison_queue:
            base=s.get('pending_recheck') or dict(keys=[],prompt=issues[0])
            s['pending_recheck']=comparison_checks.as_pending(comparison_queue,s['messages'],pending_evidence,base=base)
        return _say(s,issues[0])
    try:validate(patch,resources['regions'],day_scope=day_scope)
    except (ValueError,TypeError,OverflowError) as exc:
        invalid=[]
        for key,value in patch.items():
            try:validate({key:value},resources['regions'],day_scope=day_scope)
            except (ValueError,TypeError,OverflowError):invalid.append(key)
        blocked={'years','days','start','group'} if {'years','days','start'}&set(invalid) else set()
        kept=_valid_updates(patch,resources['regions'],blocked,day_scope=day_scope)
        s['fields']={**old_fields,**kept}
        if kept:s['question']=text if changed or not s.get('question') else (s['question']+'\n조건 재확인 입력: '+text)[-4000:]
        s['extraction']['local_updates']=deepcopy(kept);s['extraction']['applied_fields']=deepcopy(s['fields'])
        s['clarification']=dict(prompt=str(exc),choices=[],reason='범위를 벗어난 값은 재확인하고, 유효한 다른 조건은 유지합니다.')
        if invalid:s['pending_recheck']=dict(keys=invalid,prompt=str(exc))
        if comparison_queue:
            base=s.get('pending_recheck') or dict(keys=[],prompt=str(exc))
            s['pending_recheck']=comparison_checks.as_pending(comparison_queue,s['messages'],pending_evidence,base=base)
        return _say(s,str(exc))
    s['interpreter']='compatible_llm' if s['extraction']['interpreter']=='compatible_llm' else 'local'
    report_pending = report_edit.pending if report_edit else (
        (previous_recheck or {}).get('remaining',()) if (previous_recheck or {}).get('origin')=='report_year_recheck' and not changed else ())
    if remaining := [key for key in report_pending if key not in patch]:
        from .report_attachment import support_year_prompt

        s['fields'] = merge_legacy_goals(old_fields,patch)
        first = remaining[0]
        prompt = support_year_prompt(int(s['fields']['year']),first)
        s['pending_recheck'] = dict(keys=[first], remaining=remaining, prompt=prompt, origin='report_year_recheck')
        s['clarification'] = dict(prompt=prompt,choices=[],field=first,reason='해당 연도에서 확인해야 할 항목입니다.')
        s['extraction']['applied_fields'] = deepcopy(s['fields'])
        if not report_edit and patch:
            s['question'] += '\n추가 조건: '+user_text
        return _say(s,prompt)
    if previous_recheck and previous_recheck.get('origin')=='voc_recheck' and not changed:
        remaining=set(previous_recheck['keys'])-patch.keys()
        if remaining:
            s['pending_recheck']={**previous_recheck,'keys':sorted(remaining)};s['fields']={**old_fields,**patch}
            s['extraction']['applied_fields']=deepcopy(s['fields'])
            s['question']=(s.get('question','')+'\n추가 조건: '+text)[-4000:]
            s['clarification']=dict(prompt=previous_recheck['prompt'],choices=[],reason='허용 범위를 벗어난 모든 VOC 입력의 정정을 기다립니다.')
            return _say(s,previous_recheck['prompt'])
    if (previous_recheck and not changed and not set(previous_recheck['keys'])&(patch.keys()|resolved_keys)
            and not re.search(r'기존\s*(?:값|조건)(?:으로)?\s*(?:돌|복|계산|검토)|변경\s*취소',text)):
        s['pending_recheck']=previous_recheck
        if comparison_queue:
            s['pending_recheck']=comparison_checks.as_pending(comparison_queue,s['messages'],pending_evidence,base=previous_recheck)
        s['fields']=merge_legacy_goals(old_fields,patch)
        s['extraction']['applied_fields']=deepcopy(s['fields'])
        s['question']=(s.get('question','')+'\n추가 조건: '+text)[-4000:]
        prompt=previous_recheck['prompt']
        if {'start','calendar_end','period_months'}<=patch.keys():
            prompt=f"평가 기간은 {patch['start']}부터 {patch['calendar_end']}까지 {patch['period_months']:g}개월로 반영했습니다. {prompt}"
        remaining_choices=prior_choices if previous_recheck.get('origin')=='comparison_rate_owner' else []
        s['clarification']=dict(prompt=prompt,choices=remaining_choices,reason='먼저 확인한 조건을 저장하고 남은 조건을 확인합니다.')
        return _say(s,note+prompt)
    if comparison_queue:
        s['pending_recheck']=comparison_checks.as_pending(comparison_queue,s['messages'],pending_evidence)
        s['clarification']=comparison_checks.as_prompt(comparison_queue[0])
        s['fields']=merge_legacy_goals(old_fields,patch)
        s['extraction']['applied_fields']=deepcopy(s['fields'])
        s['question']=(s.get('question','')+'\n추가 조건: '+user_text)[-4000:]
        return _say(s,note+s['clarification']['prompt'])
    if (preserved_rate or preserved_costs) and state and not changed and all(old_fields.get(key)==value for key,value in patch.items()):
        from .conversation_state import retain_turn

        kept=deepcopy(state) if covered_rate_checks else state
        if covered_rate_checks:
            kept.pop('pending_recheck',None)
            kept['clarification']=None
            if not old:
                last=next((record for record in reversed(kept['history']) if result_view.supports(record['result'])
                           and old_fields==record['result']['adapter_request']['fields']),None)
                if last and result_view._is_sealed(last['result']):
                    kept.update(result=last['result'],result_revision=last['revision'],question=last['result']['adapter_request']['question'])
                    if source:=last.get('calculation_input'):
                        kept['calculation_input']=source
        saved=kept.get('result')
        if presentation and result_view._LOOKUP.search(user_text) and result_view.supports(saved):
            projection,missing=result_view._projection(saved,presentation['target'])
            if projection:
                answer=result_view._saved_lookup(kept,user_text,saved,resources['regions'],config if use_llm else None,
                                                 projection=projection,missing=missing)
                answer['messages'][-1]['content']=note+answer['messages'][-1]['content']
                return answer
        return retain_turn(kept,user_text,note.strip())
    f=merge_legacy_goals(old_fields,patch)
    if route=='portfolio':
        if ('boiler_applicants' in patch and 'boiler_planned_quantity' not in f and 'boiler_quantity' in old_fields
                and old_fields.get('uptake_basis')!='confirmed_execution'):
            f['boiler_planned_quantity']=old_fields['boiler_quantity']
        if f.get('uptake_basis')!='confirmed_execution':
            f.pop('boiler_execution_stage',None)
        if patch.get('boiler_capacity')==0 and (patch.get('boiler_quantity')==0 or patch.get('mix_mode')=='single'):
            for key in ('boiler_planned_quantity','boiler_applicants','boiler_execution_stage','uptake_basis'):
                f.pop(key,None)
    if route=='portfolio' and not f.get('view_purpose'):
        f['view_purpose']='target' if f.get('objective')=='min_cost' else 'effects' if f.get('execution_mode')=='fixed' else 'budget'
        s['extraction']['local_updates']['view_purpose']=f['view_purpose']
    action=f.pop('constraint_action',None)
    if action in ('include_bus','include_boiler'):
        key='bus' if action=='include_bus' else 'boiler'
        if f.get('execution_focus') in ('vehicle','boiler') and f['execution_focus']!=('vehicle' if key=='bus' else 'boiler'):
            f['execution_focus']='both';s['extraction']['local_updates']['execution_focus']='both'
        if key+'_capacity' not in patch:f.pop(key+'_capacity',None)
        if f.get('execution_mode')=='fixed' and key+'_quantity' not in patch:
            f.pop(key+'_quantity',None);s['pending_fixed_quantity']=key
        f.pop('portfolio_basis',None)
    elif action=='allow_mix':f['mix_mode']='allow'
    if patch.get('execution_mode')=='optimize':
        s.pop('pending_fixed_quantity',None)
        for key in ('bus_quantity','boiler_quantity'):
            if key != 'boiler_quantity' or f.get('quantity_mode') != 'support_count_v1':
                f.pop(key,None)
        if old_fields.get('execution_mode')=='fixed' and (f.get('bus_capacity') is None or f.get('boiler_capacity') is None):f.pop('portfolio_basis',None)
    if route=='portfolio' and 'days' in patch and 'years' not in patch:f.pop('years',None)
    if route=='portfolio':
        if f.get('execution_mode')=='fixed' or f.get('objective')!='min_cost':f.pop('support_mode',None)
        elif f.get('budget_million') is None:f['support_mode']='requirements_v1'
    # A new period type must never inherit a different mechanism.
    if patch.get('group') and old_fields.get('group')!=patch['group'] and not patch.get('policy'):
        from clicomap.planning.policy_demo import SERVICES
        if f.get('policy') and SERVICES[f['policy']]['group']!=patch['group']:f.pop('policy',None)
    s['fields']=f
    s['extraction']['applied_fields']=deepcopy(f)
    if pair_calendar_prompt:
        s['question']=text if changed or not s.get('question') else (s['question']+'\n조건 재확인 입력: '+text)[-4000:]
        s['clarification']=dict(prompt=pair_calendar_prompt,choices=[],reason='후보마다 시행일을 확정해야 비용과 감축량을 계산할 수 있습니다.')
        return _say(s,note+pair_calendar_prompt)
    if f.get('feasibility_recheck'):
        item=json.loads(f['feasibility_recheck'])[0];prompt=item['prompt']
        s['pending_recheck']=dict(keys=[item['field']],prompt=prompt,origin='feasibility_recheck',context=item)
        s['clarification']=dict(prompt=prompt,choices=feasibility_choices(item),reason='앞서 모호했던 물질 조건을 임의로 해석하지 않습니다.')
        return _say(s,prompt)
    missing_fixed=s.get('pending_fixed_quantity')
    if missing_fixed and f.get('execution_mode')=='fixed':
        if f.get(missing_fixed+'_quantity') is not None:s.pop('pending_fixed_quantity',None)
        else:
            label='버스' if missing_fixed=='bus' else '보일러'
            prompt='다시 포함할 '+label+'의 실제 계산 대수를 알려주세요. 이전 상한이나 제외 전 대수를 임의로 되살리지 않습니다.'
            s['clarification']=dict(prompt=prompt,choices=[],reason='포함 여부와 지정 물량을 구분합니다.');return _say(s,prompt)
    if not report_edit:
        s['question']=user_text if changed or not s.get('question') else (s['question']+'\n추가 조건: '+user_text)[-4000:]
    if joint_dust:
        display = ', '.join(joint_dust.split('|'))
        note += f'{display}를 함께 검토하는 조건으로 기록했습니다. '
        if not (f.get('days') or f.get('years')):
            prompt = '후보마다 실행할 조치와 평가 기간을 알려주세요.'
            s['clarification'] = dict(prompt=prompt, choices=[], reason='물질별 효과는 조치와 기간에 따라 달라집니다.')
            return _say(s, note+prompt)
    cost_keys={'investment','operating','savings'}
    if route=='comparison' and not f.get('policy') and (cost_keys&patch.keys())-owned.keys() and text not in choices:
        # Keep ambiguous amounts out of both candidates until the user identifies
        # the intended alternative. Never silently attach them to the first row.
        s['pending_cost']={k:patch[k] for k in cost_keys&patch.keys()}
        for k in cost_keys&patch.keys():
            if k in old_fields:f[k]=old_fields[k]
            else:f.pop(k,None)
        prompt='말씀하신 비용은 어느 후보에 적용할까요? 단기 반복액은 일당, 장기 반복액은 연간 금액으로 계산합니다.'
        s['clarification']=dict(prompt=prompt,choices=['차량 후보 비용에 적용','사업장 후보 비용에 적용','두 후보에 같은 비용 적용'],reason='비용을 다른 정책에 임의로 전용하지 않습니다.')
        return _say(s,prompt)
    if re.search(r'예산(?:을|은|는|이|금액|한도)?\s*(?:(?:조금|좀|더|절반으로|두\s*배로)\s*)?(?:바꾸|바꿔|줄여|줄이|늘려|늘리|낮춰|높여|감액|증액|변경)',text) and 'budget_million' not in patch:
        prompt='총지출 예산을 얼마로 바꿀까요? 예: 예산 3천만원.'
        s['clarification']=dict(prompt=prompt,choices=[],reason='기존 예산으로 다시 계산하기 전에 새 값을 확인합니다.')
        s['pending_recheck']=dict(keys=['budget_million'],prompt=prompt,origin='model_missing_input')
        return _say(s,prompt)
    period_wording=mask_goal_spans(text,goal_spans) if goal_spans else text
    if re.search(r'(?:평가)?기간.*바꾸|기간.*바꿔',period_wording) and not ({'days','years','period_months','calendar_end'}|({'shore_hours','hours'} if route=='shore' else set()))&patch.keys():
        prompt='평가할 연수를 알려주세요.' if f.get('group')=='long' else '시행 일수를 알려주세요.'
        s['clarification']=dict(prompt=prompt,choices=[],reason='새 기간을 입력하면 다른 조건을 유지해 다시 계산합니다.')
        return _say(s,prompt)
    from .constraint_intake import clarification as condition_clarification
    condition=condition_clarification(unpack(f.get('unmodeled_conditions')))
    pending_for_question=unpack(f.get('unmodeled_conditions'))
    if condition and 'vehicle_scope' in pending_for_question:
        prompt='차량을 어떤 방식으로 개선하려고 하나요? 차량 교체, 배출저감장치 설치, 운행제한 중 검토할 수단과 대상 차종을 알려주세요.'
        other_conditions=condition_clarification(pending_for_question-{'vehicle_scope'})
        if other_conditions:prompt+=' '+other_conditions['prompt']
        condition=dict(prompt=prompt,choices=[],reason='원문에 없는 차량 정책을 임의로 선택하지 않습니다.')
    if condition:
        s['clarification']=condition
        return _say(s,note+condition['prompt'])
    from .funding_intake import clarification as fiscal_clarification,policy_caps
    fiscal=fiscal_clarification(f)
    if fiscal:
        s['clarification']=fiscal
        return _say(s,note+fiscal['prompt'])
    if policy_caps(f) and route not in ('portfolio','help',None) and not (route=='specialist' and f.get('specialist_kind')=='history'):
        prompt='입력한 목적별 재원 조건은 유지했습니다. 현재 정책 경로는 이 재원별 실제 지출을 판정하지 못하므로 비용 분담표와 적용할 정책 범위를 먼저 확인해야 합니다.'
        s['clarification']=dict(prompt=prompt,choices=[],reason='재원 조건을 무시하거나 원래 정책을 다른 기술로 바꾸어 계산하지 않습니다.')
        return _say(s,note+prompt)
    from .evidence_intake import clarification as evidence_clarification
    evidence=evidence_clarification(f) if route!='shore' and not (route=='specialist' and f.get('specialist_kind')=='history') else None
    if evidence:
        s['clarification']=evidence
        return _say(s,note+evidence['prompt'])
    from .decision_context import clarification as decision_clarification
    decision=decision_clarification(f, question=text)
    quantity_only=f.get('quantity_mode')=='support_count_v1'
    if decision and not (quantity_only and f.get('quantity_scope')=='financial_only_confirmed'):
        if quantity_only:
            from .capacity_intake import FINANCIAL_ONLY
            decision=deepcopy(decision);decision['choices']=[FINANCIAL_ONLY]
            decision['prompt']+=' 원래 기준의 판정과 별도로 재정상 지원 물량만 검토할 수도 있습니다.'
        s['clarification']=decision
        return _say(s,note+decision['prompt'])
    if route in ('help', None, 'specialist'):
        from .policy_navigation import guidance

        previous_scope=None if fresh else previous_guidance
        if confirmed_mass:
            species,tonnes=confirmed_mass
            prompt='이 목표를 적용할 사업이나 배출원과 평가 기간을 알려주세요.'
            if previous_scope:s['scope_guidance']=previous_scope
            s['clarification']=dict(prompt=prompt,choices=[],reason='확인한 감축량을 해당 정책과 같은 기간에 적용합니다.')
            return _say(s,f'{species} {tonnes*1000:g}kg 감축 목표로 기록했습니다. '+prompt)
        scoped=guidance(text,previous_scope,region_known=bool(f.get('region')))
        if scoped:
            if 'budget_million' not in f and scoped['purpose']=='예산·실행 가능성':
                from .extraction_grounding import find_money, money_amounts

                if len(set(money_amounts(text)))==1 and (amount:=find_money(text,r'(?:대기질\s*)?사업비(?:가)?')) is not None and amount>=0:
                    f['budget_million']=amount
                    s['extraction']['local_updates']['budget_million']=amount
                    s['extraction']['applied_fields']['budget_million']=amount
            s['scope_guidance']=scoped
            s['clarification']=dict(prompt=scoped['prompt'],choices=[],reason='대상과 자료가 일치하는 범위에서 계산할 수 있습니다.')
            return _say(s,note+scoped['answer'])
    if unparsed_followup and not patch:
        prompt=prior_prompt or '현재 조건은 유지했습니다. 바꾸려는 조건이나 확인할 결과를 조금 더 구체적으로 알려주세요.'
        s['clarification']=dict(prompt=prompt,choices=prior_choices,reason='뜻이 분명하지 않은 후속 문장 때문에 이전 조건을 지우거나 같은 결과를 새로 계산하지 않습니다.')
        return _say(s,note+prompt)
    if pair_scope and paired.is_review(text):
        inspect = deepcopy(state or new_state())
        inspect.update(fields=f,route='comparison',question=s['question'])
        return paired.review_turn(inspect,text,changes=bool(paired.CHANGE_CHECK.search(text)))
    if route=='help' or route is None:
        if region_reply:
            name=next(r['name'] for r in resources['regions'] if r['code']==f['region'])
            prompt=f'{name}로 설정했습니다. 어떤 정책을 비교하거나 어떤 효과를 확인할까요?'
            s['clarification']=dict(prompt=prompt,choices=[],reason='확인한 지역을 다음 질문의 조건으로 유지합니다.')
            return _say(s,prompt)
        s['clarification']=dict(prompt='어떤 정책을 검토하고 계신가요? 지역·기간·알고 싶은 결과를 편하게 적어주세요.',
            choices=['예산에 맞는 정책 조합을 추천해줘','NOx 최소100kg을 가장 적은 공공지원금으로 달성해줘','차량 운행제한과 사업장 가동조정을 비교해줘','정책 효과의 근거와 과거 관측을 확인하고 싶어요'],reason='검토 목적에 맞춰 지역·기간·예산부터 확인합니다.')
        return _say(s,note+'예산 안에서 실행할 정책 조합을 찾거나, 감축 목표에 필요한 지원금과 단기 대응책을 비교할 수 있습니다. 공개자료·계산값·가정과 과거 관측을 구분해 보여드립니다. '+s['clarification']['prompt'])
    if route=='specialist':
        s['clarification']=dict(prompt='이 질문은 분야별 세부 모델의 조건으로 검토할 수 있습니다. 같은 질문으로 세부 모델을 열거나 필요한 조건을 이어서 설명해 주세요.',
            choices=[],reason='서로 다른 물리량을 NOx 후보 순위로 자동 치환하지 않습니다.')
        return _say(s,note+s['clarification']['prompt'])
    try:
        if not quantity_only and any(row.get('boiler_notice_only') and row['code'] == f.get('region')
                                     for row in resources['regions']):
            raise NeedInput('시 전체 보일러 지원 기준을 확인했습니다. 이어서 배출이나 정책 효과를 계산할 대상 시군구를 알려주세요.', field='region')
        validate(f,resources['regions'])
        result=MODELS[route](f,resources,s['question'],today)
        validate_result(result)
        s['result']=result
        s.pop('short_pair_calendar_draft',None)
        display=s.pop(result_view.DISPLAY,None)
        shown=None
        if display:
            from .conversation_state import result_revision

            revision,previous_result=(result_revision(state),old) if old else next(
                ((entry['revision'],entry['result']) for entry in reversed(s['history'])
                 if result_view.supports(entry['result'])),(None,None))
            shown=result_view.display_result(s,result,display,previous_result,previous_revision=revision)
        return _say(s,note+(shown or result['summary']))
    except NeedInput as need:
        s['clarification']=dict(prompt=need.prompt,choices=need.choices[:4],reason=need.reason)
        if need.field or need.input_context:
            keys=need.input_context['effect_keys'] if need.input_context else [need.field]
            s['pending_recheck']=dict(keys=keys,prompt=need.prompt,origin='model_missing_input')
            if need.input_context:
                s['pending_recheck']['context']=need.input_context
        return _say(s,note+need.prompt)
    except (ValueError,TypeError,KeyError,OverflowError) as exc:
        message='조건을 다시 확인해 주세요.'
        if isinstance(exc,ValueError):message=str(exc)
        else:message='계산에 필요한 자료 또는 입력 형식을 확인해 주세요.'
        # Show a bounded, non-provider diagnostic; no model/server configuration is stored here.
        s['clarification']=dict(prompt=message,choices=[],reason='계산이 성립하지 않아 이전 결과를 새 결과로 표시하지 않습니다.')
        return _say(s,note+message)


def _relative_domain_response(state,text,regions,*,config=None,today=None):
    from . import (cargo_equipment_question,excavator_upgrade_question,port_ice_load_question,pump_replacement_question,
                   quarry_transport_question,shipyard_dust_question,stockpile_control_question,wheelwash_question)

    handlers = {'port_ice_load':port_ice_load_question,'pump_replacement':pump_replacement_question,
                'shipyard_dust':shipyard_dust_question,'wheelwash':wheelwash_question,
                'cargo_equipment':cargo_equipment_question,'excavator_upgrade':excavator_upgrade_question,
                'quarry_transport':quarry_transport_question,'stockpile_control':stockpile_control_question}
    route = state['route']
    options = {'today':today or date.today().isoformat()} if route=='cargo_equipment' else {}
    return handlers[route].try_respond(state,text,regions,config=config,**options)

def _route_response(state,text,resources,*,use_llm=False,config=None,today=None,action_review_resolver=None):
    from .dialogue_updates import RELATIVE_REPLAY_ROUTES

    if (state or {}).get('route') in RELATIVE_REPLAY_ROUTES:
        if applied:=_relative_domain_response(state,text,resources['regions'],config=config if use_llm else None,today=today):
            return applied
    if state and state.get('route')=='carbon_replacement':
        from .carbon_replacement_question import try_respond

        if applied:=try_respond(state,text,resources['regions'],config=config if use_llm else None):
            return applied
    if state and state.get('route')=='printing_voc':
        from .printing_voc_question import try_respond

        if applied:=try_respond(state,text,resources['regions'],voc=resources.get('voc'),config=config if use_llm else None):
            return applied
    if state and state.get('route')=='school_exposure':
        from .school_exposure_question import try_respond

        if applied:=try_respond(state,text,resources['regions'],config=config if use_llm else None):
            return applied
    if state and state.get('route')=='community_air':
        from .community_air_question import try_respond

        if applied:=try_respond(state,text,resources['regions'],indoor=resources.get('indoor'),config=config if use_llm else None):
            return applied
    if state and state.get('route')=='seasonal_heating':
        from .seasonal_heating_question import try_respond

        if applied:=try_respond(state,text,resources['regions'],config=config if use_llm else None):
            return applied
    if state and state.get('route')=='building_hvac':
        from .building_hvac_question import try_respond

        if applied:=try_respond(state,text,resources['regions'],config=config if use_llm else None):
            return applied
    if state and state.get('route')=='classroom_ventilation':
        from .classroom_ventilation_question import try_respond

        if applied:=try_respond(state,text,resources['regions'],config=config if use_llm else None):
            return applied
    if state and state.get('route')=='gas_connection':
        from .gas_connection_question import try_respond

        applied = try_respond(state,text,resources['regions'],config=config if use_llm else None,
                              tariffs=resources.get('household_gas_tariffs'),today=today or date.today().isoformat())
        if applied:
            return applied
    if not isinstance(text,str) or not 1<=len(text.strip())<=4000:raise ValueError('질문을 1~4,000자로 입력하세요.')
    date.fromisoformat(today or date.today().isoformat())
    from .policy_effect_validation_question import try_respond as policy_effect_validation

    if validated := policy_effect_validation(state, text.strip()):
        return validated
    from . import analysis_history_question, short_comparison as paired
    from .boiler_rollout_question import try_respond as boiler_rollout
    from .city_boiler_question import try_respond as city_boiler

    if supported := boiler_rollout(state,text.strip(),resources['regions'],config=config if use_llm else None,resources=resources):
        return supported
    if fiscal := city_boiler(state,text.strip(),resources,today=today or date.today().isoformat(),config=config if use_llm else None):
        return fiscal
    if (state or {}).get('route') in ('city_boiler_capacity','boiler_rollout'):
        state = deepcopy(state)
        state.update(route=None,fields={},clarification=None)
        state.pop('pending_recheck',None)
    if (state or {}).get('route') in ('policy_evidence_scope','forecast_reply_audit','facility_evidence','policy_lineage','policy_scope_review'):
        state = deepcopy(state)
        state.update(route=None,fields={},clarification=None)

    current = (state or {}).get('fields',{})
    in_pair = (state or {}).get('route')=='comparison' and paired.active(current) and not paired.FRESH.search(text)
    if in_pair and paired.is_review(text) and not paired.opening(text):
        return paired.review_turn(state,text,changes=bool(paired.CHANGE_CHECK.search(text)))
    if (paired.opening(text) and (paired.candidate_edit(text) or paired.is_review(text))
            or in_pair and paired.candidate_edit(text)):
        return _respond(state,text,resources,use_llm=use_llm,config=config,today=today)

    from .incinerator_question import daily_history_request

    if analysis_history_question.requested(text,state) and not daily_history_request(state,text):
        return analysis_history_question.respond(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if state and ('view_request' in state or 'history_compare' in state):
        state={key:value for key,value in state.items() if key not in ('view_request','history_compare')}
    from .calendar_count_question import try_respond as count_calendar

    if calendar := count_calendar(state,text.strip(),regions=resources['regions'],config=config if use_llm else None):
        return calendar
    from .compost_control_question import try_respond as compost_control

    compost = compost_control(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if compost is not None:
        return compost
    from .manure_storage_question import try_respond as manure_storage

    storage = manure_storage(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if storage is not None:
        return storage
    from .alley_policy_question import try_respond as alley_policy

    alley = alley_policy(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if alley is not None:
        return alley
    from .cooking_ventilation_question import try_respond as cooking_ventilation

    ventilation = cooking_ventilation(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if ventilation is not None:
        return ventilation
    from .laundry_voc_question import try_respond as laundry_voc

    laundry = laundry_voc(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if laundry is not None:
        return laundry
    from .market_electrification_question import try_respond as market_electrification

    market = market_electrification(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if market is not None:
        return market
    from .emission_review_question import try_respond as review_emissions

    emissions = review_emissions(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if emissions is not None:return emissions
    from .industrial_city_question import try_respond as industrial_city

    city_review=industrial_city(state,text.strip(),resources,config=config if use_llm else None)
    if city_review is not None:return city_review
    from .capss_basis_question import try_respond as capss_basis

    reference=capss_basis(state,text.strip(),resources,config=config if use_llm else None)
    if reference is not None:return reference
    from .policy_assessment_handoff import should_handoff

    if should_handoff(state,text.strip()):
        from .regional_iam_conversation import try_respond as linked_assessment

        if assessed:=linked_assessment(state,text.strip(),resources,use_llm=use_llm,config=config,today=today):
            return assessed
    from .pathway_edits import try_saved_plan_followup

    saved_plan_edit=try_saved_plan_followup(state,text.strip(),use_llm=use_llm,config=config,today=today,regions=resources.get('regions',()))
    if saved_plan_edit is not None:return saved_plan_edit
    from .pathway_followup import try_followup as pathway_followup

    followup=pathway_followup(state,text.strip())
    if followup is not None:return followup
    from .annual_activity_question import try_respond as annual_activity

    throughput=annual_activity(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if throughput is not None:return throughput
    from .regional_traffic_question import try_respond as regional_traffic

    regional_restriction=regional_traffic(state,text.strip(),resources,config=config if use_llm else None)
    if regional_restriction is not None:return regional_restriction
    from .traffic_compliance_question import try_respond as traffic_compliance

    compliance=traffic_compliance(state,text.strip(),resources,config=config if use_llm else None)
    if compliance is not None:return compliance
    from .facility_ranking_question import try_respond as facility_ranking

    rankings=facility_ranking(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if rankings is not None:return rankings
    from .burner_priority_question import try_respond as burner_priority

    burner = burner_priority(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if burner is not None:return burner
    from .stack_coverage_question import try_respond as stack_coverage

    coverage=stack_coverage(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if coverage is not None:return coverage
    from .industrial_load_question import try_respond as industrial_load

    load=industrial_load(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if load is not None:return load
    from .industrial_provenance_question import try_respond as industrial_provenance

    provenance=industrial_provenance(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if provenance is not None:return provenance
    pending_mass=((state or {}).get('pending_recheck') or {}).get('context') or {}
    if (pending_mass.get('declared_target') and not re.search(r'새\s*질문|처음부터|다른\s*정책',text)
            and re.search(r'기준\s*배출량|시행\s*후\s*(?:예상\s*|가정\s*)?배출량|감축\s*목표로|배출량\s*상한으로',text)):
        return _respond(state,text,resources,use_llm=use_llm,config=config,today=today)
    from .integrated_policy_tradeoff_question import try_respond as compare_tradeoff
    tradeoff=compare_tradeoff(state,text.strip(),resources)
    if tradeoff is not None:return tradeoff
    from .cross_endpoint_question import try_respond as compare_endpoints

    endpoint=compare_endpoints(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if endpoint is not None:return endpoint
    from .rice_ammonia_question import try_respond as rice_ammonia

    rice = rice_ammonia(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if rice is not None:return rice
    from .coal_emissions_question import try_respond as coal_emissions

    coal=coal_emissions(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if coal is not None:return coal
    from .shared_stack_question import try_respond as shared_stack

    shared=shared_stack(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if shared is not None:return shared
    from .shared_power_question import try_respond as shared_power

    power=shared_power(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if power is not None:return power
    from .decision_context import wants_metric
    from .regional_iam_conversation import RESIDENT_CONCENTRATION, try_respond as resident_iam

    if wants_metric(text, RESIDENT_CONCENTRATION):
        return resident_iam(state,text.strip(),resources,use_llm=use_llm,config=config,today=today)
    from .shore_seasonal_question import try_respond as shore_seasonal

    seasonal=shore_seasonal(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if seasonal is not None:return seasonal
    from .shore_berth_question import try_respond as shore_berth

    berth=shore_berth(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if berth is not None:return berth
    from .shore_utilization_question import try_respond as shore_utilization

    utilization=shore_utilization(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if utilization is not None:return utilization
    from .shore_cost_boundary_question import try_respond as shore_cost_boundary

    tariff=shore_cost_boundary(state,text.strip(),config=config if use_llm else None,today=today)
    if tariff is not None:return tariff
    from .shore_load_question import try_respond as shore_load

    load=shore_load(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if load is not None:return load
    from .participation_question import try_respond as participation
    from .transit_demand_question import try_respond as transit_demand

    for specialist in (participation,transit_demand):
        reviewed=specialist(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
        if reviewed is not None:return reviewed
    from .firm_allocation_question import try_respond as firm_allocation

    firm_plan=firm_allocation(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if firm_plan is not None:return firm_plan
    from .annual_budget_question import try_respond as annual_budget

    annual_plan=annual_budget(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if annual_plan is not None:return annual_plan
    from .neighbor_pm_question import try_respond as neighbor_pm

    neighbors=neighbor_pm(state,text.strip(),config=config if use_llm else None)
    if neighbors is not None:return neighbors
    from .flood_cleanup_question import try_respond as flood_cleanup

    flood=flood_cleanup(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if flood is not None:return flood
    from .corridor_restriction_question import try_respond as corridor_restriction

    corridor=corridor_restriction(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if corridor is not None:return corridor
    from .carfree_question import try_respond as carfree

    carfree_answer=carfree(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if carfree_answer is not None:return carfree_answer
    from .school_idling_question import try_respond as school_idling

    school_answer=school_idling(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if school_answer is not None:return school_answer
    from .emergency_response_question import try_respond as emergency_response

    emergency=emergency_response(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if emergency is not None:return emergency
    from .lez_window_question import try_respond as lez_window

    lez=lez_window(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if lez is not None:return lez
    from .freight_electrification_question import try_respond as freight_electrification

    freight=freight_electrification(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if freight is not None:return freight
    from .vehicle_funding_question import try_respond as vehicle_funding

    vehicle_cost=vehicle_funding(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if vehicle_cost is not None:return vehicle_cost
    from .school_bus_transition_question import try_respond as school_bus_transition

    school_bus=school_bus_transition(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if school_bus is not None:return school_bus
    from .bus_lifecycle_question import try_respond as bus_lifecycle

    bus=bus_lifecycle(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if bus is not None:return bus
    from .delivery_moto_question import try_respond as delivery_moto

    motorcycle=delivery_moto(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if motorcycle is not None:return motorcycle
    from .sweeper_transition_question import try_respond as sweeper_transition

    replacement=sweeper_transition(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if replacement is not None:return replacement
    from .road_link_review_question import try_respond as road_link_review

    road_links=road_link_review(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if road_links is not None:return road_links
    from .sweeping_trial_question import try_respond as sweeping_trial

    trial=sweeping_trial(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if trial is not None:return trial
    from .sweeping_service_question import try_respond as sweeping_service

    sweeping=sweeping_service(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if sweeping is not None:return sweeping
    from .road_distance_range_question import try_respond as road_distance_range

    distance=road_distance_range(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if distance is not None:return distance
    from .voc_sensitivity_question import try_respond as voc_sensitivity

    sensitivity=voc_sensitivity(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if sensitivity is not None:return sensitivity
    from .shared_asset_question import try_respond as shared_asset

    public_asset=shared_asset(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if public_asset is not None:return public_asset
    from .boundary_traffic_question import try_respond as boundary_traffic

    corridor=boundary_traffic(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if corridor is not None:return corridor
    from .joint_targets_question import try_respond as joint_targets

    targets=joint_targets(state,text.strip(),resources.get('regions',()),config=config if use_llm else None)
    if targets is not None:return targets
    from .sector_portfolio_question import try_respond as sector_portfolio

    sector_plan=sector_portfolio(state,text.strip(),resources)
    if sector_plan is not None:return sector_plan
    from .joint_day_budget import try_respond as joint_day_budget

    joint_days=joint_day_budget(state,text.strip(),config=config if use_llm else None)
    if joint_days is not None:return joint_days
    from .maintenance_support_question import try_respond as maintenance_support

    maintenance = maintenance_support(state, text.strip(), resources.get('regions', ()))
    if maintenance is not None:return maintenance
    from .transport_cost_question import try_respond as transport_cost

    transport = transport_cost(state, text.strip(), resources.get('regions', ()))
    if transport is not None:return transport
    from .road_hourly_question import try_respond as road_hourly

    regions = resources.get('regions', ())
    from .sasang_road_question import try_respond as sasang_road

    local_road = sasang_road(state, text.strip(), regions, config=config if use_llm else None)
    if local_road is not None:return local_road
    from .jeju_dust_question import try_respond as jeju_dust

    dust_review = jeju_dust(state, text.strip(), regions, config=config if use_llm else None)
    if dust_review is not None:return dust_review
    from .gangneung_fire_question import try_respond as gangneung_fire

    fire_review = gangneung_fire(state, text.strip(), regions, config=config if use_llm else None)
    if fire_review is not None:return fire_review
    hourly = road_hourly(state, text.strip(), regions)
    if hourly is not None:return hourly
    from .road_cleaning_study_question import try_respond as road_cleaning_study

    field_study = road_cleaning_study(state, text.strip(), regions)
    if field_study is not None:return field_study
    from .road_observation_question import try_respond as road_observation

    observation = road_observation(state, text.strip(), regions)
    if observation is not None:return observation
    from .asset_lifecycle_question import try_respond as asset_lifecycle

    lifecycle = asset_lifecycle(state, text.strip(), regions, config=config if use_llm else None)
    if lifecycle is not None:return lifecycle
    from .cooking_program_question import try_respond as cooking_program

    restaurant = cooking_program(state, text.strip(), regions, config=config if use_llm else None,
                                 today=today or date.today().isoformat())
    if restaurant is not None:return restaurant
    from .solvent_balance_question import try_respond as solvent_balance

    solvent = solvent_balance(state, text.strip(), regions, config=config if use_llm else None)
    if solvent is not None:return solvent
    from .coating_oxidizer_question import try_respond as coating_oxidizer

    coating = coating_oxidizer(state, text.strip(), regions, config=config if use_llm else None)
    if coating is not None:return coating
    from .assessment_evidence import chemistry_review

    if chemistry_review(text):
        from .regional_iam_conversation import try_respond as chemistry_assessment

        chemistry=chemistry_assessment(state,text.strip(),resources,use_llm=use_llm,config=config,today=today)
        if chemistry is not None:return chemistry

    from .forecast_availability_question import try_respond as forecast_availability

    availability=forecast_availability(state,text.strip(),regions,config=config if use_llm else None)
    if availability is not None:return availability
    from .policy_explanations import classify,mixed,render,explain_only,VERSION,EARLY_SCOPE_CARDS

    prior_card=(state or {}).get('explanation',{}).get('card')
    card=classify(text.strip(),prior_card)
    if card in EARLY_SCOPE_CARDS:
        return explain_only(state,text.strip(),card,regions)
    from .forecast_conversation import try_respond as forecast_respond,restore_policy
    forecast=forecast_respond(state,text.strip(),resources,today=today or date.today().isoformat(),
        action_review_resolver=action_review_resolver,config=config if use_llm else None)
    if forecast is not None:return forecast
    if (state or {}).get('route')=='forecast':
        from .forecast_policy_replay import independent_policy_request

        topic = (state.get('forecast_context') or {}).get('topic')
        independent = topic in ('policy_replay','conditional') and independent_policy_request(text)
        state = restore_policy(state,reuse_inputs=not independent)
    from .road_treatment_question import try_respond as road_treatment

    treatment = road_treatment(state,text.strip(),regions,config=config if use_llm else None)
    if treatment is not None:return treatment
    from .incinerator_question import try_respond as incinerator_reference
    from .waste_scope_question import try_respond as clarify_waste_scope

    waste = clarify_waste_scope(state, text.strip(), resources)
    if waste is not None:return waste
    incinerator = incinerator_reference(state, text.strip(), today or date.today().isoformat(), config=config if use_llm else None)
    if incinerator is not None:
        return incinerator
    from .industrial_reference_question import try_respond as industry_reference
    industrial=industry_reference(state,text.strip(),config=config if use_llm else None)
    if industrial is not None:return industrial
    from .exhaust_balance_question import try_respond as exhaust_balance
    exhaust=exhaust_balance(state,text.strip(),regions,config=config if use_llm else None)
    if exhaust is not None:return exhaust
    from .stack_mass_question import try_respond as stack_mass
    stack=stack_mass(state,text.strip(),config=config if use_llm else None)
    if stack is not None:return stack
    if (state or {}).get('route') in ('industry_reference', 'industry_provenance', 'incinerator_reference', 'stack_mass', 'road_treatment', 'road_observation', 'road_cleaning_study', 'road_hourly_case', 'sasang_road_review', 'jeju_dust_review', 'gangneung_fire_review', 'exhaust_balance', 'joint_day_budget', 'maintenance_support', 'transport_cost', 'coating_oxidizer', 'solvent_balance', 'cooking_program', 'market_electrification', 'laundry_voc', 'cooking_ventilation', 'alley_policy', 'manure_storage', 'compost_control', 'asset_lifecycle', 'cross_endpoint', 'joint_targets', 'shared_stack', 'shared_power', 'firm_allocation', 'annual_budget', 'boundary_traffic', 'shared_asset', 'neighbor_pm', 'forecast_availability', 'local_observations'):
        from .active_reply import discard_questions

        state=deepcopy(state)
        state.update(route=None,fields={},clarification=None)
        discard_questions(state)
    data_needed = card in ('manure_chain_support', 'engine_replacement_priority', 'woody_residue_transport') and not re.search(
        r'\d[\d,.]*\s*(?:%|kg|톤|백만원|만원|억원|원|kW|시간|회)', text, re.I)
    if card and (data_needed or not mixed(text)) and (state or {}).get('route')!='regional_iam' and not re.search(r'공개.{0,15}사례',text):
        return explain_only(state,text.strip(),card,regions)
    from .regional_iam_conversation import HEALTH_OUTCOME, requests_assessment, try_respond as iam_respond
    active_iam=(state or {}).get('route')=='regional_iam'
    financial_only=False
    if active_iam and not requests_assessment(text.strip()) and not re.search(r'새\s*질문|처음부터',text):
        from .capacity_intake import extract as capacity_intake
        financial_only=capacity_intake(text.strip())[1]['count_purpose']
    if not financial_only:
        iam=iam_respond(state,text.strip(),resources,use_llm=use_llm,config=config,today=today)
        if iam is not None:return iam
    if active_iam:
        from .decision_context import wants_metric
        state=deepcopy(state)
        previous=state.get('fields',{}).get('iam_request',{}).get('previous_policy_conditions',{})
        health=previous.get('decision_context')=='health' or wants_metric(state.get('question',''),HEALTH_OUTCOME)
        # A support-count subquestion leaves the chemistry adapter but keeps the decision criterion.
        fields={'decision_context':'health'} if financial_only and health else {}
        if financial_only and re.match(r'\s*(?:그럼\s*)?(?:같은\s*(?:지역|시군구)|그\s*지역)(?:에서|에)\s',text):
            from .region_intake import resolve
            chosen=(state.get('fields',{}).get('iam_request',{}).get('handoff_target') or {}).get('region')
            region,issue=(chosen,None) if chosen else resolve(state.get('question',''),resources['regions'])
            if region and not issue:fields['region']=region
        state.update(fields=fields,route=None,clarification=None)
        for key in ('pending_recheck','pending_cost','pending_fixed_quantity'):state.pop(key,None)
    from .pathway_conversation import try_respond
    from .voc_intake import is_unit_question

    fixed_winter=False
    if '보일러' in text and re.search(r'겨울|동절기',text) and not re.search(r'연차별|연도별|차년도|첫해|둘째\s*해|단계별|이월|전용\s*재원',text):
        from .calendar_intake import extract as calendar_fields
        from .portfolio_parse import extract as portfolio_fields

        fixed_winter=bool(calendar_fields(text)[0].get('calendar_comparison') and portfolio_fields(text)[1].get('boiler_quantity'))
    pathway = None if is_unit_question(text) or fixed_winter else try_respond(
        state,text.strip(),resources,today=today or date.today().isoformat(),use_llm=use_llm,config=config)
    if pathway is not None:return pathway
    text=text.strip();card=classify(text,prior_card)
    if card and not mixed(text):return explain_only(state,text,card)
    s=_respond(state,text,resources,use_llm=use_llm,config=config,today=today)
    if card:
        s['messages'][-1]['content']=render(card)+'\n\n이어지는 계산·확인: '+s['messages'][-1]['content']
        s['explanation']=dict(version=VERSION,card=card,numeric_request_preserved=True)
    else:s.pop('explanation',None)
    return s


def _acknowledge_updated_conditions(previous, current):
    previous = previous or {}
    prompt = (current.get('clarification') or {}).get('prompt')
    if (not prompt or prompt != (previous.get('clarification') or {}).get('prompt')
            or current.get('route') != previous.get('route') or current.get('result')):
        return
    before, after = previous.get('fields', {}), current.get('fields', {})
    question = current['messages'][-2]['content']
    period_label = '예산 기간' if '예산' in question and '평가' not in question else '평가 기간'
    days_label = '시행 기간'
    if 'days' in after and before.get('days')!=after['days']:
        from .structured_retry import _profile

        days_label = next((field.label.split('(')[0].strip() for field in _profile(current['route'],after)
                           if field.key=='days'), days_label)
    fields = (
        ('days', days_label, '일'), ('years', period_label, '년'), ('period_months', period_label, '개월'),
        ('before_hours', '교체 전 가동시간', '시간'), ('after_hours', '교체 후 가동시간', '시간'),
    )
    if current.get('route') == 'voc':
        fields += (
            ('base_quantity', '기준 사용량', after.get('base_quantity_unit')),
            ('policy_quantity', '대안 사용량', after.get('policy_quantity_unit')),
        )
    changes = [f'{label} {after[key]:,.12g}{unit}' for key, label, unit in fields
               if unit and key in after and isinstance(after[key], (int, float)) and before.get(key) != after[key]]
    if changes:
        message = current['messages'][-1]
        message['content'] = '반영한 조건은 '+' · '.join(changes)+'입니다.\n\n'+message['content']


def _contextual_edit(state, plan, wording, resources, *, config, today, action_review_resolver):
    from dataclasses import asdict, replace

    from .conversation_state import REPORT_KINDS, result_revision, retain_turn
    from .dialogue_updates import (KEEP_OTHER_INPUTS, RELATIVE_REPLAY_ROUTES, EditQuestion, Operation, _LITERAL_LINK, _unit, current_values, describe,
                                   recorded_cost_period, recorded_input, recover_field, remember, scope_choices)
    from .provider import ProviderError
    from .source_draft import SourceDraft, evidenced_quotes, keep_edit_sources
    from .source_selection import select
    from .stack_mass_question import BASIS_CONFIRMATION
    from .structured_retry import checklist, to_question

    regions = resources['regions']
    relative_replay = state['route'] in RELATIVE_REPLAY_ROUTES
    source_draft = SourceDraft(state,state['route'],relative_replay)
    operations = plan.operations
    pending_input = state.get('input_disambiguation') or {}
    carried_quotes = (*source_draft.evidence,*pending_input.get('source_quotes',()))

    def hold(prompt, choices=(), *, index=None, fields=(), refinement='field', draft=None):
        draft = operations if draft is None else draft
        reply = deepcopy(state)
        if reply.get('result'):
            reply['result_revision'] = result_revision(reply)
        reply.update(revision=reply['revision']+1,view_request='대화',
                     clarification=dict(prompt=prompt,choices=list(choices),reason='바꿀 입력을 확인하는 동안 이전 값은 보존합니다.'))
        reply.pop('input_disambiguation',None)
        if index is not None:
            reply['input_disambiguation'] = dict(operations=[{**asdict(item),'fields':list(item.fields)} for item in draft],
                                                 index=index,fields=list(fields),refinement=refinement,
                                                 keep_other_inputs=plan.keep_other_inputs,route=state['route'])
            if plan.composed_reply:
                reply['input_disambiguation']['composed_reply'] = True
            if plan.relative_bases:
                reply['input_disambiguation']['relative_bases'] = plan.relative_bases
            if plan.edit_questions:
                reply['input_disambiguation']['edit_questions'] = [asdict(item) for item in plan.edit_questions]
            if plan.field_queue:
                reply['input_disambiguation']['field_queue'] = list(plan.field_queue)
            if plan.field_answers:
                reply['input_disambiguation']['field_answers'] = plan.field_answers
            if plan.protected_fields:
                reply['input_disambiguation']['protected_fields'] = list(plan.protected_fields)
            protect_revision = refinement in ('suggested_field','cost_months') or refinement=='compound' and (
                source_draft.saved or any(item.action=='scale' and item.operand is None for item in draft)) or refinement=='field' and any(
                item.unit=='원/월' for item in draft)
            if protect_revision and (result:=state.get('result')):
                reply['input_disambiguation']['result_seal'] = result['seal']
        reply['messages'].append(dict(role='user',content=wording))
        if pending_edit := reply.get('input_disambiguation'):
            keep_edit_sources(pending_edit,reply['messages'],carried_quotes)
        return _say(reply,prompt)

    def defer_scope(reply):
        prompt,choices = scope_choices(plan.scope_checks)
        if plan.scope_notice:
            prompt = plan.scope_notice+' '+prompt
        reply['input_disambiguation'] = dict(operations=[asdict(item) for item in plan.scope_checks],index=0,
                                             fields=[item.fields[0] for item in plan.scope_checks],refinement='scope')
        keep_edit_sources(reply['input_disambiguation'],reply['messages'],carried_quotes)
        reply.update(view_request='대화',clarification=dict(prompt=prompt,choices=choices,
                     reason='배출계수의 적용 기준을 확인합니다.'))
        return prompt

    if config is not None and plan.unbound_clauses:
        try:
            plan = recover_field(state,plan,wording,regions,config)
        except ProviderError as error:
            reply = hold(str(error))
            reply.update(interpreter='llm_rejected',
                         extraction=dict(message=wording,interpreter='llm_rejected',
                                         failure_code=error.code,read_only=True,applied_fields={}))
            return reply
        operations = plan.operations
    if plan.field_confirmation is not None:
        index = plan.field_confirmation
        edit = operations[index]
        options = describe(state,regions,edit.fields)
        choices = [field.label for field,_ in options]
        prompt = (f'“{edit.quote}”에서 바꾸려는 항목이 {choices[0]}인가요?' if choices else
                  f'“{edit.quote}”에서 바꾸려던 입력 항목의 이름만 알려주세요.')
        if options:
            spec, old = options[0]
            spec = spec.with_unit(edit.unit)
            if edit.action=='scale' and edit.operand is None:
                prompt += ' 변경 후 값이 기존의 몇 배인지 함께 알려주셔도 됩니다.'
            elif edit.needs_cost_months(spec):
                prompt += ' 한 해에 이 월 비용을 몇 개월분 적용할지도 함께 알려주셔도 됩니다.'
            else:
                try:
                    value = edit.value(spec,old)
                except (ValueError,TypeError,OverflowError):
                    pass
                else:
                    prior = '미입력' if old is None else f'{old:,.12g}'
                    prompt += f' {prior} → {value:,.12g} {_unit(spec)}'.rstrip()
        return hold(prompt,choices,index=index,fields=edit.fields,refinement='suggested_field',draft=operations)
    if plan.scope_checks and not operations:
        reply=hold('')
        reply['messages'][-1]['content'] = defer_scope(reply)
        return reply
    if not plan.unresolved:
        new_questions = tuple(EditQuestion(item.quote,rate_index=index) for index,item in enumerate(operations)
                              if item.action=='scale' and item.operand is None and len(item.fields)==1
                              and not any(issue.rate_index==index for issue in plan.edit_questions))
        if new_questions:
            plan = replace(plan,edit_questions=(*new_questions,*plan.edit_questions),
                           edit_focus=new_questions[0].rate_index,composed_reply=True)
    if plan.edit_questions:
        issue = plan.edit_questions[0]
        if issue.rate_index is not None:
            item = operations[issue.rate_index]
            field, _ = describe(state,regions,item.fields)[0]
            if item.action=='scale' and item.operand is None:
                prompt = f'“{issue.quote[:100]}”에서 {field.label}의 변경 후 값이 기존의 몇 배인지 알려주세요. 예를 들어 ‘기존의 2배’처럼 답할 수 있어요.'
            else:
                prompt = f'“{issue.quote[:100]}”에서 {field.label}에 적용할 증감 비율을 확인해 주세요.'
        elif issue.value_index is not None:
            field, _ = describe(state,regions,operations[issue.value_index].fields)[0]
            prompt = f'{field.label}에 적용할 값과 단위를 확인해 주세요.'
        else:
            prompt = f'“{issue.quote[:100]}”에 해당하는 입력과 단위를 알려주세요. 빼고 계산하려면 ‘이 항목은 빼고 계산해줘’라고 적어 주세요.'
        return hold(prompt,index=plan.edit_focus,fields=operations[plan.edit_focus].fields,refinement='compound')
    if plan.unresolved:
        return hold(f'“{plan.unresolved[:100]}”에서 바꿀 항목과 단위를 확인해 주세요. 함께 적용할 조건을 다시 적어 주시면 한 번에 계산합니다.')

    conflicts = set(plan.protected_fields).intersection(key for item in operations if item.action!='retain' for key in item.fields)
    if conflicts:
        indices = [index for index,item in enumerate(operations) if item.action!='retain' and conflicts.intersection(item.fields)]
        if len(indices)==len(conflicts) and all(len(operations[index].fields)==1 for index in indices):
            focus = indices[0]
            field,_ = describe(state,regions,operations[focus].fields)[0]
            questions = tuple(EditQuestion(operations[index].quote,value_index=index) for index in indices)
            plan = replace(plan,edit_questions=questions,edit_focus=focus,composed_reply=True,
                           protected_fields=tuple(key for key in plan.protected_fields if key not in conflicts))
            prompt = f'{field.label}은 그대로 둘까요? 바꾸려면 이 항목의 새 값과 단위만 알려주세요.'
            return hold(prompt,index=focus,fields=operations[focus].fields,refinement='compound')
        return hold('같은 항목을 그대로 둘지 바꿀지 확인해 주세요. 적용할 조건을 한 번에 적으면 다시 계산합니다.')

    if source_draft.saved:
        supplied = {item.fields[0] for item in operations if len(item.fields)==1 and item.action=='set'}
        waiting = tuple((spec,source_draft.saved['issues'][spec.key]) for spec,_ in describe(state,regions,source_draft.keys)
                        if spec.key not in supplied and _unit(spec) and not spec.options)
        if waiting:
            extra = tuple(Operation('set',None,prompt,(spec.key,),_unit(spec)) for spec,prompt in waiting)
            plan = replace(plan,composed_reply=True,edit_questions=tuple(
                EditQuestion(item.quote,value_index=index) for index,item in enumerate(extra,len(operations))))
            return hold(waiting[0][1],index=len(operations),fields=extra[0].fields,refinement='compound',draft=operations+extra)

    proposed, edits, retained, indices = {}, [], [], {}
    input_specs = {}
    cleared_fields, replay = {}, None
    for index, operation in enumerate(operations):
        candidates = describe(state,regions,operation.fields)
        if not candidates:
            return hold(f'“{operation.quote[:100]}”에서 지금 분석에 적용할 입력 항목을 알려주세요.')
        if len(candidates)>1:
            offered = candidates[:4]
            choices = [field.label for field,_ in offered]
            target = f'“{operation.quote[:100]}”에서 ' if len(operations)>1 else ''
            prompt = target+'어느 값을 바꿀까요? '+', '.join(choices)+' 중에서 알려주세요.'
            return hold(prompt,choices,index=index,fields=[field.key for field,_ in offered])
        field, old = candidates[0]
        original = field
        field = field.with_unit(operation.unit)
        if operation.action=='retain':
            retained.append(dict(key=field.key,label=field.label,before=old,after=old,operation='retain',
                                 quote=operation.quote,operand=None))
            continue
        saved_period = None
        if operation.keep_cost_period_quote and not operation.amount_quote and operation.needs_cost_months(field):
            saved_period = recorded_cost_period(state,field)
            if saved_period:
                operation = replace(operation,amount_quote=saved_period[0])
        if operation.needs_cost_months(field):
            if operation.operand is None:
                prompt = f'{field.label}에 서로 다른 월액을 입력하셨어요. 적용할 월액 하나와 한 해 납부 개월 수를 알려주세요.'
            else:
                monthly = f'{float(operation.operand):,.12g}'
                prompt = f'월 {monthly}원을 보관했어요. {field.label}에 한 해 몇 개월분을 적용할까요? 0~12개월로 알려주세요.'
            plan = replace(plan,composed_reply=True)
            return hold(prompt,index=index,fields=[field.key],refinement='cost_months')
        if operation.action=='set' and operation.operand is None and _LITERAL_LINK.search(operation.quote):
            return hold(f'{field.label}에 적용할 정정값을 하나만 알려주세요.',index=index,fields=[field.key],refinement='value')
        bases = pending_input.get('bases',{})
        basis = plan.relative_bases.get(field.key) if operation.action in ('scale','points','offset') else None
        if operation.action in ('scale','points','offset') and not basis and source_draft.prior_value(field.key,old)!=old:
            return hold(f'{field.label}에 확정값과 보관한 값이 있습니다. 이번에 적용할 최종 값과 단위를 알려주세요.',
                        index=index,fields=[field.key],refinement='value')
        field_quote = plan.field_answers.get(field.key)
        required_quotes = [None if saved_period else operation.amount_quote,field_quote,operation.keep_cost_period_quote]
        if basis and (source_draft.saved or basis.get('amount_quote')):
            required_quotes += [basis.get('amount_quote'),basis.get('quote')]
        earlier_quotes = [quote for quote in dict.fromkeys(required_quotes) if quote and quote not in wording]
        if evidenced_quotes(earlier_quotes,state['messages'],carried_quotes)!=earlier_quotes:
            return hold(f'{field.label}의 앞선 수치를 확인할 수 없습니다. 값과 단위를 알려주세요.',
                        index=index,fields=[field.key],refinement='value')
        if basis:
            old = basis['value']
        elif operation.action in ('scale','points','offset') and field.key in bases and old!=bases[field.key]:
            return hold(f'{field.label}의 기준값이 바뀌었습니다. 이번 계산에 적용할 값과 단위를 알려주세요.',
                        index=index,fields=[field.key],refinement='value')
        source_revision = None
        try:
            if operation.action=='refer':
                value, source_revision = recorded_input(state,field,operation.reference_revision,regions)
            else:
                value = operation.value(field,old)
        except (ValueError,TypeError,OverflowError) as error:
            return hold(str(error),index=index,fields=[field.key],refinement='value')
        if operation.action=='clear':
            cleared_fields[field.key] = (field.key,*field.clear_related)
            replay = field.clear_replay
        if field.key in proposed:
            if proposed[field.key]==value and input_specs[field.key].label==field.label:
                continue
            first = indices[field.key]
            draft = operations[:index]+operations[index+1:]
            return hold(f'{field.label}에 서로 다른 변경이 들어왔습니다. 적용할 값 하나를 단위와 함께 알려주세요.',
                        index=first,fields=[field.key],refinement='value',draft=draft)
        proposed[field.key] = value
        input_specs[field.key] = field
        indices[field.key] = index
        edit = dict(key=field.key,label=field.label,before=old,after=value,operation=operation.action,
                    quote=operation.quote,operand=operation.operand,previous_revision=result_revision(state))
        if (relative_replay or state.get('input_questions') and operation.action in ('scale','offset','points')
                or plan.composed_reply and operation.action=='set'):
            edit['unit'] = _unit(field)
        if basis:
            edit['base_kind'] = basis['kind']
            if basis.get('quote'):
                edit['base_quote'] = basis['quote']
            if basis.get('amount_quote'):
                edit['base_amount_quote'] = basis['amount_quote']
        if operation.amount_quote:
            edit['amount_quote'] = operation.amount_quote
        if conversion := operation.unit_conversion(field):
            if saved_period:
                conversion.update(basis_revision=saved_period[1],reuse_quote=operation.keep_cost_period_quote)
            edit['unit_conversion'] = conversion
        if source_revision is not None:
            edit['source_revision'] = source_revision
        if field!=original and old is not None:
            edit['before_unit'] = original.label.rsplit('(',1)[1][:-1]
        if field_quote:
            edit['field_quote'] = field_quote
        edits.append(edit)
    unchanged = {edit['key'] for edit in edits if edit['operation']=='clear' and edit['before'] is None}
    for key in unchanged:
        proposed.pop(key)
        cleared_fields.pop(key)
    edits = [edit for edit in edits if edit['key'] not in unchanged]
    if not (edits or retained):
        return hold('선택한 조건은 이미 미입력 상태입니다.')
    if edits:
        try:
            changed_values = {key:value for key,value in proposed.items() if key not in cleared_fields}
            rows = [(input_specs.get(spec.key,spec),value,status) for spec,value,status in checklist(state,regions)]
            canonical = to_question(rows,changed_values) if changed_values else replay
            if plan.keep_other_inputs:
                canonical += '\n'+KEEP_OTHER_INPUTS
        except (ValueError,TypeError,OverflowError) as error:
            return hold(str(error))

    confirmed_ai, failure_code = bool(plan.recovered_fields), None
    selection_request=wording
    pending = state.get('input_disambiguation') or {}
    inputs = edits+retained
    carried_sources = [item for item in source_draft.saved.get('items', ()) if item['key'] not in proposed]
    quote_fields = ('quote','base_quote','amount_quote','base_amount_quote','field_quote')
    if config is not None and (pending or source_draft.saved and plan.relative_bases):
        prior_quotes={edit[name] for edit in inputs for name in quote_fields
                      if name in edit and edit[name] not in wording
                      and not (name=='amount_quote' and 'basis_revision' in (edit.get('unit_conversion') or {}))}
        prior_quotes.update(basis['selection_quote'] for basis in plan.relative_bases.values()
                            if basis.get('selection_quote') and basis['selection_quote'] not in wording)
        if plan.relative_bases and plan.composed_reply and pending.get('refinement')=='base':
            rate_question = pending['operations'][pending['index']]['quote']
            if rate_question not in wording:
                prior_quotes.add(rate_question)
        if prior_quotes:
            previous_requests = []
            for message in reversed(state['messages']):
                if message['role']!='user':
                    continue
                found = {quote for quote in prior_quotes if quote in message['content']}
                if found:
                    if source_draft.saved:
                        previous_requests.extend(sorted(found,key=message['content'].index,reverse=True))
                    else:
                        previous_requests.append(message['content'])
                    prior_quotes -= found
                if not prior_quotes:
                    break
            aged_quotes = list(dict.fromkeys(quote for quote in carried_quotes if quote in prior_quotes))
            prior_quotes.difference_update(aged_quotes)
            if prior_quotes:
                return hold('이전 요청에서 입력값을 확인할 수 없습니다. 적용할 항목과 값을 함께 알려주세요.')
            selection_request='\n'.join([*aged_quotes,*reversed(previous_requests),'확인 답변: '+wording])
    if carried_sources:
        try:
            selection_request = source_draft.with_sources(selection_request,carried_sources)
        except ValueError as error:
            return hold(str(error))
    if config is not None and not confirmed_ai and all(edit['quote'] in selection_request for edit in inputs):
        try:
            sources = [dict(key=edit['key'],label=edit['label'],quote=edit['quote'],value=edit['after'],
                            operation=edit['operation'],existing_value=edit['before'],operand=edit['operand'],
                            **{name:edit[name] for name in ('base_kind','base_quote','amount_quote','base_amount_quote','source_revision','field_quote','unit_conversion')
                               if name in edit}) for edit in inputs]
            sources.extend(carried_sources)
            instructions = ('활성 분석의 입력을 바꾸거나 해제하는 요청입니다. 기존값, 단위와 각 요청을 확인해 ID를 고르세요. '
                            '해제 요청에서 null은 해당 값이 미입력으로 돌아가는 뜻입니다.')
            if any(_LITERAL_LINK.search(edit['quote']) for edit in edits if edit['operation']=='set'):
                instructions += ' 인용에 사용자가 제외한 값과 정정한 값이 함께 있으면 정정한 값과 단위를 대조하세요.'
            if any('source_revision' in edit for edit in edits):
                instructions += ' refer 후보의 value는 source_revision의 검증된 계산 기록에서 가져온 값입니다. '
                instructions += '이전 값을 다시 쓰라는 사용자 요청에 해당하는 ID를 고르세요.'
            if selection_request != wording:
                instructions += ' 이전 요청의 수치에 마지막 확인 답변에서 고른 항목을 연결해 주세요.'
                if plan.composed_reply:
                    instructions += ' 같은 항목을 정정했으면 마지막으로 명시한 값과 인용을 적용합니다.'
                if pending.get('refinement')=='scope':
                    instructions += ' 마지막 확인 답변에서 수치의 적용 기준을 확정했습니다. 해당 계수의 ID를 선택하세요.'
            if any('field_quote' in edit for edit in inputs):
                instructions += ' field_quote는 직전 확인 질문에서 사용자가 고른 항목의 원문입니다.'
            if plan.relative_bases:
                instructions += ' 항목별로 base_kind의 확정값·보류값 중 직접 고른 기준과 existing_value를 대조하세요.'
            if any('amount_quote' in edit and 'unit_conversion' not in edit for edit in edits if edit['operation']=='set'):
                instructions += ' amount_quote는 앞서 적은 수치이고 quote는 새로 확인한 단위입니다. 이전 단위 대신 새 단위를 대조하세요.'
            if any('unit_conversion' in edit for edit in edits):
                instructions += ' unit_conversion은 서버가 정한 단위 환산입니다. 적용할 수치를 적은 quote와 확인한 적용 개월 수가 있다면 basis_quote를 대조하세요.'
            if pending.get('refinement')=='cost_months':
                focused = describe(state,regions,pending['fields'])
                if len(focused)==1:
                    instructions += (f' 방금 사용자가 답한 확인 질문은 {focused[0][0].label}의 납부 개월 수에 관한 것입니다. '
                                     '항목 이름 없이 답한 월액이나 기간은 이 비용에 해당합니다. 다른 비용의 명시한 변경은 별도로 대조하세요.')
            if any('basis_revision' in (edit.get('unit_conversion') or {}) for edit in edits):
                instructions += (' basis_revision은 검증한 이전 계산의 기록 번호입니다. '
                                 'basis_quote는 해당 기록의 적용 기간이며 reuse_quote는 이번에 그 기간을 유지해 달라는 요청입니다. '
                                 '사용자가 유지 요청과 함께 제시한 새 월액을 적용하는 입력 ID를 고르세요.')
            if any('amount_quote' in edit for edit in edits if edit['operation']=='scale'):
                instructions += ' 배율 후보에서 amount_quote는 처음 요청, quote는 사용자가 확인한 최종 배율입니다. 확정 배율을 적용한 후보 ID를 고르세요.'
            if any('base_amount_quote' in edit for edit in edits):
                instructions += ' base_amount_quote의 수치와 base_quote의 정정 단위를 기준값으로 대조하고, quote의 증감을 적용하세요.'
            if retained:
                instructions += ' retain은 보류 중 변경을 취소하고 이전 값을 유지하는 선택입니다. 해당 원문의 ID도 고르세요.'
            confirmed_ai = bool(select(selection_request,sources,instructions,config))
        except ProviderError as error:
            failure_code = error.code
            if relative_replay or state.get('route') in ('gas_connection','classroom_ventilation','building_hvac','seasonal_heating','community_air','school_exposure','printing_voc','carbon_replacement','coating_oxidizer','solvent_balance','cooking_program','market_electrification','laundry_voc','cooking_ventilation','alley_policy','manure_storage','compost_control'):
                if plan.composed_reply:
                    reply=hold('AI가 이번 변경을 확인하지 못했습니다. ‘확인한 조건으로 다시 계산해줘’라고 보내면 이어서 확인합니다.',
                               index=0,fields=operations[0].fields,refinement='retry')
                else:
                    reply=hold('AI가 이번 변경을 확인하지 못했습니다. 적용할 항목과 값을 다시 알려주세요.')
                reply.update(interpreter='llm_rejected',extraction=dict(message=wording,interpreter='llm_rejected',
                             failure_code=failure_code,read_only=True,applied_fields={}))
                if not plan.composed_reply and state.get('input_questions') and pending_input:
                    reply['input_disambiguation'] = deepcopy(pending_input)
                    reply['clarification']['choices'] = list((state.get('clarification') or {}).get('choices',()))
                return reply
    working = state
    retained_keys = {edit['key'] for edit in retained}
    if retained_keys and state.get('input_questions'):
        working = {**state,'input_questions':[issue for issue in state['input_questions']
                                               if not (issue['fields'] and set(issue['fields'])<=retained_keys)]}
    if retained and not edits:
        labels = ', '.join(edit['label'] for edit in retained)
        answer = retain_turn(working,wording,f'{labels} 변경을 취소하고 기존 값을 유지했어요.')
        answer.pop('input_disambiguation',None)
        answer['clarification'] = None
        interpreter = 'compatible_llm' if confirmed_ai else 'local'
        answer['interpreter'] = answer['extraction']['interpreter'] = interpreter
        answer['extraction']['retained_fields'] = {edit['key']:edit['before'] for edit in retained}
        return answer
    if questions := working.get('input_questions'):
        issue = questions[0]
        if not issue['fields'] and issue['operation'] and any(
                edit['quote']==issue['operation']['quote'] for edit in edits):
            working = {**working, 'input_questions': questions[1:]}
    if plan.composed_reply or relative_replay:
        question = working.get('question','')
        earlier = [quote for edit in inputs for name in quote_fields if (quote:=edit.get(name))
                   and quote not in question and quote not in wording
                   and (name=='amount_quote' and 'basis_revision' in (edit.get('unit_conversion') or {})
                        or quote in carried_quotes
                        or any(turn['role']=='user' and quote in turn['content'] for turn in state['messages']))]
        working = {**working,'question':'\n'.join([question,*dict.fromkeys(earlier),wording])[-4000:]}
    if cleared_fields:
        working = deepcopy(working)
        dropped = {name for names in cleared_fields.values() for name in names}
        for name in dropped:
            working['fields'].pop(name,None)
        if pending := working.get('pending_recheck'):
            keys = [name for name in pending['keys'] if name not in dropped]
            if keys:
                pending['keys'] = keys
            else:
                working.pop('pending_recheck')
    try:
        answer = _route_response(working,canonical,resources,use_llm=False,config=None,today=today,
                                 action_review_resolver=action_review_resolver)
    except (ValueError,TypeError,OverflowError):
        return hold('변경할 값의 범위와 단위를 확인해 주세요.')
    if state['route']!=answer.get('route'):
        return hold('현재 분석에 적용할 항목과 값을 확인해 주세요.')
    actual = current_values(answer,regions)
    if any(actual.get(edit['key'])!=edit['before'] for edit in retained):
        return hold('그대로 두기로 한 조건이 다른 변경과 함께 달라집니다. 함께 사용할 조건을 확인해 주세요.',
                    index=0,fields=operations[0].fields,refinement='retry')
    actual_labels = {spec.key:spec.label for spec,_,_ in checklist(answer,regions)} if any(spec.unit_variants for spec in input_specs.values()) else {}
    missing = [key for key,value in proposed.items() if actual.get(key)!=value
               or any(name in answer['fields'] for name in cleared_fields.get(key,()))
               or (input_specs[key].unit_variants and actual_labels.get(key)!=input_specs[key].label)]
    if missing:
        prompt = (answer.get('clarification') or {}).get('prompt') or '변경할 값의 범위와 단위를 확인해 주세요.'
        if len(missing)==1:
            key = missing[0]
            return hold(prompt,index=indices[key],fields=[key],refinement='value')
        return hold(prompt)
    recheck = answer.get('pending_recheck') or {}
    needs_cleared_input = recheck.get('origin')=='model_missing_input' and bool(set(recheck['keys']) & cleared_fields.keys())
    awaits_basis = recheck.get('origin')==BASIS_CONFIRMATION
    if len(edits)>1 and state.get('result') and not answer.get('result') and not (needs_cleared_input or awaits_basis):
        prompt = (answer.get('clarification') or {}).get('prompt') or '새 조건의 계산에 필요한 입력을 확인해 주세요.'
        if state['route']=='transit_demand' and 'budget_krw' in proposed and 'years' not in proposed and not plan.keep_other_inputs:
            return hold('바꿀 항목 외의 기존 통행·배출 수치를 새 예산에서도 그대로 쓸까요? 새 예산으로 수치도 달라지면 새 자료가 필요합니다.',
                        [KEEP_OTHER_INPUTS],index=0,refinement='dependencies')
        return hold(prompt)
    if not answer.get('input_questions'):
        answer.pop('input_disambiguation',None)
    answer['messages'][-2]['content'] = wording
    if cleared_fields:
        labels = ', '.join(edit['label'] for edit in edits if edit['key'] in cleared_fields)
        answer['messages'][-1]['content'] = f'해제한 조건은 {labels}입니다.\n\n'+answer['messages'][-1]['content']
    if retained:
        labels = ', '.join(edit['label'] for edit in retained)
        answer['messages'][-1]['content'] = f'{labels} 변경을 취소하고 기존 값을 유지했어요.\n\n'+answer['messages'][-1]['content']
    restored = [f"{edit['label']} {edit['after']:,.12g} · 계산 기록 #{edit['source_revision']}" for edit in edits if 'source_revision' in edit]
    if restored:
        answer['messages'][-1]['content'] = '이전 계산에서 가져온 조건\n\n- '+'\n- '.join(restored)+'\n\n'+answer['messages'][-1]['content']
    interpreter = 'compatible_llm' if confirmed_ai else 'local_fallback' if failure_code else 'local'
    extraction = answer.setdefault('extraction',{})
    carried_applied = {item['key']:item['value'] for item in carried_sources
                       if item['key'] in answer['fields'] and answer['fields'][item['key']]==item['value']}
    applied = {**carried_applied,**proposed}
    ai_updates = {key:proposed[key] for key in plan.recovered_fields} if plan.recovered_fields else applied if confirmed_ai else {}
    result = answer.get('result')
    # Reports validate the full set of fields passed to the model. Keep that
    # snapshot from the route even when this reply changed only one condition.
    model_fields = (result.get('adapter_request') or {}).get('fields') if result and result['kind'] in REPORT_KINDS else None
    applied_fields = model_fields if model_fields is not None and extraction.get('applied_fields')==model_fields else applied
    extraction.update(message=wording,interpreter=interpreter,contextual_edits=edits,
                      ai_updates=ai_updates,applied_fields=deepcopy(applied_fields))
    if plan.recovered_fields:
        extraction['recovered_inputs'] = list(plan.recovered_fields)
    if retained:
        extraction['retained_fields'] = {edit['key']:edit['before'] for edit in retained}
    if len(edits)==1:
        extraction['contextual_edit'] = edits[0]
    if confirmed_ai:
        extraction.setdefault('proposals',[]).extend(
            dict(key=edit['key'],value=edit['after'],quote=edit['quote'],status='accepted',
                 reason='원문에서 새로 찾은 입력 항목을 기존 입력표와 대조' if edit['key'] in plan.recovered_fields
                        else '직전 입력 조건과 이번 변경 요청을 대조')
            for edit in inputs if not plan.recovered_fields or edit['key'] in plan.recovered_fields)
        if not plan.recovered_fields:
            extraction['proposals'].extend(dict(key=item['key'],value=item['value'],quote=item['quote'],status='accepted',
                                                reason='보관한 입력의 원문과 계산 적용값을 대조')
                                           for item in carried_sources if item['key'] in carried_applied)
    if failure_code:
        extraction['failure_code'] = failure_code
    answer['interpreter'] = interpreter
    if plan.scope_checks:
        prompt = defer_scope(answer)
        answer.pop('result',None)
        answer.pop('result_revision',None)
        rows = '\n'.join(f"- {edit['label']} · {edit['after']:,.12g}" for edit in edits)
        answer['messages'][-1]['content'] = f'입력표에 반영한 값\n{rows}\n\n{prompt}'
    remember(state,answer,regions)
    return answer


def respond(state,text,resources,*,use_llm=False,config=None,today=None,action_review_resolver=None):
    from . import livestock_outcome
    from .meeting_brief_question import finish_turn as finish_brief
    from .conversation_state import bind_calculation_source, retain_turn
    from .dialogue_updates import remember_cost_periods
    from .grounded_reply import (carry_provider_retry, confirmation_prompt, is_provider_retry_action, provider_retry, rejected_provider_input,
                                 retry_context, reply_to_provider_retry)
    from .source_selection import capture_confirmed
    from .turn_scope import calculation_text

    if not isinstance(text,str) or not 1<=len(text.strip())<=4000:
        raise ValueError('질문을 1~4,000자로 입력하세요.')
    previous = state or new_state()
    retry = provider_retry(previous,text)
    if not retry and is_provider_retry_action(text):
        return bind_calculation_source(previous,retain_turn(previous,text.strip(),'다시 확인할 입력이 없어요. 바꿀 조건을 말씀해 주세요.'))
    if retry and (not use_llm or config is None):
        held = reply_to_provider_retry(previous,text,retry,'AI 설정에서 연결을 켠 다음 같은 입력을 다시 확인할 수 있어요.')
        return bind_calculation_source(previous,held)
    context = retry_context(previous,retry) if retry else state
    wording = (retry['question'] if retry else text).strip()
    request = calculation_text(wording)
    if not request:
        prompt = (confirmation_prompt(previous) or {}).get('prompt') or '계산에 적용할 조건을 알려주세요.'
        held = retain_turn(previous,text.strip(),'예시로 기록했어요. '+prompt)
        return bind_calculation_source(previous,carry_provider_retry(previous,held))
    outcome = livestock_outcome.split_request(context or previous,request,resources.get('regions',()))
    operand_request,endpoints = outcome if outcome else (request,())
    if not operand_request:
        details = (livestock_outcome.recorded_mass(context or previous),livestock_outcome.notice(endpoints))
        held = retain_turn(previous,text.strip(),'\n\n'.join(part for part in details if part))
        return bind_calculation_source(previous,carry_provider_retry(previous,held))
    with capture_confirmed() as confirmed:
        turn_today=(retry or {}).get('question_today') or today
        answer = _respond_turn(context,operand_request,resources,use_llm=use_llm,config=config,today=turn_today,
                               action_review_resolver=action_review_resolver)
    if saved := rejected_provider_input(previous,answer,text,retry=retry,today=turn_today or date.today().isoformat()):
        remember_cost_periods(previous,saved)
        return bind_calculation_source(previous,saved)
    if retry:
        answer['messages'] = [*previous['messages'][-38:],dict(role='user',content=text.strip()),answer['messages'][-1]]
        if answer.get('extraction'):
            answer['extraction'].update(retry_action=text.strip(),retried_question=request)
    elif operand_request!=wording:
        answer['messages'][-2]['content'] = wording
        extraction = answer.get('extraction') or {}
        for key in ('message','calendar_effect_trigger'):
            if extraction.get(key)==operand_request:
                extraction[key] = wording
    if endpoints:
        answer['messages'][-1]['content'] += '\n\n'+livestock_outcome.notice(endpoints)
    remember_cost_periods(previous,answer)
    answer = finish_brief(context or previous,answer,request.strip())
    return bind_calculation_source(previous,answer,confirmed,request=request.strip())


def _respond_turn(state,text,resources,*,use_llm=False,config=None,today=None,action_review_resolver=None):
    from . import analysis_history_question, facility_evidence_question, forecast_reply_audit, local_evidence_question, meeting_brief_question, policy_evidence_scope, policy_lineage_question, policy_scope_review_question, policy_window_question
    from .active_reply import routes_mixed_followup
    from .dialogue_updates import (RELATIVE_REPLAY_ROUTES, _parts, has_cost_period_changes, interpret, needs_numeric_recovery,
                                   needs_relative_replay, remember)
    from .grounded_reply import (carry_provider_retry, confirmation_prompt, confirmed_choice, provider_retry,
                                 read_saved_result, retain_unbound_confirmation, unanswered_confirmation)
    from .provider import ProviderError
    from .turn_scope import policy_part

    if 'regions' not in resources:
        resources = {**resources,'regions':()}
    wording = text.strip()
    previous = state or {}
    from .report_attachment import report_readout, support_year_edit

    if readout := report_readout(wording):
        from .conversation_state import retain_turn

        answer = retain_turn(previous or new_state(),wording,readout)
        answer['view_request'] = '대화'
        return answer
    if report_edit := support_year_edit(previous,wording,resources['regions']):
        answer = _respond(state,wording,resources,use_llm=use_llm,config=config,today=today,report_edit=report_edit)
        remember(state,answer,resources['regions'])
        return answer
    if (previous.get('result') or provider_retry(previous)) and re.fullmatch(
            r'(?:고마워(?:요)?|고맙습니다|감사(?:해요|합니다)|안녕하세요)[.!~]*',wording):
        from .conversation_state import retain_turn

        return carry_provider_retry(previous,retain_turn(previous,wording,'이어서 확인할 결과나 바꿀 조건을 말씀해 주세요.'))
    continuing = bool(previous.get('route') or previous.get('fields') or previous.get('result'))
    request = policy_part(wording, continuing=continuing, regions=resources['regions'])
    if not request:
        from .conversation_state import result_revision

        answer = deepcopy(state or new_state())
        if answer.get('result'):
            answer['result_revision'] = result_revision(answer)
        answer['revision'] += 1
        answer['view_request'] = '대화'
        answer['messages'].append(dict(role='user', content=wording))
        prompt = (confirmation_prompt(answer) or {}).get('prompt')
        notice = '이 질문은 대기환경 정책 분석 범위 밖입니다.'
        if answer.get('route') or answer.get('result') or prompt:
            notice += ' 기존 분석 조건은 유지했습니다.'
        reply = _say(answer, notice + ('\n\n이어서 필요한 조건입니다. '+prompt if prompt else
                                       ' 검토할 대기환경 정책이나 궁금한 효과를 알려주세요.'))
        return carry_provider_retry(previous,reply)
    from .policy_explanations import VERSION as EXPLANATION_VERSION, render as render_explanation, split_adjustment
    from .funding_ceiling_question import try_respond as funding_ceiling

    if answer := funding_ceiling(state,request,config=config if use_llm else None):
        answer['messages'][-2]['content'] = wording
        answer['extraction']['message'] = wording
        return answer

    if continuing and (separate := split_adjustment(request)):
        card, adjustment = separate
        answer = _respond_turn(state, adjustment, resources, use_llm=use_llm, config=config, today=today,
                               action_review_resolver=action_review_resolver)
        answer['messages'][-2]['content'] = wording
        answer['messages'][-1]['content'] = render_explanation(card)+'\n\n이어지는 계산·확인: '+answer['messages'][-1]['content']
        if answer.get('extraction'):
            answer['extraction']['message'] = wording
        answer['explanation'] = dict(version=EXPLANATION_VERSION,card=card,numeric_request_preserved=True)
        return answer
    if brief := meeting_brief_question.split_request(request):
        request,_ = brief
    elif meeting_brief_question.read_only(request,state) and not analysis_history_question.requested(request,state):
        answer=meeting_brief_question.respond(state,request,resources['regions'],config=config if use_llm else None)
        answer['messages'][-2]['content']=answer['extraction']['message']=wording
        return answer
    from .policy_assessment_return import try_respond as return_to_policy_calculation

    if answer:=return_to_policy_calculation(state,request,resources,config=config if use_llm else None,today=today):
        answer['messages'][-2]['content']=wording
        answer['extraction']['message']=wording
        return answer
    from .catalog_allocation import try_respond as allocate_budget

    if answer:=allocate_budget(previous,request,resources['regions']):
        answer['messages'][-2]['content']=wording
        return answer
    from .portfolio_options import try_respond as review_portfolio_options

    if answer:=review_portfolio_options(previous,request):
        answer['messages'][-2]['content']=answer['extraction']['message']=wording
        return answer
    from .forecast_conversation import handles_replay_command, try_respond as forecast_respond

    if handles_replay_command(previous, request):
        answer = forecast_respond(state, request, resources, today=today or date.today().isoformat(),
                                  config=config if use_llm else None, action_review_resolver=action_review_resolver)
        if answer is not None:
            answer['messages'][-2]['content'] = wording
            if answer.get('extraction'):
                answer['extraction']['message'] = wording
            return answer
    from .comparison_checks import read_reply as comparison_reply
    from .emission_review_question import cancel_comparison_reply,saved_dialogue,split_followup

    if turn:=comparison_reply(previous,request):
        if turn.get('cancelled'):
            answer=cancel_comparison_reply(state,request,turn,resources,config=config if use_llm else None,today=today)
        else:
            answer=_respond(state,request,resources,use_llm=use_llm,config=config,today=today,comparison_turn=turn)
        answer['messages'][-2]['content']=answer['extraction']['message']=wording
        return answer

    if previous.get('route')=='comparison' and '%' in request:
        from .comparison_rates import rate_directions
        from .short_comparison import FRESH,active

        if active(previous['fields']) and not FRESH.search(request) and any(
                direction.retain or direction.decline for direction in rate_directions(request)):
            answer=_respond(state,request,resources,use_llm=use_llm,config=config,today=today,
                            comparison_turn=split_followup(request))
            answer['messages'][-2]['content']=answer['extraction']['message']=wording
            return answer

    if answer:=saved_dialogue(state,request,resources,config=config if use_llm else None,today=today):
        answer['messages'][-2]['content']=answer['extraction']['message']=wording
        return answer
    if previous.get('route')=='comparison' and (turn:=split_followup(request)):
        answer=_respond(state,request,resources,use_llm=use_llm,config=config,today=today,comparison_turn=turn)
        answer['messages'][-2]['content']=answer['extraction']['message']=wording
        return answer
    from .record_input_lookup import lookup as lookup_record_input

    if inquiry:=lookup_record_input(previous,request,config=config if use_llm else None,regions=resources['regions']):
        answer,edit=inquiry
        if edit:
            evidence=answer['messages'][-1]['content']
            answer=_respond_turn(state,edit,resources,use_llm=use_llm,config=config,today=today,
                                 action_review_resolver=action_review_resolver)
            answer['messages'][-1]['content']=evidence+'\n\n'+answer['messages'][-1]['content']
        answer['messages'][-2]['content']=wording
        if answer.get('extraction'):
            answer['extraction']['message']=wording
        return answer
    from .industrial_capture_question import try_respond as industrial_capture
    from .vapor_recovery_question import try_respond as vapor_recovery
    from .furnace_trial_question import try_respond as furnace_trial
    from .maintenance_review_question import try_respond as maintenance_review
    from .waste_diversion_question import try_respond as waste_diversion
    from .waste_heat_question import try_respond as waste_heat
    from .industrial_waste_heat_question import try_respond as industrial_waste_heat

    for domain in (waste_heat,industrial_waste_heat,waste_diversion,maintenance_review,furnace_trial,industrial_capture,vapor_recovery):
        options = {'today':today} if domain is furnace_trial else {}
        if answer := domain(state,request,resources['regions'],config=config if use_llm else None,**options):
            answer['messages'][-2]['content'] = wording
            if answer.get('extraction'):
                answer['extraction']['message'] = wording
            return answer
    if answer := read_saved_result(previous,request) or unanswered_confirmation(previous, request):
        answer['messages'][-2]['content'] = answer['extraction']['message'] = wording
        return answer
    if previous.get('route')=='burner_priority':
        from .burner_priority_question import try_respond as burner_followup

        if answer:=burner_followup(state,request,resources['regions'],config=config if use_llm else None):
            answer['messages'][-2]['content'] = wording
            answer['extraction']['message'] = wording
            return answer
    if previous.get('route')=='joint_targets':
        from .joint_targets_question import amend_candidate

        if answer:=amend_candidate(previous,request,resources['regions'],config=config if use_llm else None):
            answer['messages'][-2]['content'] = wording
            if answer.get('extraction'):
                answer['extraction']['message'] = wording
            return answer

    from .backup_power_question import try_respond as backup_power
    from .cargo_equipment_question import binds_explicit_packet as binds_cargo_packet, try_respond as cargo_equipment
    from .port_budget_question import try_respond as port_budget
    from .port_ice_load_question import binds_explicit_packet as binds_ice_packet, try_respond as port_ice_load
    from .wheelwash_question import try_respond as wheelwash
    from .construction_dust_question import try_respond as construction_dust
    from .earthwork_support_question import try_respond as earthwork_support
    from .excavator_upgrade_question import try_respond as excavator_upgrade
    from .forklift_priority_question import try_respond as forklift_priority
    from .playground_exposure_question import try_respond as playground_exposure
    from .quarry_transport_question import try_respond as quarry_transport
    from .coal_transfer_question import try_respond as coal_transfer
    from .pump_replacement_question import try_respond as pump_replacement
    from .parking_question import try_respond as parking_demand
    from .commute_cycling_question import try_respond as commute_cycling
    from .bus_priority_question import try_respond as bus_priority
    from .tourist_shuttle_question import try_respond as tourist_shuttle
    from .home_retrofit_question import try_respond as home_retrofit
    from .kerosene_heatpump_question import try_respond as kerosene_heatpump
    from .wood_heating_question import try_respond as wood_heating
    from .gas_connection_question import try_respond as gas_connection
    from .classroom_ventilation_question import try_respond as classroom_ventilation
    from .building_hvac_question import try_respond as building_hvac
    from .seasonal_heating_question import try_respond as seasonal_heating
    from .community_air_question import try_respond as community_air
    from .school_exposure_question import try_respond as school_exposure
    from .printing_voc_question import NUMBERED as printing_reset, try_respond as printing_voc
    from .carbon_replacement_question import RESET as carbon_reset, try_respond as carbon_replacement
    from .recycled_aggregate_question import try_respond as recycled_aggregate
    from .port_truck_queue_question import try_respond as port_truck_queue
    from .shipyard_dust_question import try_respond as shipyard_dust
    from .shore_priority_question import try_respond as shore_priority
    from .stockpile_control_question import try_respond as stockpile_control

    connection = partial(gas_connection,tariffs=resources.get('household_gas_tariffs'),today=today or date.today().isoformat())
    room_air = partial(community_air,indoor=resources.get('indoor'))
    printing = partial(printing_voc,voc=resources.get('voc'))
    contextual_resets={'printing_voc':printing_reset,'carbon_replacement':carbon_reset}
    if previous.get('route') in RELATIVE_REPLAY_ROUTES and not re.search(
            r'새\s*(?:질문|대화)|처음부터|다른\s*(?:현장|조선소|사업장|정책|부두|시설|야적장|채석장|터미널)',request):
        from .source_draft import SourceDraft

        recover_numeric = bool(use_llm and config is not None and not previous.get('input_disambiguation')
                               and needs_numeric_recovery(previous,request,resources['regions']))
        source_reply = bool(SourceDraft(previous,previous['route'],True).saved)
        relative_edit = needs_relative_replay(previous['route'],request,source_reply=source_reply)
        if recover_numeric and not relative_edit:
            clauses = _parts(request)
            if len(clauses)==1:
                recover_numeric = _relative_domain_response(previous,request,resources['regions'],today=today) is None
            elif packet_binder := {'cargo_equipment':binds_cargo_packet,'port_ice_load':binds_ice_packet}.get(previous['route']):
                recover_numeric = not packet_binder(previous,request,clauses)
        cost_period_edit = has_cost_period_changes(previous,request,resources['regions'])
        if (recover_numeric or previous.get('input_disambiguation') or relative_edit or cost_period_edit) and (
                operation:=interpret(state,request,resources['regions'],recover_numeric=recover_numeric or cost_period_edit)):
            answer=_contextual_edit(state,operation,wording,resources,config=config if use_llm else None,
                                    today=today,action_review_resolver=action_review_resolver)
            return answer
    if (reset:=contextual_resets.get(previous.get('route'))) and not reset.search(request):
        operation=interpret(state,request,resources['regions'])
        if operation and (previous.get('input_disambiguation') or operation.unresolved or any(
                item.action!='set' or len(item.fields)>1 for item in operation.operations)):
            answer=_contextual_edit(state,operation,wording,resources,config=config if use_llm else None,
                                    today=today,action_review_resolver=action_review_resolver)
            return answer
    for domain in (carbon_replacement,printing,school_exposure,room_air,seasonal_heating,building_hvac,classroom_ventilation,connection,wood_heating,kerosene_heatpump,home_retrofit,tourist_shuttle,bus_priority,commute_cycling,parking_demand,coal_transfer,pump_replacement,quarry_transport,excavator_upgrade,forklift_priority,recycled_aggregate,stockpile_control,shipyard_dust,port_truck_queue,port_ice_load,wheelwash,earthwork_support,construction_dust,playground_exposure,port_budget,shore_priority,backup_power):
        if answer := domain(state,request,resources['regions'],config=config if use_llm else None):
            answer['messages'][-2]['content'] = wording
            if answer.get('extraction'):
                answer['extraction']['message'] = wording
            remember(state,answer,resources['regions'],include_additions=answer.get('route') in ('gas_connection','classroom_ventilation','building_hvac','seasonal_heating','community_air','school_exposure','printing_voc','carbon_replacement'))
            return answer

    if answer := cargo_equipment(state,request,resources['regions'],today=today or date.today().isoformat(),config=config if use_llm else None):
        answer['messages'][-2]['content'] = wording
        if answer.get('extraction'):
            answer['extraction']['message'] = wording
        remember(state,answer,resources['regions'])
        return answer

    for evidence_handler in (policy_scope_review_question.try_respond,policy_lineage_question.try_respond,forecast_reply_audit.try_respond,
                             policy_evidence_scope.try_respond,facility_evidence_question.try_respond):
        if evidence := evidence_handler(state,request,resources,config=config if use_llm else None):
            evidence['messages'][-2]['content'] = wording
            if evidence.get('extraction'):
                evidence['extraction']['message'] = wording
            return evidence
    if previous.get('route') == 'policy_evidence_scope':
        state = policy_evidence_scope.carry_accuracy_request(previous,request) or state

    if not analysis_history_question.requested(request,state):
        if window := policy_window_question.try_respond(state,request,resources['regions'],config=config if use_llm else None):
            window['messages'][-2]['content'] = wording
            window['extraction']['message'] = wording
            return window
        if evidence := local_evidence_question.try_respond(state,request,resources['regions'],config=config if use_llm else None):
            evidence['messages'][-2]['content'] = wording
            evidence['extraction']['message'] = wording
            return evidence
    if previous.get('source_review'):
        state = {key:value for key,value in previous.items() if key!='source_review'}

    if previous.get('route') in ('comparison','traffic_compliance') and (
            previous['fields'].get('traffic_calendar') or previous['fields'].get('traffic_week')):
        from .traffic_calendar_edit import try_respond as edit_traffic_calendar

        if answer := edit_traffic_calendar(state,request,resources,today=today or date.today().isoformat(),
                                           config=config if use_llm else None):
            answer['messages'][-2]['content'] = wording
            extraction = answer['extraction']
            if 'calendar_effect_trigger' in extraction:
                extraction['calendar_effect_trigger'] = wording
            else:
                extraction['message'] = wording
            return answer

    if previous.get('route')=='calendar_count':
        from .calendar_handoff import resume as resume_calendar_effect, try_respond as calendar_handoff

        used_config = config if use_llm else None
        run_comparison = partial(_respond,resources=resources,use_llm=use_llm,config=used_config,today=today)
        if answer := calendar_handoff(state,request,resources,run_comparison,today=today,config=used_config,wording=wording):
            answer['messages'][-2]['content'] = wording
            if answer.get('extraction') and 'calendar_effect_trigger' not in answer['extraction']:
                answer['extraction']['message'] = wording
            return answer
        if answer := resume_calendar_effect(state,request,wording,resources,run_comparison,today=today,config=used_config):
            return answer

    operation = interpret(state,request,resources['regions']) if previous.get('route') in ('carfree','school_idling') else None
    contextual_street = operation and (previous.get('input_disambiguation') or
                         any(change.action in ('scale','points','offset','refer','clear') for change in operation.operations))
    if not contextual_street and previous.get('route') in ('shore_berth','coal_emissions','rice_ammonia','sweeping_trial','road_link_review','flood_cleanup','corridor_restriction','carfree','school_idling'):
        if previous['route']=='shore_berth':
            from .shore_seasonal_question import try_respond as domain_edit
        elif previous['route']=='rice_ammonia':
            from .rice_ammonia_question import try_respond as domain_edit
        elif previous['route']=='sweeping_trial':
            from .sweeping_trial_question import try_respond as domain_edit
        elif previous['route']=='road_link_review':
            from .road_link_review_question import try_respond as domain_edit
        elif previous['route']=='flood_cleanup':
            from .flood_cleanup_question import try_respond as domain_edit
        elif previous['route']=='corridor_restriction':
            from .corridor_restriction_question import try_respond as domain_edit
        elif previous['route']=='carfree':
            from .carfree_question import try_respond as domain_edit
        elif previous['route']=='school_idling':
            from .school_idling_question import try_respond as domain_edit
        else:
            from .coal_emissions_question import try_respond as domain_edit

        # A pending domain field decides what a unit-only response means.
        if answer:=domain_edit(state,request,resources['regions'],config=config if use_llm else None):
            answer['messages'][-2]['content'] = wording
            if answer.get('extraction'):
                answer['extraction']['message'] = wording
            remember(state,answer,resources['regions'])
            return answer

    from .extraction_grounding import repeated_limits
    from .target_basis import framed_targets
    declared_limits = previous.get('route') in ('comparison','portfolio') and (
        (previous.get('pending_recheck') or {}).get('limit_conflicts') or repeated_limits(request)
        or previous['route']=='portfolio' and any(framed_targets(request)))
    if not declared_limits and not routes_mixed_followup(state,request) and (
            operation or (operation := interpret(state,request,resources['regions']))):
        answer = _contextual_edit(state,operation,wording,resources,config=config if use_llm else None,today=today,
                                  action_review_resolver=action_review_resolver)
        return answer

    failure = None
    try:
        choice = confirmed_choice(state, request, config) if use_llm else None
    except (ValueError, OSError, TypeError, KeyError) as error:
        failure = error if isinstance(error, ProviderError) else ProviderError('schema_mismatch')
        choice = False
    if choice is False:
        from .conversation_state import result_revision

        answer = deepcopy(state)
        code = failure.code if failure else 'choice_not_confirmed'
        pending = confirmation_prompt(state)
        if answer.get('result') is not None:
            answer['result_revision'] = result_revision(answer)
        answer.update(revision=answer['revision']+1, view_request='대화',
                      extraction=dict(message=wording, interpreter='llm_rejected', failure_code=code))
        answer.pop('ai_reply', None)
        answer['messages'].append(dict(role='user', content=wording))
        prompt = str(failure)+' ' if failure else '앞서 제시한 선택지 중 사용할 조건을 확인해 주세요. '
        return _say(answer, prompt+pending['prompt'])
    answer=_route_response(state,choice or request,resources,use_llm=use_llm,config=config,today=today,
        action_review_resolver=action_review_resolver)
    held = retain_unbound_confirmation(previous,answer,wording)
    if held is not answer:
        return held
    if choice or request != wording:
        user_turn = next(item for item in reversed(answer['messages']) if item['role'] == 'user')
        user_turn['content'] = wording
        if answer.get('extraction', {}).get('message') == request:
            answer['extraction']['message'] = wording
    if choice:
        answer['interpreter'] = 'compatible_llm'
        extraction = answer.setdefault('extraction', {})
        extraction.update(message=wording, confirmed_choice=choice, interpreter='compatible_llm')
        extraction.setdefault('proposals', []).append(dict(key='confirmed_choice', value=choice, quote=wording,
                                                           status='accepted', reason='직전에 제시한 선택지와 연결한 사용자 응답'))
    answer.pop('ai_reply',None)
    _acknowledge_updated_conditions(state, answer)
    remember(state,answer,resources['regions'])
    return answer


def exports(result):
    from clicomap.reporting.conversation import exports as render
    return render(result)
