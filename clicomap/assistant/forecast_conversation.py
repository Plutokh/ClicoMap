"""Forecast questions have their own dates; policy schedules remain suspended."""
from copy import deepcopy
from datetime import date, timedelta
import re

from .conversation_state import archive_result, result_revision

LATEST = '최근 보유일의 예측·실측 비교'
MODELS = '예측 모델 비교를 볼게요'
RESUME = '이전 정책 검토로 돌아가기'
SAVED_POLICY_KEYS = ('fields','route','clarification','question','pending_recheck','pending_cost','pending_fixed_quantity',
                     'extraction','extraction_history','interpreter','explanation','explanation_only_scope','scope_guidance')
SUBJECT = r'PM\s*2[.]5|초미세먼지|미세먼지|농도|대기질|고농도|급상승'
PREDICT = r'예측|예상|전망|범위|내일|오늘|어떨|나빠|맞혔|맞췄|과소|과대|편향|오차|포함률|구간\s*점수|예보|확률|정확|미탐|오탐|놓친|놓쳤|경보'
POLICY = (r'예산|지원금|규제|운행제한|운행\s*제한|가동\s*조정|청소차|살수|보일러\s*지원|집진|대중교통|시행|사업비|'
          r'정책의|(?:신규|새|제안한)\s*정책|정책\s*(?:효과|적용|후|하면)')


def restore_policy(state, *, reuse_inputs=True):
    s = deepcopy(state)
    archive_result(s)
    saved = s.pop('forecast_policy',{})
    if not reuse_inputs:
        saved = {}
    original_revision = saved.pop('result_revision',None)
    original_seal = saved.pop('result_seal',None)
    for key in SAVED_POLICY_KEYS:
        s.pop(key,None)
    s.update(saved)
    s.setdefault('fields',{})
    s.setdefault('route',None)
    s.setdefault('question','')
    s.setdefault('clarification',None)
    s.pop('forecast_context',None)
    s['result']=None
    if saved.get('route') and saved.get('clarification') is None:
        for entry in reversed(s.get('history',[])):
            result=entry['result']
            if result['kind'] in ('forecast','forecast_review'):continue
            if original_revision is not None:
                if entry['revision']!=original_revision or result.get('seal')!=original_seal:continue
            else:
                request=result['adapter_request']
                if request['question']!=s['question'] or request['fields']!=s['fields']:continue
            from .conversation_models import validate_result
            try:validate_result(result)
            except (ValueError,TypeError,KeyError,OSError):break
            s.update(result=result,result_revision=entry['revision'])
            s['history'].remove(entry)
            break
    return s


PARTIAL_DAY = re.compile(r'(?<!\d)(\d{1,2})\s*월\s*(\d{1,2})\s*일')
DATE_ROLE = re.compile(r'(대상일|기준일|관측일)(?!(?:이|가|은|는)?\s*아(?:니|닙|닌))')


def _dates(text, today, previous=None):
    full = re.findall(r'(?<!\d)(20\d{2})\s*(?:년\s*|[-./])(\d{1,2})\s*(?:월\s*|[-./])(\d{1,2})\s*일?',text)
    partial = PARTIAL_DAY.findall(text) if not full and (previous or DATE_ROLE.search(text)) else []
    if len(full)>1 or len(partial)>1:
        return None,'하루 앞 전망은 대상일 한 날짜씩 확인합니다. 먼저 볼 날짜를 알려주세요.'
    if full or partial:
        if partial and not previous:
            return None,'예측 날짜의 연도도 알려주세요. 예를 들어 2026년 3월 5일 대상일입니다.'
        parts = full[0] if full else (previous[:4], *partial[0])
        try: explicit = date(*map(int,parts))
        except ValueError:return None,'달력에 없는 날짜입니다. 예측 대상일을 다시 알려주세요.'
        roles = set(DATE_ROLE.findall(text))
        basis = bool(roles & {'기준일', '관측일'} or not roles and re.search(r'기준(?!일)', text))
        if '대상일' in roles and basis or re.search(r'내일|오늘',text) and not roles and not basis:
            return None,'적어주신 날짜가 관측 기준일인가요, 예측 대상일인가요? 예: 2026-04-29 기준일 또는 2026-04-30 대상일.'
        if basis:return (explicit+timedelta(days=1)).isoformat(),None
        return explicit.isoformat(),None
    if '모레' in text:return (date.fromisoformat(today)+timedelta(days=2)).isoformat(),None
    if '내일' in text:return (date.fromisoformat(today)+timedelta(days=1)).isoformat(),None
    if '오늘' in text:return today,None
    return None,None


def _say(s, prompt, choices=(), reason='농도 전망의 날짜·근거와 정책 시행 조건을 구분합니다.'):
    s['clarification'] = dict(prompt=prompt,choices=list(choices),reason=reason)
    s['messages'].append(dict(role='assistant',content=prompt))
    s['messages'] = s['messages'][-40:]
    return s


def _replay_from_review(state, text):
    """Carry an explicit archived warning rule into the user's operating-cost edit."""
    from .forecast_replay_actions import ACTION_PATTERN, DAILY_LABEL, read_cost

    prior = (state or {}).get('result') or {}
    doc = prior.get('document', {})
    event = doc.get('decision', {})
    if (prior.get('kind') != 'forecast_review' or doc.get('display_intent') != 'decision'
            or event.get('event') != 'absolute' or not ACTION_PATTERN.search(text)
            or re.search(r'새\s*질문|처음부터|다른\s*정책', text)):
        return None
    rate, issue = read_cost(text, DAILY_LABEL)
    if rate is None and issue is None:
        return None
    return dict(region=doc['region'], window=[doc['start'], doc['end']], clock=doc['input_clock'],
                threshold={key: event[key] for key in ('threshold', 'operator')}, rules=[event['rule']],
                models=[doc['focus']['reference']])


def handles_replay_command(state, text):
    from .forecast_policy_replay import recognizes

    if recognizes(text):
        return True
    context = (state or {}).get('forecast_context') or {}
    choice = context.get('replay_choice')
    if context.get('topic') != 'policy_replay' or not choice:
        return False

    from .forecast_action_rule_question import requested

    return requested(text, choice) is not None


def try_respond(state, text, resources, *, today, action_review_resolver=None, config=None):
    fresh = bool(re.search(r'새\s*질문|처음부터',text))
    active = (state or {}).get('route') == 'forecast' and not fresh
    from .forecast_uncertainty_intake import BACK as UNCERTAINTY_BACK, models as uncertainty_models, requested as requests_uncertainty

    uncertainty = requests_uncertainty(text)
    uncertainty_reply = (active and (state.get('forecast_context') or {}).get('review_display') == 'uncertainty'
                         and (text == UNCERTAINTY_BACK or bool(uncertainty_models(text)[0])))
    from .forecast_policy_replay import (followup as replay_continues, independent_policy_request,
                                         recognizes as replay_requested, respond as replay_respond)
    if (active and (state.get('forecast_context') or {}).get('topic') in ('policy_replay','conditional')
            and independent_policy_request(text)):
        return None
    opening_action, action_operating = None, text
    pending_action = (state.get('forecast_context') or {}).get('replay_action_rule_draft') if active else None
    is_replay_opening = replay_requested(text)
    if is_replay_opening or pending_action:
        from .forecast_action_rule_opening import revise as revise_action, split_opening as split_action
        if is_replay_opening:
            opening_action, action_operating = split_action(text)
        if opening_action is None and pending_action and (answer := revise_action(pending_action, text)):
            opening_action, action_operating = answer, ''
    opening_vote, vote_operating = None, action_operating
    if replay_requested(action_operating):
        from .forecast_vote_question import split_opening
        opening_vote, vote_operating = split_opening(action_operating)
    pending_vote = (state.get('forecast_context') or {}).get('replay_vote_draft') if active else None
    if opening_vote is None and opening_action is None and pending_vote and 'vote_episode_goal' in pending_vote:
        from .forecast_vote_question import requested as revise_vote

        if revised_vote := revise_vote(text, pending_vote):
            opening_vote, vote_operating = revised_vote, ''
    if opening_vote is None and opening_action is None and active and (state.get('forecast_context') or {}).get('topic')=='policy_replay':
        from .forecast_replay_diagnostics import try_respond as diagnose_replay
        diagnosed=diagnose_replay(state,text,resources,action_review_resolver=action_review_resolver,config=config)
        if diagnosed is not None:return diagnosed
    from .forecast_policy_budget_question import requested_budget, split_combined_budget
    draft = (state.get('forecast_context') or {}).get('replay_budget_draft') if active else None
    intake = action_operating if vote_operating is None else vote_operating
    opening = requested_budget(intake, draft) or {}
    opening_budget = opening if opening.get('budget_rules') else None
    operating = '' if opening_budget else intake
    choices = []
    if opening_budget is None:
        opening_budget, operating, choices = split_combined_budget(intake, draft)
    previous_review = _replay_from_review(state, text) if active else None
    replay = bool(opening_action or opening_vote or opening_budget or choices or previous_review) or is_replay_opening or (active and (state.get('forecast_context') or {}).get('topic')=='policy_replay'
                                      and not uncertainty and text not in (LATEST,MODELS,RESUME) and replay_continues(text))
    from .forecast_review_intake import (DATED_REVIEW,MISSING_DAYS,VALIDATION_SCOPE,asks_audit_data,chooses_daily_review,
                                         compares_runtime_scope,requested as review_requested,respond as review_respond,period as review_period)
    prior_context = (state or {}).get('forecast_context', {}) if active else {}
    audit_data_request = asks_audit_data(text,prior_context)
    runtime_scope_request = compares_runtime_scope(text,prior_context)
    review_followup=active and (state.get('forecast_context') or {}).get('topic')=='review' and review_requested(text,state.get('forecast_context') or {})
    review_region_followup=False
    if active and (state.get('forecast_context') or {}).get('topic')=='review':
        from .forecast_review_intake import resolve_region
        candidate,region_issue=resolve_region(text,resources.get('regions',[]))
        review_region_followup=bool(candidate or region_issue)
    model = bool(re.search(r'Timestral|미세\s*조정|파인\s*튜닝|fine.?tun',text,re.I))
    from clicomap.planning.forecast_input_clock import recognizes as clock_requested
    from .regional_forecast_intake import conditions_first_request, wants_clock_review
    clock_scores = wants_clock_review(text)
    forecast = bool((re.search(SUBJECT,text,re.I) or clock_scores or clock_requested(text) and re.search(r'관측\s*자료',text))
                    and re.search(PREDICT,text,re.I))
    dated_records = re.search(r'20\d{2}\s*년|20\d{2}[-./]\d',text) and (re.search(r'관측|실측',text) or DATED_REVIEW.search(text))
    retrospective = bool((re.search(r'예보',text) or dated_records or VALIDATION_SCOPE.search(text) or audit_data_request or runtime_scope_request)
                         and re.search(r'예측|예보|전망',text) and review_requested(text,{}))
    conditional = bool(re.search(SUBJECT,text,re.I) and re.search(POLICY,text,re.I)
                       and re.search(r'넘으면|넘을\s*때|이상일\s*때|이상이면|초과하면|높으면|나쁜\s*날만|나쁨일\s*때|발령되면|예보면|고농도일?에만|확률.*(?:넘|이상)',text))
    conditional_followup = (active and (state.get('forecast_context') or {}).get('topic')=='conditional'
                            and not re.search(r'새\s*질문|처음부터|다른\s*정책',text)
                            and text not in (LATEST,MODELS,RESUME) and not model)
    daily_date_reply = active and (state.get('forecast_context') or {}).get('topic')=='daily' and PARTIAL_DAY.search(text) and DATE_ROLE.search(text)
    daily_review_reply=active and bool((state.get('forecast_context') or {}).get('episode_review')) and chooses_daily_review(text)
    presentation_reply = (active and (state.get('forecast_context') or {}).get('review_regional_mode')
                          and conditions_first_request(text) is not None)
    continuation = active and (daily_date_reply or daily_review_reply or review_followup or review_region_followup or
        presentation_reply or text in (LATEST,MODELS,RESUME,'90% 기준으로 볼게요') or
        bool(re.search(r'예측|예상|전망|범위|과소예측|포함률|정확도|확률|예보|관측|오차',text)) or
        bool(re.fullmatch(r'[\s0-9년월일./-]*(?:기준일|대상일)?[\s0-9년월일./-]*(?:이야|입니다|이에요|야|는)?',text)) or
        bool(re.fullmatch(r'(?:서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충청|전라|경상|제주)[가-힣\s]*(?:야|요)?',text)))
    # A policy's concentration response belongs to the IAM intake, not a baseline forecast.
    if not (conditional or conditional_followup or replay) and re.search(POLICY,text,re.I):
        return None
    if not (model or forecast or retrospective or conditional or conditional_followup or continuation or replay or uncertainty
            or uncertainty_reply or text in (LATEST,MODELS)):
        return None
    if (runtime_scope_request and not (replay or conditional or conditional_followup)
            and not re.search(r'오차|미탐|오탐|포함률|몇\s*(?:ms|초)|수치|이전.*(?:바꿔|변경)',text)):
        from .conversation_state import retain_turn
        from .conversation import new_state
        from clicomap.reporting.regional_forecast import RUNTIME_SCOPE

        return retain_turn(state or new_state(),text,RUNTIME_SCOPE)
    s = deepcopy(state or dict(messages=[],fields={},route=None,clarification=None,result=None,revision=0,history=[],question=''))
    if s.get('route') and s['route']!='forecast':
        s['forecast_policy'] = {k:deepcopy(s[k]) for k in SAVED_POLICY_KEYS if k in s}
        if s.get('result'):
            s['forecast_policy'].update(result_revision=result_revision(s),result_seal=s['result']['seal'])
    archive_result(s)
    inherited = None if fresh else s.get('fields',{}).get('region')
    context = deepcopy(s.get('forecast_context',{})) if active and not fresh else dict(region=inherited)
    prior=s.get('result') or {}
    if uncertainty and (document := prior.get('document', {})).get('policy_replay'):
        context.update(region=document['region'], review_window=[document['start'], document['end']],
                       input_clock=document['input_clock'], review_focus=document['focus'])
    if context.get('topic')=='review' and not context.get('review_focus') and prior.get('kind')=='forecast_review':
        context['legacy_focus_source']=prior['adapter_request']['question']
    s.update(result=None,revision=s.get('revision',0)+1,route='forecast',fields={},question=text,interpreter='local')
    s['extraction']=dict(interpreter='local_forecast',local_updates={},ai_updates={},conflicts=[],proposals=[])
    s.pop('extraction_history',None)
    for key in ('pending_recheck','pending_cost','pending_fixed_quantity','explanation','explanation_only_scope','scope_guidance'):
        s.pop(key,None)
    s.setdefault('messages',[]).append(dict(role='user',content=text))
    s['forecast_context'] = context
    if text == RESUME:
        saved_policy=s.get('forecast_policy',{})
        available = bool(saved_policy)
        was_calculated='result_revision' in saved_policy
        s = restore_policy(s)
        if not available:return _say(s,'이어갈 정책 조건이 없습니다. 지역·기간·검토할 정책을 알려주세요.')
        if s.get('result'):
            s['messages']=(s['messages']+[dict(role='assistant',content='이전 정책 결과를 다시 열었습니다. 예산이나 기간을 바꾸려면 이어서 알려주세요.')])[-40:]
            return s
        if was_calculated:return _say(s,'저장된 결과를 다시 열지 못해 이전에 확인한 조건을 복원했습니다. 계산할 조건을 이어서 알려주세요.')
        prior = s.get('clarification') or {}
        prompt = '이전 정책의 지역·예산·기간과 확인 대기 조건을 복원했습니다. '
        prompt += prior.get('prompt') or '바꾸려는 조건이나 이어서 볼 결과를 알려주세요.'
        return _say(s,prompt,prior.get('choices',()),prior.get('reason','이전 정책 조건으로 검토를 이어갑니다.'))
    if replay:
        if opening_vote and (vote_operating is None or opening_budget or choices):
            return _say(s, '운영 조건, 예보 합의 조건, 최소 예산 목표를 각각 문장으로 구분해 주세요. '
                        '합의 조건은 “예보 4개 중 2개 이상이 경보를 내면 대응해줘”처럼 적을 수 있습니다.')
        if opening_action and opening_vote and 'vote_episode_goal' in opening_vote:
            return _say(s, '고농도 첫날·이틀 안·지속일의 최소 예산은 조치에 같은 예보 합의 기준을 적용할 때 계산할 수 있습니다. '
                        '조치마다 다른 예보 기준이나 관측 시점을 유지하려면, 먼저 조치별 대응일과 비용을 비교할 조건을 알려주세요.')
        return replay_respond(s, text, resources, _say, opening_budget=opening_budget, opening_vote=opening_vote,
                              opening_action=opening_action, operating_text=operating, budget_choices=choices,
                              previous_review=previous_review, config=config, previous=state)
    if conditional:
        context.update(topic='conditional',original_question=text)
        return _say(s,'농도에 따라 정책을 켜고 끄는 조건부 실행 요청입니다. 관측 농도, 공식 예보 등급, 모델 초과확률 중 어떤 기준을 쓰려는지 확인해야 합니다. '
                    '현재는 해당 기간의 실시간 예보·확률 원장이 연결되지 않아 발령 횟수와 총비용을 계산할 수 없습니다. '
                    '목표 90% 예측구간을 고농도 확률 90%로 사용하지 않습니다. 원래 질문의 정책·예산·기간과 발령 조건은 함께 보존했습니다.',[MODELS])
    if conditional_followup:
        context['followups'] = (context.get('followups',[])+[text])[-20:]
        return _say(s,'발령 조건의 추가 설명을 원문과 함께 보존했습니다. 해당 기간의 관측·예보·확률과 정책을 실행한 날짜의 연결이 있어야 '
                    '발령 횟수·총비용·감축량을 계산할 수 있습니다. 발령 조건을 무시한 고정 기간 계산으로 바꾸지 않습니다. '
                    '별도 정책을 검토하려면 “새 질문”으로 지역·기간·정책을 알려주세요.',[MODELS])
    review=(clock_scores or review_requested(text,context) or review_region_followup or uncertainty or uncertainty_reply
            or daily_review_reply or presentation_reply) and not re.search(r'내일|오늘|모레',text)
    if text==MODELS or (model and not uncertainty and context.get('topic')!='review' and review_period(text)[0] is None):review=False
    if context.get('topic')=='review' and re.search(r'현재|실시간',text):
        return _say(s,'실제 자료 공개 시각을 검증한 실시간 예보가 아닙니다. 과거 관측과의 비교이며 공식 예보·정책 발령에 그대로 사용하지 않습니다.')
    if context.get('topic')=='review' and re.search(r'건강|편익|인과',text):
        return _say(s,'농도 예측 오차가 작아도 정책의 인과적 감축량·건강편익이 검증된 것은 아닙니다. 정책 유무의 농도 응답과 노출·역학 근거를 따로 확인해야 합니다.')
    if (model or text == MODELS) and not review:
        context.update(topic='models',navigate=True)
        return _say(s,'고농도일 포함률·과소예측·구간 폭·구간 점수와 계산비용을 함께 비교할 수 있습니다. '
                    '출력부 미세조정은 일부 기간의 범위를 소폭 개선했지만 급상승을 놓쳐 기본 모델을 유지했습니다. '
                    '모델 비교 화면에서 기간별 결과와 미세조정·추가 입력의 근거를 확인해 주세요.',[LATEST])
    if review:
        if context.get('topic')=='review' and MISSING_DAYS.search(text):
            s = review_respond(s,text,resources,_say,config=config)
            if s.get('result'):
                s['messages'][-1]['content'] += ' 관측이 없는 날짜는 보간하지 않고 실제 관측이 있는 비교 건수와 구분했습니다.'
            return s
        from .regional_forecast_intake import should_handle as regional_review
        if regional_review(s,text,resources):return review_respond(s,text,resources,_say,config=config)
    if '확률' in text:
        context.update(topic='probability',navigate=True)
        return _say(s,'현재 연결된 하루별 자료는 예상 농도와 목표 90% 범위입니다. 이 정보만으로 특정 농도를 넘을 정확한 확률을 계산하지 않습니다. '
                    '기간별 고농도 포함률과 경고의 정밀도·재현율은 모델 비교에서 확인할 수 있습니다.',[MODELS,LATEST])
    confidence=re.search(r'(\d+(?:[.]\d+)?)\s*%\s*(?:예측\s*)?(?:구간|범위|신뢰)|(?:구간|범위|신뢰)[^\n\d]{0,8}(\d+(?:[.]\d+)?)\s*%',text)
    if confidence and float(next(x for x in confidence.groups() if x is not None))!=90:
        context['requested_interval']=text
        return _say(s,'현재 보유한 결합 전망은 목표 90% 범위입니다. 다른 포함 수준의 범위는 별도 보정·검증이 필요해 임의로 넓히거나 바꾸지 않습니다.',
                    ['90% 기준으로 볼게요',MODELS])
    if review:return review_respond(s,text,resources,_say,config=config)
    context['topic'] = 'daily'
    context.pop('navigate',None)
    from .region_intake import resolve
    region, issue = resolve(text,resources.get('regions',[]))
    if region:context['region'] = region
    elif issue:
        context.pop('region',None)
        return _say(s,str(issue))
    elif re.search(r'서울|부산|대구|인천|광주|대전|울산|세종|경기|강원|충청|전라|경상|제주',text):
        context.pop('region',None)
        return _say(s,'지역을 확인하지 못했습니다. 시도와 시군구를 함께 알려주세요.')
    target, issue = _dates(text,today,context.get('target_date'))
    if issue:
        context.pop('target_date',None)
        return _say(s,issue)
    if target:context['target_date'] = target
    if text == LATEST:context['latest_observed'] = True
    if not context.get('region'):
        return _say(s,'어느 시도·시군구의 PM2.5 전망을 볼까요? 현재 예보와 과거 재현을 구분해서 안내합니다.')
    try:
        from clicomap.data_access.paths import DataPaths
        from clicomap.data_access.pm_outlook import load_outlook
        forecasts, observations, evaluation = load_outlook(DataPaths.from_environment())
        local = forecasts.loc[forecasts.region.eq(context['region'])]
        if local.empty:
            return _say(s,'선택한 지역의 검증된 전망 원장이 없습니다. 다른 지역을 알려주세요. 인근 지역 값으로 대체하지 않습니다.')
        if context.pop('latest_observed',False):
            valid = local.loc[local.observed.notna()]
            if valid.empty:return _say(s,'선택한 지역에는 실제 관측과 함께 비교할 수 있는 대상일이 없습니다.')
            context['target_date'] = valid.date.max().date().isoformat()
        first, last = local.date.min().date().isoformat(), local.date.max().date().isoformat()
        if not context.get('target_date'):
            return _say(s,f'어느 예측 대상일을 볼까요? 현재 연결된 원장은 {first}~{last}의 과거 재현입니다.',[LATEST,MODELS])
        if not local.date.eq(context['target_date']).any():
            return _say(s,f"요청한 {context['target_date']}의 검증된 전망은 현재 원장에 없습니다. 실시간 예보도 미연결 상태입니다. 보유한 날짜는 {first}~{last}의 과거 재현입니다. "
                        '현재 예보처럼 바꾸어 표시하지 않겠습니다. 과거 비교를 보려면 대상일을 알려주세요.',[LATEST,MODELS])
        from clicomap.reporting.forecast_outlook import from_tables
        name = next(r['name'] for r in resources['regions'] if r['code']==context['region'])
        s['result'] = from_tables(forecasts,observations,evaluation,context['region'],name,context['target_date'],text)
        s['clarification'] = None
        s['messages'].append(dict(role='assistant',content=s['result']['summary']))
        s['messages'] = s['messages'][-40:]
        return s
    except (OSError,ValueError,KeyError,TypeError,StopIteration):
        return _say(s,'검증된 전망 자료를 열지 못했습니다. 지역·대상일은 유지했습니다. 자료가 연결된 뒤 같은 조건으로 다시 확인할 수 있습니다.')
