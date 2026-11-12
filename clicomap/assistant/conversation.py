"""A conversation is an editable calculation request, never an executable prompt."""
from .conversation_state import archive_result

from copy import deepcopy
from datetime import date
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
    for field,pattern in [('reduction_pct','NOx 순감축|감축 목표를'),('budget_million','총지출 예산|공공지원금 합계 예산'),('days','시행 일수'),('years','평가할 연수'),
        ('initial_ug_m3','시작 실내'),('outside_ug_m3','실외 PM'),('hours','평가할 시간'),('base_cadr','기준 유효'),
        ('policy_cadr','대안 유효'),('volume_m3','실 체적'),('quantity','사용량'),('base_content','기준 제품'),('policy_content','대안 제품')]:
        if re.search(pattern,prompt):return field
    return None


def _valid_updates(patch,regions,blocked=()):
    kept={}
    for key,value in patch.items():
        if key in blocked:continue
        try:validate({key:value},regions)
        except (ValueError,TypeError,OverflowError):continue
        kept[key]=value
    return kept


def _respond(state,text,resources,*,use_llm=False,config=None,today=None):
    s=deepcopy(state or new_state())
    s.pop('policy_tradeoff',None)
    previous_guidance=s.pop('scope_guidance',None)
    if not isinstance(text,str) or not 1<=len(text.strip())<=4000:raise ValueError('질문을 1~4,000자로 입력하세요.')
    text=text.strip();today=today or date.today().isoformat();date.fromisoformat(today)
    old=s.get('result')
    archive_result(s)
    s['result']=None;s['revision']+=1
    s['messages'].append(dict(role='user',content=text))
    prior_prompt=(s.get('clarification') or {}).get('prompt','')
    prior_choices=(s.get('clarification') or {}).get('choices',[])
    old_fields=deepcopy(s.get('fields',{}));old_route=s.get('route')
    if 'vehicle_scope' in old_fields.get('unmodeled_conditions','').split('|') and text=='공개 근거·대용값으로 예비 비교':
        prompt='차량을 어떤 방식으로 개선하려고 하나요? 차량 교체, 배출저감장치 설치, 운행제한 중 검토할 수단과 대상 차종을 알려주세요.'
        s['clarification']=dict(prompt=prompt,choices=[],reason='대용값 동의로 미확인 정책 수단을 결정하지 않습니다.')
        return _say(s,prompt)
    if s.get('explanation_only_scope') and (re.search(r'새\s*질문|처음부터',text) or
            re.search(r'차량\s*(?:운행)?\s*(?:제한|규제)|통행\s*규제|사업장\s*가동\s*조정',text)
            and not re.search(r'단열|창호|같이|함께|추가',text)):
        old_fields.pop('execution_scope',None);s.pop('explanation_only_scope',None)
    steps=deepcopy(s.get('extraction_history',[]))
    if s.get('extraction'):steps.append({k:deepcopy(v) for k,v in s['extraction'].items() if k!='prior_steps'})
    s['extraction_history']=steps[-12:]
    s['extraction']=dict(message=text,interpreter='local',local_updates={},ai_updates={},proposals=[],conflicts=[],applied_fields={},prior_steps=deepcopy(steps[-12:]))
    previous_recheck=s.pop('pending_recheck',None)
    route,patch,issues=local(text,resources['regions'],None,today,portfolio_context=old_route=='portfolio',shore_context=old_route=='shore',traffic_context=old_route=='comparison')
    # A new ranking criterion is a continuation, including across the legacy
    # comparison/portfolio boundary. Never drop the place, budget or horizon.
    from .extraction_grounding import priority_species
    priority=set(priority_species(text))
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
    from .feasibility_intake import choices as feasibility_choices,nonincrease,resolve_mass_role,declared_mass,update_cap_check,INTENT
    mass_entry=declared_mass(text)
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
        s['pending_recheck']=dict(keys=['budget_million'],prompt=prompt);return _say(s,prompt)
    if pending=='budget_million' and re.fullmatch(r'[\d,.영공일이삼사오육칠팔구십백천만억조\s]+(?:원)?',text):
        _,money_patch,money_issues=local('예산 '+text,resources['regions'],None,today,portfolio_context=old_route=='portfolio')
        if 'budget_million' in money_patch:patch['budget_million']=money_patch['budget_million'];issues.extend(money_issues)
        else:
            s['fields']=old_fields;s['route']=old_route
            prompt='금액 단위를 함께 알려주세요. 예: 예산50만원, 예산5천만원. 숫자만으로 백만원·만원을 정하지 않습니다.'
            s['clarification']=dict(prompt=prompt,choices=[],reason='미확인 금액 때문에 이전 지역·기간·후보 조건을 지우지 않습니다.')
            s['pending_recheck']=dict(keys=['budget_million'],prompt=prompt);return _say(s,prompt)
    if pending=='budget_million' and 'budget_million' not in patch:
        from .novice_language import budget_reply
        value=budget_reply(text)
        if value is not None:patch['budget_million']=value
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
    from .capacity_intake import transition as capacity_transition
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
    if re.search(r'날씨.*(?:어때|알려)|주식|코인|맛집|레시피',text):route='help';patch={}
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
    s['extraction']['local_updates']=deepcopy(patch)
    note=''
    direct_reply=text in prior_choices
    if old_fields.get('capacity_mode')=='site' and {'bus_capacity','boiler_capacity'}&patch.keys() and set(patch)<={'bus_capacity','boiler_capacity','specialist_kind'}:direct_reply=True
    if simple and pending in NUMBERS and pending!='budget_million':direct_reply=True
    if pending=='unit_support_krw':
        from .capacity_intake import unit_reply
        if unit_reply(text) is not None:direct_reply=True
    if pending=='years' and set(patch)<={'years','group'} and patch.get('years') is not None and re.fullmatch(r'\d+\s*년(?:으로|동안|투자로)?',text):direct_reply=True
    if pending=='budget_million' and set(patch)=={'budget_million'} and re.fullmatch(r'[\d,.영공일이삼사오육칠팔구십백천만억조\s]+원',re.sub(r'^(?:예산|한도)\s*','',text)):direct_reply=True
    if pending in ('bus_quantity','boiler_quantity') and simple and set(patch)=={pending}:direct_reply=True
    if use_llm and config is not None and text not in choices and not direct_reply and not issues:
        try:
            from .extraction_grounding import capture_audit
            with capture_audit() as audit:
                ai_route,ai=llm_patch(text,old_fields,resources['regions'],config)
            if not ai and any(proposal['status']=='rejected' for proposal in audit):
                raise ValueError('원문에서 확인한 AI 제안이 없습니다.')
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
            continuing_guidance=(previous_guidance and not patch.get('policy')
                and not re.search(r'새\s*질문|처음부터|다른\s*정책',text))
            if (ai_route=='comparison' and route in (None,'specialist','help')
                    and (proposed_fields.get('execution_scope')=='outside_supported_menu' or continuing_guidance)):
                audit.append(dict(key='route',value=ai_route,quote='',status='ignored',
                    reason='이전 질문의 정책·관측 범위를 변경할 새 실행 수단이 확인되지 않음'))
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
            s['extraction']['interpreter']='local_fallback'
            s['extraction']['proposals']=deepcopy(audit) if 'audit' in locals() else []
            safe_error=exc if isinstance(exc,ProviderError) else ProviderError('timeout') if isinstance(exc,TimeoutError) else ProviderError('connection') if isinstance(exc,OSError) else None
            s['extraction']['failure_code']=safe_error.code if safe_error else 'condition_grounding'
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
    region_reply=set(patch)=={'region'} and len(text)<=30 and old_route in ('comparison','portfolio')
    if patch.get('region') and old_fields.get('region') and patch['region']!=old_fields['region'] and not region_reply and not re.search(r'같은\s*조건|지역만|지역을.*바',text):changed=True
    if changed:
        pending_scope={k:old_fields[k] for k in {'unmodeled_conditions','waived_conditions','evidence_preference','decision_context','execution_vehicle','execution_scope',*FUND_NUMBERS,*FUND_TEXT} if k in old_fields} if not fresh else {}
        old_fields=pending_scope;s.pop('pending_cost',None);s.pop('pending_fixed_quantity',None)
        s['extraction_history']=[];s['extraction']['prior_steps']=[]
    if route=='voc':
        from .novice_language import InputIssue
        if 'quantity' in patch and {'base_quantity','policy_quantity'}&old_fields.keys():
            if re.search(r'양쪽|둘\s*다|동일|같은\s*사용량|기준과\s*대안',text):
                for key in ('base_quantity','policy_quantity','base_quantity_unit','policy_quantity_unit'):old_fields.pop(key,None)
            else:issues.append(InputIssue('사용량을 기준·대안 중 어느 쪽에 적용할까요? 예: 대안 사용량1200L, 또는 양쪽 사용량1200L. 서로 다른 기존 사용량을 한 값으로 바꾸지 않습니다.','quantity','quantity_unit','base_quantity','policy_quantity'))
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
    from .policy_constraints import unpack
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
    if issues:
        unresolved_region=any('시군구' in issue or '대상 지역' in issue for issue in issues)
        unresolved_period=bool(re.search(r'개월|분기|연수|기간',issues[0]))
        issue_keys=list(getattr(issues[0],'input_keys',()))
        if not issue_keys and not unresolved_region and not unresolved_period and re.search(r'우선.*물질|물질.*우선|절충안',issues[0]):issue_keys=['portfolio_goal','primary_pollutant']
        if unresolved_region:old_fields.pop('region',None)
        blocked=({'years','days','start','group'} if unresolved_period else set())|({'region'} if unresolved_region else set())|set(issue_keys)
        kept=_valid_updates(patch,resources['regions'],blocked)
        s['fields']={**old_fields,**kept}
        if kept:s['question']=text if changed or not s.get('question') else (s['question']+'\n조건 재확인 입력: '+text)[-4000:]
        s['extraction']['local_updates']=deepcopy(kept);s['extraction']['applied_fields']=deepcopy(s['fields'])
        context=getattr(issues[0],'feasibility_context',None)
        s['clarification']=dict(prompt=issues[0],choices=feasibility_choices(context) if context else ['지원되는 분석을 볼게요'] if len(issues)>1 else [],reason='모호한 조건은 재확인하고, 유효한 다른 조건은 유지합니다.')
        keys=issue_keys or (['years'] if unresolved_period else ['region'] if unresolved_region else [])
        if keys:s['pending_recheck']=dict(keys=keys,prompt=issues[0],**({'origin':'feasibility_recheck','context':context} if context else {'origin':'voc_recheck'} if getattr(issues[0],'voc_recheck',False) else {}))
        return _say(s,issues[0])
    try:validate(patch,resources['regions'])
    except (ValueError,TypeError,OverflowError) as exc:
        invalid=[]
        for key,value in patch.items():
            try:validate({key:value},resources['regions'])
            except (ValueError,TypeError,OverflowError):invalid.append(key)
        blocked={'years','days','start','group'} if {'years','days','start'}&set(invalid) else set()
        kept=_valid_updates(patch,resources['regions'],blocked)
        s['fields']={**old_fields,**kept}
        if kept:s['question']=text if changed or not s.get('question') else (s['question']+'\n조건 재확인 입력: '+text)[-4000:]
        s['extraction']['local_updates']=deepcopy(kept);s['extraction']['applied_fields']=deepcopy(s['fields'])
        s['clarification']=dict(prompt=str(exc),choices=[],reason='범위를 벗어난 값은 재확인하고, 유효한 다른 조건은 유지합니다.')
        if invalid:s['pending_recheck']=dict(keys=invalid,prompt=str(exc))
        return _say(s,str(exc))
    s['interpreter']='compatible_llm' if s['extraction']['interpreter']=='compatible_llm' else 'local'
    if previous_recheck and previous_recheck.get('origin')=='voc_recheck' and not changed:
        remaining=set(previous_recheck['keys'])-patch.keys()
        if remaining:
            s['pending_recheck']={**previous_recheck,'keys':sorted(remaining)};s['fields']={**old_fields,**patch}
            s['extraction']['applied_fields']=deepcopy(s['fields'])
            s['question']=(s.get('question','')+'\n추가 조건: '+text)[-4000:]
            s['clarification']=dict(prompt=previous_recheck['prompt'],choices=[],reason='허용 범위를 벗어난 모든 VOC 입력의 정정을 기다립니다.')
            return _say(s,previous_recheck['prompt'])
    if previous_recheck and not changed and not set(previous_recheck['keys'])&patch.keys() and not re.search(r'기존\s*(?:값|조건)(?:으로)?\s*(?:돌|복|계산|검토)|변경\s*취소',text):
        s['pending_recheck']=previous_recheck;s['fields']={**old_fields,**patch}
        s['extraction']['applied_fields']=deepcopy(s['fields'])
        s['question']=(s.get('question','')+'\n추가 조건: '+text)[-4000:]
        s['clarification']=dict(prompt=previous_recheck['prompt'],choices=[],reason='앞선 미확인 조건을 기존 값으로 자동 되돌리지 않습니다.')
        return _say(s,previous_recheck['prompt'])
    f={**old_fields,**patch}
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
        for key in ('bus_quantity','boiler_quantity'):f.pop(key,None)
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
    s['question']=text if changed or not s.get('question') else (s['question']+'\n추가 조건: '+text)[-4000:]
    cost_keys={'investment','operating','savings'}
    if route=='comparison' and not f.get('policy') and cost_keys&patch.keys() and text not in choices:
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
        return _say(s,prompt)
    if re.search(r'(?:평가)?기간.*바꾸|기간.*바꿔',text) and not ({'days','years','period_months','calendar_end'}|({'shore_hours','hours'} if route=='shore' else set()))&patch.keys():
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
    decision=decision_clarification(f)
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
    if route=='help' or route is None:
        s['clarification']=dict(prompt='어떤 정책을 검토하고 계신가요? 지역·기간·알고 싶은 결과를 편하게 적어주세요.',
            choices=['예산에 맞는 정책 조합을 추천해줘','NOx 최소100kg을 가장 적은 공공지원금으로 달성해줘','차량 운행제한과 사업장 가동조정을 비교해줘','정책 효과의 근거와 과거 관측을 확인하고 싶어요'],reason='검토 목적에 맞춰 지역·기간·예산부터 확인합니다.')
        return _say(s,note+'예산 안에서 실행할 정책 조합을 찾거나, 감축 목표에 필요한 지원금과 단기 대응책을 비교할 수 있습니다. 공개자료·계산값·가정과 과거 관측을 구분해 보여드립니다. '+s['clarification']['prompt'])
    if route=='specialist':
        s['clarification']=dict(prompt='이 질문은 분야별 세부 모델의 조건으로 검토할 수 있습니다. 같은 질문으로 세부 모델을 열거나 필요한 조건을 이어서 설명해 주세요.',
            choices=[],reason='서로 다른 물리량을 NOx 후보 순위로 자동 치환하지 않습니다.')
        return _say(s,note+s['clarification']['prompt'])
    try:
        validate(f,resources['regions'])
        result=MODELS[route](f,resources,s['question'],today)
        validate_result(result)
        s['result']=result
        return _say(s,note+result['summary'])
    except NeedInput as need:
        s['clarification']=dict(prompt=need.prompt,choices=need.choices[:4],reason=need.reason)
        if need.field:s['pending_recheck']=dict(keys=[need.field],prompt=need.prompt,origin='model_missing_input')
        return _say(s,note+need.prompt)
    except (ValueError,TypeError,KeyError,OverflowError) as exc:
        message='조건을 다시 확인해 주세요.'
        if isinstance(exc,ValueError):message=str(exc)
        else:message='계산에 필요한 자료 또는 입력 형식을 확인해 주세요.'
        # Show a bounded, non-provider diagnostic; no model/server configuration is stored here.
        s['clarification']=dict(prompt=message,choices=[],reason='계산이 성립하지 않아 이전 결과를 새 결과로 표시하지 않습니다.')
        return _say(s,note+message)


def respond(state,text,resources,*,use_llm=False,config=None,today=None,action_review_resolver=None):
    if not isinstance(text,str) or not 1<=len(text.strip())<=4000:raise ValueError('질문을 1~4,000자로 입력하세요.')
    date.fromisoformat(today or date.today().isoformat())
    from . import analysis_history_question

    if analysis_history_question.requested(text):
        return analysis_history_question.respond(state,text.strip())
    if state and 'view_request' in state:
        state={key:value for key,value in state.items() if key!='view_request'}
    pending_mass=((state or {}).get('pending_recheck') or {}).get('context') or {}
    if (pending_mass.get('declared_target') and not re.search(r'새\s*질문|처음부터|다른\s*정책',text)
            and re.search(r'기준\s*배출량|시행\s*후\s*(?:예상\s*|가정\s*)?배출량|감축\s*목표로|배출량\s*상한으로',text)):
        return _respond(state,text,resources,use_llm=use_llm,config=config,today=today)
    from .integrated_policy_tradeoff_question import try_respond as compare_tradeoff
    tradeoff=compare_tradeoff(state,text.strip(),resources)
    if tradeoff is not None:return tradeoff
    from .road_hourly_question import try_respond as road_hourly

    regions = resources.get('regions', ())
    hourly = road_hourly(state, text.strip(), regions)
    if hourly is not None:return hourly
    from .road_cleaning_study_question import try_respond as road_cleaning_study

    field_study = road_cleaning_study(state, text.strip(), regions)
    if field_study is not None:return field_study
    from .road_observation_question import try_respond as road_observation

    observation = road_observation(state, text.strip(), regions)
    if observation is not None:return observation
    from .forecast_conversation import try_respond as forecast_respond,restore_policy
    forecast=forecast_respond(state,text.strip(),resources,today=today or date.today().isoformat(),
        action_review_resolver=action_review_resolver)
    if forecast is not None:return forecast
    if (state or {}).get('route')=='forecast':state=restore_policy(state)
    from .road_treatment_question import try_respond as road_treatment

    treatment = road_treatment(state,text.strip(),regions)
    if treatment is not None:return treatment
    from .incinerator_question import try_respond as incinerator_reference
    from .waste_scope_question import try_respond as clarify_waste_scope

    waste = clarify_waste_scope(state, text.strip(), resources)
    if waste is not None:return waste
    incinerator = incinerator_reference(state, text.strip(), today or date.today().isoformat())
    if incinerator is not None:
        return incinerator
    from .industrial_reference_question import try_respond as industry_reference
    industrial=industry_reference(state,text.strip())
    if industrial is not None:return industrial
    from .exhaust_balance_question import try_respond as exhaust_balance
    exhaust=exhaust_balance(state,text.strip(),regions)
    if exhaust is not None:return exhaust
    from .stack_mass_question import try_respond as stack_mass
    stack=stack_mass(state,text.strip())
    if stack is not None:return stack
    if (state or {}).get('route') in ('industry_reference', 'incinerator_reference', 'stack_mass', 'road_treatment', 'road_observation', 'road_cleaning_study', 'road_hourly_case', 'exhaust_balance'):
        state=deepcopy(state)
        state.update(route=None,fields={},clarification=None)
    from .policy_explanations import classify,mixed,render,explain_only,VERSION
    card=classify(text.strip())
    if card and not mixed(text) and (state or {}).get('route')!='regional_iam' and not re.search(r'공개.{0,15}사례',text):
        return explain_only(state,text.strip(),card)
    from .regional_iam_conversation import HEALTH_OUTCOME, requests_assessment, try_respond as iam_respond
    active_iam=(state or {}).get('route')=='regional_iam'
    financial_only=False
    if active_iam and not requests_assessment(text.strip()) and not re.search(r'새\s*질문|처음부터',text):
        from .capacity_intake import extract as capacity_intake
        financial_only=capacity_intake(text.strip())[1]['count_purpose']
    if not financial_only:
        iam=iam_respond(state,text.strip(),resources,use_llm=use_llm,config=config)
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
            region,issue=resolve(state.get('question',''),resources['regions'])
            if region and not issue:fields['region']=region
        state.update(fields=fields,route=None,clarification=None)
        for key in ('pending_recheck','pending_cost','pending_fixed_quantity'):state.pop(key,None)
    from .pathway_conversation import try_respond
    pathway=try_respond(state,text.strip(),resources,today=today or date.today().isoformat(),use_llm=use_llm,config=config)
    if pathway is not None:return pathway
    text=text.strip();card=classify(text)
    if card and not mixed(text):return explain_only(state,text,card)
    s=_respond(state,text,resources,use_llm=use_llm,config=config,today=today)
    if card:
        s['messages'][-1]['content']=render(card)+'\n\n이어지는 계산·확인: '+s['messages'][-1]['content']
        s['explanation']=dict(version=VERSION,card=card,numeric_request_preserved=True)
    else:s.pop('explanation',None)
    return s


def exports(result):
    from clicomap.reporting.conversation import exports as render
    return render(result)
