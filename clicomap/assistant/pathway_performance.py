"""Explicit future branch indicators, separate from operational participation."""
from copy import deepcopy
import re
from .pathway_cohorts import preserve_response


@preserve_response
def apply(request,operations,*,preview=False):
    from clicomap.planning.pathway_service import months,validate_request
    r=deepcopy(request);clock=months(r['start'],r['months'])
    rule=operations.get('performance_rule');value=operations.get('performance_value')
    if not rule and not value:return r
    has_comparisons='comparisons' in r;comparisons=r.pop('comparisons',None)
    def finish():
        validated=validate_request(r)
        if has_comparisons:validated['comparisons']=comparisons
        return validated
    def index(month):
        if month not in clock:raise ValueError('성과 판단·예산 변경 월은 평가 기간 안이어야 합니다.')
        i=clock.index(month)
        if i<r['frozen_months']:raise ValueError('확정된 과거의 관측·성과를 미래 가정으로 덮어쓰지 않습니다.')
        return i
    if rule:
        if r.get('schema')==3 and not rule.get('fund'):raise ValueError('성과에 따라 예산을 바꿀 계정을 알려주세요. 예: 2027년12월 참여율70%미만이면 2028년1월부터 공통 계정 예산50%. 전용 계정도 자동으로 삭감하지 않습니다.')
        if rule.get('fund') and r.get('schema')!=3:raise ValueError('계정별 성과 규칙을 사용하려면 재원 계정과 교부 조건을 먼저 확인해야 합니다.')
        at=index(rule['at']);start=index(rule['start'])
        if not at<start:raise ValueError('성과 확인 뒤의 월부터 예산을 변경해야 합니다.')
        if not 0<=rule['threshold']<=100 or not 0<=rule['multiplier']<=10:raise ValueError('참여율 기준은0~100%, 예산 배수는0~10입니다.')
        existing=next((o for o in r['observations'] if o['month']==at and o['indicator']=='participation_pct'),None)
        if not value and not existing:
            if preview:return finish()
            raise ValueError(rule['at']+' 판단 월의 참여율을 미래 가정값으로 알려주세요.')
        r['rules']=[x for x in r['rules'] if (x['at_month'],x['indicator'],x.get('fund'))!=(at,'participation_pct',rule.get('fund'))]
        new=dict(at_month=at,from_month=start,indicator='participation_pct',operator=rule['operator'],threshold=rule['threshold'],budget_multiplier=rule['multiplier'])
        if rule.get('fund'):new['fund']=rule['fund']
        r['rules'].append(new)
    if value:
        at=index(value['at'])
        if not 0<=value['value']<=100:raise ValueError('참여율의 미래 가정값은0~100%입니다.')
        if not any(x['at_month']==at and x['indicator']=='participation_pct' for x in r['rules']):
            if preview:return finish()
            raise ValueError('이 판단 월의 참여율을 사용하는 성과 규칙부터 알려주세요.')
        r['observations']=[x for x in r['observations'] if (x['month'],x['indicator'])!=(at,'participation_pct')]
        r['observations'].append(dict(month=at,indicator='participation_pct',value=value['value'],basis='scenario',source='사용자가 명시한 미래 참여율 가정: '+value['quote']))
    return finish()


def try_respond(state,text):
    request=(state or {}).get('fields',{}).get('pathway_request')
    if not request or re.search(r'새\s*질문|처음부터',text):return None
    from .pathway_intake import collect
    patch=collect(text)
    updates={k:v for k,v in patch['operations'].items() if v['field'] in ('performance_rule','performance_value')}
    pending=state['fields'].get('pending_performance',{})
    ambiguous=bool(re.search(r'성과|가정|관측|실측|미만.*예산',text) and re.search(r'참여율',text) and not re.search(r'버스|보일러|가동률',text))
    if not (updates or pending or ambiguous):return None
    from .pathway_conversation import calculate
    s=deepcopy(state);commands={**pending,**updates}
    context=(state.get('result') or {}).get('observation_context')
    if context is None:
        for item in reversed(state.get('history',[])):
            if item['result']['document']['request']=={k:v for k,v in request.items() if k!='comparisons'}:context=item['result'].get('observation_context');break
    if pending and text in ('성과 변경 취소','변경 취소'):
        s=calculate(s,request,context);s['messages'][-2]['content']=text
        s['messages'][-1]['content']='미확인 성과 변경을 취소하고 기존 조건으로 돌아왔습니다.\n\n'+s['result']['summary']
        return s
    applied=False
    try:
        if not commands:raise ValueError('성과 분기 지표와 정책 실행 참여율을 구분해 주세요. 미래 성과값은 예: 2027년12월 참여율60%로 가정. 실제 관측은 확정 과거와 출처를 별도로 확인합니다.')
        updated=apply(request,commands)
        applied=True
        updated['provenance'].setdefault('conversation_assumptions',[]).extend('성과 분기 미래 가정·현장 실측 아님: '+op['quote'] for op in updates.values())
        s['question']=(s.get('question','')+'\n'+text)[-4000:]
        s=calculate(s,updated,context)
    except ValueError as error:
        if state.get('result'):s['history']=(s.get('history',[])+[dict(revision=s['revision'],result=state['result'])])[-10:]
        s['result']=None;s['revision']+=1
        if applied:s['fields']['pathway_request']=updated;s['fields'].pop('pending_performance',None)
        else:s['fields']['pending_performance']=commands
        s['clarification']=dict(prompt=str(error),choices=[] if applied else ['성과 변경 취소'],reason='운전 참여율과 성과 판단값을 섞거나 미래 값을 관측으로 간주하지 않습니다.')
        s['messages'].extend([dict(role='user',content=text),dict(role='assistant',content=str(error))]);s['messages']=s['messages'][-40:]
        return s
    s['messages'][-2]['content']=text
    s['messages'][-1]['content']='성과 분기의 미래 가정으로 다시 계산했습니다. 정책의 실행 참여율은 유지합니다.\n\n'+s['result']['summary']
    return s
