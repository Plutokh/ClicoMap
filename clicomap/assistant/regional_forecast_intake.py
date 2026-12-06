"""Regional evidence selection with independent unresolved conversation fields."""
from copy import deepcopy
import re

from clicomap.data_access.regional_forecast import supports, START, END
from clicomap.planning import forecast_input_clock as clock
from clicomap.planning import regional_forecast_focus as focus
from clicomap.planning import forecast_decision as decision
from clicomap.reporting.forecast_clock_accuracy import INTENT as CLOCK_ACCURACY

from . import forecast_uncertainty_intake as uncertainty


COST_REQUEST = r'계산\s*(?:시간|비용)|추론\s*(?:시간|비용)|연산\s*비용'
QUALITY_REQUEST = r'정확도|오차|포함률|구간\s*(?:점수|폭)|범위\s*폭|과소|과대|편향'
CLOCK_SCORES = re.compile(r'(?:입수|수신|관측\s*입력|입력\s*자료|자료\s*입력)\s*시점\s*(?:별|이\s*다른|에\s*따른)')
_FIRST = r'\s*(?:을|를|은|는)?\s*(?:먼저|부터|우선|앞에)\s*(?:보여|표시|정리|배치|나오|써|적어|볼)'
_CONDITIONS_FIRST = re.compile(r'(?:조건|비교\s*기준|평가\s*기준)' + _FIRST)
_NAMES_FIRST = re.compile(r'(?:예보|모형|모델|방법)\s*(?:이름|명칭)' + _FIRST)
_TWO_METHODS = re.compile(r'(?:예보|예측\s*방법|모형|모델)\s*(?:두|2)\s*(?:가지|종|개)|(?:두|2)\s*(?:가지|종|개)(?:의)?\s*(?:예보|예측\s*방법|모형|모델)')
_ALL_METHODS = re.compile(r'(?:모든|전체)\s*(?:예보|모형|모델)|(?:예보|모형|모델)\s*(?:전체|모두)')


def conditions_first_request(text):
    """Return an explicit change in presentation order, if stated."""
    if re.search(r'(?:먼저|우선|앞에)\s*(?:표시|정리|배치)\s*하지\s*마', text):
        return None
    conditions, names = _CONDITIONS_FIRST.search(text), _NAMES_FIRST.search(text)
    if bool(conditions) == bool(names):
        return None
    return bool(conditions)


def _requests(pattern, text):
    return any(not re.match(r'\s*(?:은|는|을|를|도)?\s*(?:빼|제외|말고|비교하지)', text[match.end():])
               for match in re.finditer(pattern, text))


def _requests_tradeoff(text):
    return _requests(COST_REQUEST, text) and _requests(f'{QUALITY_REQUEST}|{decision.REQUEST}', text)


def wants_clock_review(text):
    return bool(clock.comparison(text) or CLOCK_SCORES.search(text) and _requests(QUALITY_REQUEST,text))


def resolve_region(text, regions):
    from .forecast_review_intake import resolve_region as common
    from .novice_language import InputIssue
    expanded = text.replace('충남', '충청남도').replace('전남', '전라남도')
    region, issue = common(expanded, regions)
    aggregate = bool(re.search(r'(?:검증한\s*)?6\s*(?:개\s*)?(?:사례\s*)?지역\s*전체', text))
    if aggregate:
        if region or issue: return None, InputIssue('검증한6지역 전체와 특정 지역 중 공간 범위를 하나로 알려주세요.', 'region')
        return 'SIX_CASES', None
    if re.search(r'전국|전\s*지역|모든\s*지역', text):
        return None, InputIssue('이번 근거는 검증한6지역의 사례이며 전국 대표 결과가 아닙니다. 특정 시군구나 검증한6지역 전체를 선택해 주세요.', 'region')
    if not region and re.search(r'(?:울산|부산)(?:광역시)?\s*전체', text):
        return None, InputIssue('시 전체를 특정 구나6사례 지역으로 대신 계산하지 않습니다. 비교할 구를 알려주세요.', 'region')
    return region, issue


def should_handle(state, text, resources):
    from .forecast_review_intake import asks_audit_data

    context = state.get('forecast_context', {})
    region, issue = resolve_region(text, resources.get('regions', []))
    if uncertainty.requested(text) or context.get('review_display') == 'uncertainty': return True
    if _requests_tradeoff(text): return True
    if not (region or context.get('region')) and asks_audit_data(text,context): return True
    if not region and not context.get('region') and wants_clock_review(text): return True
    if supports(region): return True
    if region:
        if context.get('review_display') == 'tradeoff' and not _requests(QUALITY_REQUEST, text):
            return True
        if not decision.recognizes(text) and re.search(r'평균\s*오차|예측\s*오차|정확도|포함률|과소|과대|그래프', text): return False
        return bool(context.get('review_regional_mode') and (decision.recognizes(text) or context.get('review_display') == 'decision'))
    if context.get('review_regional_mode'):
        if not supports(context.get('region')) and re.search(r'평균\s*오차|예측\s*오차|정확도|포함률|과소|과대|그래프', text): return False
        return True
    return supports(context.get('region'))


def respond(state, text, resources, say, *, config=None, daily_from_episode=False):
    from .forecast_review_intake import GRAPH_JOIN, asks_audit_data, evaluation_calendar, finish_review, month_switch, period
    context = state['forecast_context']; context.update(topic='review', review_clock_mode=True, review_regional_mode=True)
    before=deepcopy(context)
    presentation = conditions_first_request(text)
    if presentation is not None:
        context['review_conditions_first'] = presentation
    context.pop('navigate', None)
    issues = deepcopy(context.get('review_issues', {}))
    for auto in ('availability', 'cost', 'methods'): issues.pop(auto, None)
    region, region_issue = resolve_region(text, resources.get('regions', []))
    if region: context['region'] = region; issues.pop('region', None)
    elif region_issue: context.pop('region', None); issues['region'] = str(region_issue)
    edit,_ = month_switch(text, before.get('review_window'))
    window, date_issue = period(text, before.get('review_window'))
    years = {int(y) for y in re.findall(r'(20\d{2})\s*년', evaluation_calendar(text))}
    if window and not edit and any(not int(window[0][:4]) <= y <= int(window[1][:4]) for y in years):
        window = None; date_issue = '서로 다른 평가 연도입니다. 비교할 연속 기간 하나의 시작·종료를 알려주세요. 한 연도만 골라 계산하지 않습니다.'
    if window: context['review_window'] = list(window); issues.pop('date', None)
    elif date_issue: context.pop('review_window', None); issues['date'] = date_issue
    if re.search(r'PM\s*10|NOx|NO2|SOx|SO2|CO2|NH3|VOC', text, re.I):
        issues['pollutant'] = '이 원장은PM2.5 관측·예측입니다. 다른 물질을PM2.5 점수로 대신 답하지 않습니다. 비교할 물질을 확인해 주세요.'
    elif re.search(r'PM\s*2[.]5|초미세먼지', text, re.I): issues.pop('pollutant', None)
    interval = re.search(r'(\d+(?:[.]\d+)?)\s*%\s*(?:예측\s*)?(?:구간|범위|신뢰)|(?:구간|범위|신뢰)[^\n\d]{0,8}(\d+(?:[.]\d+)?)\s*%', text)
    contrast_requested = uncertainty.requested(text)
    if interval and (not contrast_requested or re.search(r'예측\s*(?:구간|범위)', text)):
        if float(next(x for x in interval.groups() if x is not None)) == 90: issues.pop('interval', None)
        else: issues['interval'] = '이번 원장은 목표90% 범위만 보정·검증했습니다. 다른 포함 수준을 임의로 만들지 않습니다.90% 범위로 볼지 확인해 주세요.'
    elif re.search(r'90\s*%\s*기준', text): issues.pop('interval', None)
    clocks=clock.comparison(text)
    wants_clock_accuracy=bool(clocks or CLOCK_SCORES.search(text) and _requests(QUALITY_REQUEST,text))
    setting, clock_stated, clock_issue = clock.interpret(text, context.get('input_clock') or dict(clock.DEFAULT, horizon=1),
                                                        paired_request=wants_clock_accuracy)
    if setting: context['input_clock'] = setting
    if clock_stated: issues.pop('clock', None)
    elif wants_clock_accuracy and not clock_issue: issues.pop('clock', None)
    if clock_issue: issues['clock'] = clock_issue
    previous = context.get('review_focus')
    if previous and previous.get('reference') not in focus.METHODS:
        had_analysis = any(h.get('result', {}).get('kind') == 'forecast_review' for h in state.get('history', []))
        explicit_method = any(re.search(r'Timestral|기존|회귀|모델|출력부', m['content'], re.I) for m in state.get('messages', []) if m['role'] == 'user')
        if not had_analysis and not explicit_method: previous = None
    focus_text = text+' 고농도일' if daily_from_episode and '고농도' not in text else text
    value, stated, new_issues = focus.interpret(focus_text, previous)
    context['review_focus'] = value
    for key in stated: issues.pop(key, None)
    issues.update(new_issues)
    event, event_stated, event_issue = decision.interpret(text, context.get('review_decision'), focus=value, criteria_stated='criteria' in stated)
    context['review_decision'] = event
    if event_stated: issues.pop('decision', None)
    if event_issue: issues['decision'] = event_issue
    wants_cost = _requests(COST_REQUEST, text)
    wants_alerts = _requests(decision.REQUEST, text)
    asks_data = asks_audit_data(text,context)
    if asks_data:
        context['review_data_audit'] = True
    elif wants_cost or wants_alerts or wants_clock_accuracy or contrast_requested or 'view' in stated:
        context.pop('review_data_audit', None)
    if contrast_requested:
        context['review_display'] = 'uncertainty'
    elif daily_from_episode:
        event.update(rule='point',view='summary')
        context['review_display'] = 'decision'
    elif text == uncertainty.BACK:
        context['review_display'] = 'accuracy'
    elif _requests_tradeoff(text):
        context['review_display'] = 'tradeoff'
    elif wants_alerts or (event_stated and context.get('review_display') not in ('tradeoff', 'uncertainty')):
        context['review_display'] = 'decision'
    elif wants_cost: context['review_display'] = 'compute_cost'
    elif wants_clock_accuracy: context['review_display'] = CLOCK_ACCURACY
    elif context.get('review_display')==CLOCK_ACCURACY and re.search(r'비교.{0,6}(?:취소|해제)|(?:한\s*조건|전날|이틀\s*전).{0,10}(?:만\s*볼|만\s*봐)',text):
        context['review_display'] = 'accuracy'
    elif {'measure', 'view'} & stated and context.get('review_display') not in ('uncertainty',CLOCK_ACCURACY): context['review_display'] = 'accuracy'
    context.setdefault('review_display', 'accuracy')
    pair = None
    decision_methods = None
    methods_stated = None
    if context['review_display'] == 'decision':
        named, _ = uncertainty.models(text)
        previous_methods = context.get('review_decision_methods')
        if _ALL_METHODS.search(text):
            context.pop('review_decision_methods', None)
        elif (_TWO_METHODS.search(text) or previous_methods is not None or len(named) == 2 and '비교' in text):
            if '검증 원장이 없습니다' not in new_issues.get('reference', ''):
                selection, _ = uncertainty.models(text, previous_methods or ())
                context['review_decision_methods'] = selection
                methods_stated = named if named and selection else None
                if len(selection) == 2:
                    decision_methods = selection
                    value['reference'] = selection[0]
                    issues.pop('reference', None)
                elif selection:
                    issues['methods'] = (f"선택한 예보는 {focus.METHODS[selection[0]].split('·',1)[0]}입니다. "
                                         "함께 비교할 예보 한 가지를 알려주세요.")
                else:
                    issues['methods'] = '비교할 예보 두 가지를 알려주세요. 예를 들어 “최신 관측 유지와 선형 회귀”라고 적을 수 있습니다.'
            if decision_methods and 'selected_weather' in decision_methods and context['input_clock']['horizon'] == 2:
                issues['methods'] = '기존 기상 선택은 전날 관측 기준만 있습니다. 비교 방법을 바꾸거나 전날 기준을 선택해 주세요.'
                methods_stated = None
    if context['review_display'] == 'uncertainty':
        pair, issue = uncertainty.models(text, context.get('review_model_pair', ()))
        context['review_model_pair'] = pair
        if issue: issues['pair'] = issue
        else:
            issues.pop('pair', None)
            if '검증 원장이 없습니다' not in issues.get('reference', ''):
                issues.pop('reference', None)
            value['reference'] = pair[0]
            if 'selected_weather' in pair and context['input_clock']['horizon'] == 2:
                issues['availability'] = '기존 기상 예보는 전날 관측까지의 원장만 있습니다. 전날 기준이나 다른 예보를 선택해 주세요.'
    else:
        issues.pop('pair', None)
    if not context.get('region'): issues.setdefault('region', '어느 시도·시군구의 예측을 볼까요? 검증한6지역 전체도 선택할 수 있습니다.')
    elif not supports(context['region']):
        if context['review_display'] == 'tradeoff':
            issues['availability'] = '오차·구간·경보·추론시간을 한 표에서 비교하는 원장은 검증한 6개 지역에 있습니다. 이 지역을 유지하려면 예측 오차만 볼지, 비교 지역을 바꿀지 알려주세요.'
        else:
            issues['availability'] = '이 지역의 경보·자료 지연 원장은 아직 연결하지 않았습니다. 검증한6지역의 값으로 대신 답하지 않습니다.'
    if not context.get('review_window'):
        prompt='비교할 기간을 알려주세요.'
        if context['review_display']==CLOCK_ACCURACY:
            prompt+=' 같은 기간에서 전날 관측까지와 이틀 전 관측까지의 예측을 비교합니다.'
        issues.setdefault('date',prompt+f' 이 6지역은 {START}~{END}의 후향 자료를 보유합니다.')
    else:
        start, end = context['review_window']
        if start < START or end > END: issues['availability'] = f'이6지역은{START}~{END}의 예측·관측 쌍을 보유합니다. 요청 기간을 잘라 계산하지 않습니다. 비교할 기간을 다시 알려주세요.'
    if not decision_methods and value['reference'] == 'selected_weather' and context['input_clock']['horizon'] == 2:
        issues['availability'] = '기존 기상 선택의 검증 원장은 전날 관측까지 사용하는 조건만 있습니다. 이틀 전 조건을 다른 모델로 대신 계산하지 않습니다. 전날 관측으로 바꾸거나 비교 모델을 명시해 주세요.'
    if value['reference']=='selected_weather' and context['review_display']==CLOCK_ACCURACY:
        issues['availability']='기존 기상 선택은 전날까지의 원장만 있습니다. 두 시점을 비교하려면 Timestral PM, 비선형 회귀, 선형 회귀, 최신 관측 유지 중 하나를 알려주세요.'
    if context['review_display'] == 'compute_cost' and value['reference'] == 'selected_weather':
        issues['cost'] = '기존 기상 모형은 저장 예측을 재생해 이번 추론시간을 측정하지 않았습니다. 시간이 측정된Timestral·비선형 회귀·선형 회귀·최신 관측 유지 중 방법을 고르거나 정확도 보기로 바꿔주세요.'
    context['review_issues'] = issues
    if config is not None and (context['review_display'] in ('accuracy', CLOCK_ACCURACY) or daily_from_episode
                               or context.get('review_conditions_first') or presentation is not None or methods_stated or asks_data):
        from clicomap.planning.forecast_review_focus import compare_count_request
        from .provider import ProviderError

        try:
            accepted_focus={key:value[key] for key in ('subset','threshold','operator') if 'criteria' in stated and 'criteria' not in issues}
            if accepted_focus and (prior_threshold:=compare_count_request(text)):
                accepted_focus['criteria_before']=prior_threshold
            if 'reference' in stated and 'reference' not in issues and not methods_stated:
                accepted_focus['reference']=value['reference']
            if 'view' in stated and GRAPH_JOIN.search(text):
                accepted_focus['view']=value['view']
            confirm_inputs(state,text,region,window,setting if clock_stated else None,clocks,accepted_focus,wants_clock_accuracy,config,
                           conditions_first=presentation, methods=methods_stated, data_audit=asks_data)
        except ProviderError as error:
            state['forecast_context']=before
            state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
            return say(state,str(error)+' 바꾸려는 지역·기간 또는 관측 기준을 다시 알려주세요.')
    if issues:
        order = ('region', 'date', 'pollutant', 'clock', 'reference', 'methods', 'pair', 'criteria', 'decision', 'interval', 'availability', 'cost')
        choices = ['점예측 기준으로 검토할게', '상한 기준으로 검토할게'] if 'decision' in issues else []
        if 'clock' in issues: choices = ['전날 관측까지 사용할게', '하루 지연으로 볼게']
        prompt = ' '.join(issues[k] for k in order if k in issues)
        if set(issues) == {'reference'} and previous and previous.get('reference') not in focus.METHODS:
            start,end = context['review_window']
            prompt += f' {start}~{end}와 {focus.label(value)} 조건은 이어서 적용합니다.'
            choices = list(focus.METHODS.values())
        if presentation is not None:
            note = ('지역·기간·자료 시점과 판정 조건부터 보여드릴게요.' if presentation
                    else '기존 표시 순서로 돌아갈게요.')
            prompt = note + ' ' + prompt
        if asks_data:
            from clicomap.reporting.regional_forecast import AUDIT_MATCH

            prompt = AUDIT_MATCH + ' 기간을 정하면 날짜별 평가 쌍과 적용한 기준을 확인할 수 있어요. ' + prompt
        return say(state,prompt,choices)
    try:
        from clicomap.reporting.regional_forecast import build
        state['result'] = build(context['region'], *context['review_window'], text, input_clock=context['input_clock'],
            focus=value, decision=event, display_intent=context['review_display'],
            conditions_first=context.get('review_conditions_first', False), decision_methods=decision_methods,
            data_audit=context.get('review_data_audit',False),
            **({'contrast': pair} if pair else {}))
    except (ValueError, OSError, KeyError, TypeError) as exc: return say(state, str(exc))
    context.pop('legacy_focus_source', None); context.pop('focus_issue', None)
    state['clarification'] = None
    note = finish_review(state['result'],text,edit)
    answer = '\n\n'.join(filter(None,(note,state['result']['summary'])))
    state['messages'].append(dict(role='assistant', content=answer)); state['messages'] = state['messages'][-40:]
    return state


def confirm_inputs(state,text,region,window,setting,clocks,focus,requested,config,*,conditions_first=None,methods=None,data_audit=False):
    from .source_selection import select

    pairs=[]
    if region:
        pairs.append(('region',region,'비교 지역'))
    if window:
        pairs.append(('review_window',list(window),'평가 대상 기간'))
    if clocks:
        pairs.append(('clock_comparison',list(clocks),'전날·이틀 전 관측 마감'))
    elif setting:
        pairs.append(('input_horizon',setting['horizon'],'자료 마감 시점'))
    elif requested:
        pairs.append(('clock_comparison',[1,2],'입수 시점별 성능 비교'))
    if 'reference' in focus:
        pairs.append(('reference',focus['reference'],'비교 모형'))
    if 'subset' in focus:
        pairs.append(('criteria',{key:focus[key] for key in ('subset','threshold','operator')},'실제 관측의 채점 조건'))
    if 'criteria_before' in focus:
        pairs.append(('criteria_before',focus['criteria_before'],'비교에 사용할 변경 전 관측 기준'))
    if 'view' in focus:
        pairs.append(('review_view',focus['view'],'요청한 표시 방식'))
    if conditions_first is not None:
        pairs.append(('review_conditions_first',conditions_first,'적용 조건을 결과 앞에 배치'))
    if methods is not None:
        pairs.append(('review_decision_methods',methods,'이번 말에서 고른 비교 예보'))
    if data_audit:
        pairs.append(('review_data_audit',True,'원자료·평가 표본과 적용한 기준 검산'))
    if not pairs:
        return
    approved=select(text,[dict(key=key,value=value,label=label,quote=text) for key,value,label in pairs],
                    '관측 입력 마감과 평가 대상 기간을 구분하세요. 이 단계는 사용자가 제시한 입력만 확인합니다.',config)
    values={item['key']:item['value'] for item in approved}
    state['interpreter']='compatible_llm'
    state['extraction']=dict(message=text,interpreter='compatible_llm',ai_updates=values,applied_fields=values,
                             proposals=[dict(key=item['key'],value=item['value'],quote=item['quote'],
                                             status='accepted',reason='비교 조건을 사용자 문장과 대조') for item in approved])
