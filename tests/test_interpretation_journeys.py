"""Real extraction flows retain bounded, portable source-to-input history."""
from copy import deepcopy
import json

import pytest

from clicomap.assistant import interpretation,provider
from clicomap.assistant.conversation import new_state,respond
from clicomap.assistant.conversation_state import calculation_source, result_revision
from clicomap.assistant.grounded_reply import turn_extraction
from clicomap.assistant.portfolio_parse import CONFIRM
from clicomap.planning.documents import fingerprint
from clicomap.planning.municipal_context import unavailable
from clicomap.reporting.municipal_brief import create as create_review,exports,validate as validate_review
from portfolio_support import resources


TODAY='2026-10-28'
SECRET='sk-synthetic-journey-secret-not-a-live-key'
CONFIG=provider.connection('https://no-network-journey.invalid/v1','synthetic-journey-model',SECRET)
Q='서울 강남구에서 예산 1억 5천만원으로3년 어떤 정책이 NOx를 가장 많이 줄여? 버스3대 보일러60대까지 가능. 하루에80km씩 운행해'


def propose(monkeypatch,updates):
    calls=[]
    def request(*args,**kwargs):
        calls.append(True)
        return dict(route='portfolio',updates=deepcopy(updates))
    monkeypatch.setattr(provider,'request_json',request)
    return calls


def start(monkeypatch,*,question=Q,updates=None):
    updates=updates if updates is not None else [dict(key='budget_million',value=150,quote='예산 1억 5천만원'),dict(key='daily_km',value=80,quote='하루에80km씩')]
    calls=propose(monkeypatch,updates);r=resources()
    state=respond(new_state(),question,r,today=TODAY,use_llm=True,config=CONFIG)
    assert calls==[True] and not state['result'] and CONFIRM in state['clarification']['choices']
    state=respond(state,CONFIRM,r,today=TODAY)
    assert state['result'],state['clarification']
    return state,r


def lineage(state):
    trace=interpretation.create(state['result'],state['extraction'])
    assert interpretation.validate(trace,state['result'])==trace
    return trace


def reseal(value):
    value.pop('seal',None);value['seal']=fingerprint(value)
    return value


def test_initial_ai_quotes_survive_local_confirmation_and_purpose_followup(monkeypatch):
    state,r=start(monkeypatch)
    assert state['extraction']['interpreter']=='local'
    trace=lineage(state)
    assert len(trace['steps'])==2 and trace['steps'][0]['interpreter']=='compatible_llm'
    assert trace['steps'][0]['proposals'][0]['quote']=='예산 1억 5천만원'
    assert trace['steps'][0]['ai_updates']['budget_million']==150
    budget=next(row for row in trace['rows'] if row['항목']=='총지출 예산')
    assert budget['계산전달값']==150_000_000 and budget['입력근거']=='앞선 대화의 AI·문장 대조 일치'
    state=respond(state,'감축량만 정확히 보여줘',r,today=TODAY)
    trace=lineage(state)
    assert len(trace['steps'])==3 and trace['steps'][0]['message']==Q
    assert trace['calculation_request']['budget_krw']==150_000_000
    assert trace['input_fields']['daily_km']==80 and trace['input_fields']['view_purpose']=='effects'
    assert any(row['입력근거']=='앞선 대화의 AI·문장 대조 일치' for row in trace['rows'])


def test_ai_only_goal_has_previous_ai_origin_after_local_confirmation(monkeypatch):
    question='서울 강남구에서 예산1억원으로3년 어떤 정책을 할까? 버스3대 보일러60대까지 가능. NOx를 중점으로 살펴보고 싶어'
    state,_=start(monkeypatch,question=question,updates=[dict(key='portfolio_goal',value='NOx',quote='NOx를 중점으로 살펴보고 싶어')])
    trace=lineage(state);first=trace['steps'][0]
    assert 'portfolio_goal' not in first['local_updates'] and first['ai_updates']['portfolio_goal']=='NOx'
    row=next(row for row in trace['rows'] if row['항목']=='정책 효과의 우선순위')
    assert row['해석값']==row['계산전달값']=='NOx' and row['입력근거']=='앞선 대화의 AI 추출·원문 대조'


def test_trace_and_downloads_replay_without_provider_configuration(monkeypatch):
    state,r=start(monkeypatch)
    state=respond(state,'이전 관측과 근거를 보여줘',r,today=TODAY)
    trace=lineage(state)
    review=create_review(state['result'],unavailable('11680','합성 검사: 별도 과거 관측 없음'),trace)
    bundle=exports(review);restored=json.loads(bundle['json'])
    assert validate_review(restored)==review and exports(restored)==bundle
    assert restored['interpretation']['steps'][0]['proposals'][0]['quote']=='예산 1억 5천만원'
    assert '앞선 대화의 AI·문장 대조 일치' in bundle['html']
    assert '앞선 대화의 AI·문장 대조 일치' in bundle['csv'].decode('utf-8-sig')
    for value in (json.dumps(review,ensure_ascii=False),bundle['html'],bundle['csv'].decode('utf-8-sig')):
        assert all(secret not in value for secret in (SECRET,CONFIG.base_url,CONFIG.model))


def test_read_only_reply_does_not_replace_the_calculation_source(monkeypatch):
    from clicomap.dashboard import conversation_workspace
    from clicomap.dashboard.conversation_history import snapshot

    state, material = start(monkeypatch)
    original = lineage(state)
    original_revision = result_revision(state)
    monkeypatch.setattr(conversation_workspace,'_policy_context',lambda region:unavailable(region,'합성 검증용 관측'))
    for text in ('고마워요.','내일 부산에 비가 오나요?'):
        state=respond(state,text,material,today=TODAY)
        assert turn_extraction(state).get('interpreter')!='compatible_llm'
    restored=snapshot(state,{},state['messages'])['state']
    assert result_revision(restored)==original_revision and restored['revision']>original_revision
    review=conversation_workspace._capture_review(restored['result'],restored)
    assert review['interpretation']==original
    assert '예산 1억 5천만원' in exports(review)['html']

    legacy={key:value for key,value in restored.items() if key!='calculation_input'}
    assert calculation_source(legacy) is None
    assert 'interpretation' not in conversation_workspace._capture_review(legacy['result'],legacy)
    tampered=deepcopy(restored)
    tampered['calculation_input']['revision']+=1
    assert calculation_source(tampered) is None


def test_number_evidence_mismatch_rechecks_identical_result_or_keeps_last_analysis(monkeypatch):
    from clicomap.dashboard import conversation_workspace as ui

    previous, data = start(monkeypatch)
    monkeypatch.setattr(ui,'_policy_context',lambda region:unavailable(region,'합성 검증용 관측'))
    question = '예산 1억원으로 바꿔 줘.'
    verified = respond(previous,question,data,today=TODAY)
    assert verified['result']['document']['request']['budget_krw'] == 100_000_000

    def wrong_evidence(calculated):
        changed = deepcopy(calculated)
        captured = changed['calculation_input']['extraction']
        captured.update(message=question,interpreter='compatible_llm',ai_updates={'budget_million':900},
                        proposals=[dict(key='budget_million',value=900,quote=question,status='accepted')])
        return changed

    with pytest.raises(interpretation.NumericEvidenceMismatch):
        ui._capture_review(verified['result'],wrong_evidence(verified))
    checked, review = ui._reviewed_reply(wrong_evidence(verified),previous,question,lambda:deepcopy(verified))
    assert checked['result'] == verified['result'] and validate_review(review) == review
    assert review['interpretation']['interpreter'] == 'local'
    assert '같은 결과를 확인했습니다' in checked['messages'][-1]['content']

    other = respond(previous,'예산 2억원으로 바꿔 줘.',data,today=TODAY)
    held, review = ui._reviewed_reply(wrong_evidence(other),previous,question,lambda:deepcopy(verified))
    assert review is None and held['result'] == previous['result']
    assert held['view_request'] == '대화' and held['pending_recheck']['keys'] == ['budget_million']
    assert result_revision(held) == result_revision(previous)
    assert '총지출 예산' in held['messages'][-1]['content']

def test_archived_input_source_is_frozen_with_its_own_calculation(monkeypatch,tmp_path):
    from clicomap.dashboard.conversation_history import HistoryStore, new_id

    original, material = start(monkeypatch)
    earlier=lineage(original)
    held=respond(original,'감사합니다.',material,today=TODAY)
    newer=respond(held,'예산은 9천만원으로 바꿔줘.',material,today=TODAY)
    assert result_revision(newer)!=result_revision(original)
    assert calculation_source(newer)['seal']==newer['result']['seal']
    assert calculation_source(newer,original['result']) is None

    path=tmp_path/'history.sqlite3'
    owner, thread=new_id(),new_id()
    HistoryStore(path).save(owner,thread,newer,{},newer['messages'])
    reopened=HistoryStore(path)
    saved=next(entry for entry in reopened.analyses(owner) if entry['revision']==result_revision(original))
    restored=reopened.load(owner,saved['id'],analysis=True)['state']
    assert restored['result']==original['result']
    source=calculation_source(restored)
    assert source['revision']==result_revision(original) and source['seal']==original['result']['seal']
    assert interpretation.create(restored['result'],source['extraction'])==earlier


@pytest.mark.parametrize('mutate',[
    lambda trace:trace['steps'][0]['ai_updates'].update(budget_million=999),
    lambda trace:trace['steps'][0]['proposals'][0].update(value=999),
    lambda trace:trace['steps'][0]['proposals'][0].update(status='rejected'),
    lambda trace:trace['steps'][0]['proposals'][0].update(quote='사용자가 하지 않은 말'),
    lambda trace:trace['steps'][0]['proposals'][0].update(quote='하루에80km씩'),
    lambda trace:trace['steps'][0]['applied_fields'].update(budget_million=999),
])
def test_resealed_forged_previous_ai_adoption_is_rejected(monkeypatch,mutate):
    state,_=start(monkeypatch);trace=lineage(state)
    mutate(trace);reseal(trace)
    with pytest.raises(ValueError):interpretation.validate(trace,state['result'])


def test_deleting_real_previous_proposals_cannot_preserve_claimed_ai_adoption(monkeypatch):
    state,_=start(monkeypatch);trace=lineage(state)
    trace['steps'][0]['proposals']=[];reseal(trace)
    with pytest.raises(ValueError):interpretation.validate(trace,state['result'])


def test_bounded_history_keeps_the_original_sources_of_live_inputs(monkeypatch):
    state,r=start(monkeypatch)
    for _ in range(14):state=respond(state,'감축량만 정확히 보여줘',r,today=TODAY)
    assert state['result'] and len(state['extraction_history'])==12
    assert len(state['extraction']['prior_steps'])==12
    trace=lineage(state)
    assert len(trace['steps'])==13 and trace['steps'][0]['message']==Q
    assert trace['steps'][0]['proposals'][0]['quote']=='예산 1억 5천만원'
    budget=next(row for row in trace['rows'] if row['항목']=='총지출 예산')
    assert budget['계산전달값']==150_000_000 and budget['입력근거']=='앞선 대화의 AI·문장 대조 일치'
    trace['steps'].insert(0,deepcopy(trace['steps'][0]));reseal(trace)
    with pytest.raises(ValueError):interpretation.validate(trace,state['result'])
    converted=respond(state,'예산은 9천만원으로 바꿔줘.',r,today=TODAY)
    trace=lineage(respond(converted,'감축량만 정확히 보여줘',r,today=TODAY))
    budget=next(row for row in trace['rows'] if row['항목']=='총지출 예산')
    assert budget['계산전달값']==90_000_000 and budget['입력근거']=='앞선 대화의 문장 해석·단위 환산'
    assert trace['input_fields']['daily_km']==80


def test_history_keeps_the_original_amount_for_a_retained_unit_confirmation():
    def step(message, changes=None, **context):
        return dict(message=message,local_updates=changes or {},applied_fields=changes or {},**context)

    original=step('운영비는 12만원입니다.')
    resolved=step('하루 기준입니다.',{'operating':.12},cost_bindings={'operating':{
        'field_message':original['message'],'field_quote':'운영비는 12만원','reply_quote':'하루 기준'}})
    tail=[step(f'결과 표시 변경 {index}',{'view_purpose':'effects'}) for index in range(15)]
    fields={'operating':.12,'view_purpose':'effects'}
    retained=interpretation.retain_steps([original,resolved,*tail],fields)
    assert len(retained)==12 and retained[:2]==[original,resolved] and retained[-1]==tail[-1]
    assert resolved not in interpretation.retain_steps([resolved,*tail],fields)


def test_new_question_discards_old_ai_sources_and_previous_budget(monkeypatch):
    state,r=start(monkeypatch)
    question='새 질문: 울산 남구에서1년 보일러는 정확히2대를 교체하면 효과가 어때?'
    state=respond(state,question,r,today=TODAY)
    assert state['extraction_history']==[] and state['extraction']['prior_steps']==[]
    assert 'budget_million' not in state['fields']
    state=respond(state,CONFIRM,r,today=TODAY);trace=lineage(state)
    assert len(trace['steps'])==2 and trace['steps'][0]['message']==question
    assert trace['calculation_request']['boiler_quantity']==2 and trace['calculation_request']['region']=='31140'
    assert not any(step['ai_updates'] or step['proposals'] for step in trace['steps'])
    assert Q not in json.dumps(trace,ensure_ascii=False)


def test_rejected_ai_budget_is_retained_as_rejected_not_adopted(monkeypatch):
    state,r=start(monkeypatch)
    propose(monkeypatch,[dict(key='budget_million',value=80,quote='예산5천만원')])
    state=respond(state,'예산5천만원으로 변경해줘',r,today=TODAY,use_llm=True,config=CONFIG)
    trace=lineage(state)
    assert trace['interpreter']=='local_fallback' and trace['ai_updates']=={}
    assert trace['proposals'][0]['status']=='rejected' and trace['calculation_request']['budget_krw']==50_000_000
    budget=next(row for row in trace['rows'] if row['항목']=='총지출 예산')
    assert budget['입력근거']=='문장 해석·단위 환산'


def test_unknown_secret_key_is_not_echoed_into_current_or_prior_trace(monkeypatch):
    state,r=start(monkeypatch)
    propose(monkeypatch,[dict(key='api_key',value=SECRET,quote='같은 조건')])
    state=respond(state,'같은 조건으로 다시 계산해줘',r,today=TODAY,use_llm=True,config=CONFIG)
    trace=lineage(state)
    assert trace['proposals']==[dict(key='unsupported',status='rejected',reason='지원하지 않는 AI 입력 키')]
    assert trace['interpreter']=='local_fallback' and trace['ai_updates']=={}
    assert SECRET not in json.dumps(trace)
