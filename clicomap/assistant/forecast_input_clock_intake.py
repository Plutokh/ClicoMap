"""Keep independent unresolved fields while answering supported lag scenarios."""
from copy import deepcopy
import re

from clicomap.planning import forecast_input_clock as clock
from clicomap.planning import forecast_input_clock_focus as focus


def respond(state,text,resources,say,*,config=None):
    from .forecast_review_intake import GRAPH_JOIN,finish_review,month_switch,period,resolve_region
    context=state['forecast_context'];before=deepcopy(context);context.update(topic='review',review_clock_mode=True);context.pop('navigate',None)
    issues=deepcopy(context.get('review_issues',{}))
    old_issue=context.pop('focus_issue',None)
    if old_issue and old_issue.get('keys')!=['input_clock']:issues.setdefault('criteria',old_issue['prompt'])
    if re.search(r'PM\s*10|NOx|NO2|SOx|SO2|CO2|NH3|VOC',text,re.I):
        issues['pollutant']='이번 자료 시점 비교는PM2.5 관측·예측입니다. 요청 물질을PM2.5로 바꿀지 알려주세요. 다른 물질의 예측으로 대신 표시하지 않습니다.'
    elif re.search(r'PM\s*2[.]5|초미세먼지',text,re.I):issues.pop('pollutant',None)
    region,region_issue=resolve_region(text,resources.get('regions',[]))
    if region:context['region']=region;issues.pop('region',None)
    elif region_issue:context.pop('region',None);issues['region']=str(region_issue)
    edit,_=month_switch(text,context.get('review_window'))
    window,date_issue=period(text,context.get('review_window'))
    years={int(y) for y in re.findall(r'(20\d{2})\s*년',text)}
    if window and not edit and any(not int(window[0][:4])<=y<=int(window[1][:4]) for y in years):
        window=None;date_issue='서로 다른 평가 연도가 적혀 있습니다. 먼저 비교할 연속 기간 하나의 시작·종료를 알려주세요. 한 연도만 골라 대신 계산하지 않습니다.'
    if window:context['review_window']=list(window);issues.pop('date',None)
    elif date_issue:context.pop('review_window',None);issues['date']=date_issue
    previous=context.get('input_clock')
    original_focus=context.get('review_focus')
    # Migrate an old pending guard by re-reading its preserved user statements.
    if previous is None and old_issue and old_issue.get('keys')==['input_clock']:
        for message in reversed(state.get('messages',[])[:-1]):
            if message['role']=='user' and clock.recognizes(message['content']):
                previous,_,old_clock_issue=clock.interpret(message['content'])
                if old_clock_issue:issues['clock']=old_clock_issue
                if original_focus is None:
                    original_focus,_,migration_issues=focus.interpret(message['content'])
                    issues.update(migration_issues)
                break
    if original_focus is None and context.get('legacy_focus_source'):
        from clicomap.planning.forecast_review_focus import interpret as legacy_interpret
        try:original_focus,_=legacy_interpret(context['legacy_focus_source'])
        except ValueError as exc:issues['criteria']=str(exc)
    setting,stated_clock,clock_issue=clock.interpret(text,previous)
    if setting:context['input_clock']=setting
    if stated_clock:issues.pop('clock',None)
    if clock_issue:issues['clock']=clock_issue
    value,stated,new_issues=focus.interpret(text,original_focus)
    context['review_focus']=value
    if re.search(r'계산\s*시간|추론\s*시간|연산\s*비용',text):context['review_display']='compute_cost'
    elif {'criteria','measure','view'}&stated:context['review_display']='accuracy'
    context.setdefault('review_display','accuracy')
    for key in stated:issues.pop(key,None)
    issues.update(new_issues)
    if not context.get('input_clock'):issues.setdefault('clock','사용할 자료 시점을 알려주세요. 하루 지연으로 이틀 전 관측까지 또는 전날 관측까지 비교할 수 있습니다.')
    if not context.get('region'):issues.setdefault('region','어느 시도·시군구의 자료 시점별 예측을 볼까요?')
    if not context.get('review_window'):issues.setdefault('date','비교할 기간을 알려주세요. 2025-01-01~2026-10-31의 자료 시점별 비교가 있습니다.')
    context['review_issues']=issues
    if config is not None and not issues:
        from clicomap.planning.forecast_review_focus import compare_count_request
        from .provider import ProviderError
        from .regional_forecast_intake import confirm_inputs

        used_focus={key:value[key] for key in ('subset','threshold','operator') if 'criteria' in stated}
        if used_focus and (prior_threshold:=compare_count_request(text)):
            used_focus['criteria_before']=prior_threshold
        if 'reference' in stated:
            used_focus['reference']=value['reference']
        if 'view' in stated and GRAPH_JOIN.search(text):
            used_focus['view']=value['view']
        try:
            confirm_inputs(state,text,region,window,setting if stated_clock else None,None,used_focus,False,config)
        except ProviderError as error:
            state['forecast_context']=before
            state['extraction']=dict(message=text,interpreter='llm_rejected',failure_code=error.code,ai_updates={},applied_fields={})
            return say(state,str(error)+' 바꾸려는 지역·기간 또는 관측 기준을 다시 알려주세요.')
    if issues:
        choices=[]
        if 'clock' in issues:choices=['하루 지연으로 바꿀게','전날 관측까지 사용할게']
        elif 'reference' in issues:choices=['Timestral PM 단독으로 볼게','비선형 회귀로 볼게','선형 회귀로 볼게','최신 관측 유지로 볼게']
        prompt=' '.join(issues[k] for k in ('region','date','pollutant','clock','reference','criteria') if k in issues)
        return say(state,prompt,choices)
    try:
        from clicomap.reporting.forecast_input_clock import build
        state['result']=build(context['region'],*context['review_window'],text,input_clock=context['input_clock'],focus=value,display_intent=context['review_display'])
    except (OSError,ValueError,KeyError,TypeError) as exc:return say(state,str(exc))
    context.pop('legacy_focus_source',None)
    state['clarification']=None
    note=finish_review(state['result'],text,edit)
    state['messages'].append(dict(role='assistant',content='\n\n'.join(filter(None,(note,state['result']['summary'])))));state['messages']=state['messages'][-40:]
    return state
