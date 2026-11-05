from copy import deepcopy
import pytest

from pathway_support import request,policy
from clicomap.assistant.pathway_edits import edit_request
from clicomap.assistant.pathway_conversation import calculate,try_respond


def plan():
    r=request()
    r['policies']=[policy(id='boiler',name='보일러'),policy(id='bus',name='버스',pool='second')]
    return r


def test_disjoint_install_months_and_running_cohorts_stay_distinct():
    original=plan()
    changed,_=edit_request(original,'매년 1·3·5월만 보일러 설치')
    assert changed['policies'][0]['capacity']==[5 if i%12 in [0,2,4] else 0 for i in range(24)]
    assert changed['policies'][0]['duty']==[1.]*24
    assert changed['policies'][1]==original['policies'][1]
    assert original==plan()


def test_policy_specific_operations_and_original_snapshots():
    r=plan()
    changed,_=edit_request(r,'2027년 3월부터 2027년 5월까지 보일러 가동률 50%; 2028년 1월 버스 설치 상한 2대')
    assert changed['policies'][0]['duty'][2:5]==[.5]*3
    assert changed['policies'][1]['capacity'][12]==2
    assert changed['policies'][1]['capacity'][:12]==[5]*12
    short,_=edit_request(r,'2027년 3월부터 5월까지 보일러 가동률 50%')
    assert short['policies'][0]['duty'][2:5]==[.5]*3


def test_annual_budget_and_preparation_changes_in_natural_sentences_are_atomic():
    r=plan();r['budget_krw']=[100_000_000]+[0]*11+[200_000_000]+[0]*11
    original=deepcopy(r)
    out,notes=edit_request(r,'2년차 예산은 1억원으로 줄여줘. 보일러 설치 준비기간도 3개월로 바꿔줘.')
    assert sum(out['budget_krw'][:12])==100_000_000 and sum(out['budget_krw'][12:])==100_000_000
    assert out['policies'][0]['lead_months']==3 and out['policies'][1]==r['policies'][1]
    assert len(notes)==2 and r==original
    with pytest.raises(ValueError):edit_request(r,'2년차 예산은 1억원, 보일러 설치 준비기간은 999개월')
    with pytest.raises(ValueError,match='나눠'):edit_request(r,'2년차 예산은1억원 참여율50%')
    with pytest.raises(ValueError):edit_request(r,'2년차 예산은 마이너스1억원')
    assert r==original


def test_annual_budget_preserves_existing_monthly_allocation_and_frozen_past():
    r=plan();r['budget_krw'][13]=100
    with pytest.raises(ValueError,match='월별 예산'):edit_request(r,'2년차 예산은1억원')
    r['budget_krw']=[100_000_000]+[0]*11+[200_000_000]+[0]*11;r['frozen_months']=1
    with pytest.raises(ValueError,match='확정된'):edit_request(r,'첫해 예산은1억원')


@pytest.mark.parametrize('text',['3월 보일러 설치 중단','2029년 1월 보일러 설치 중단','2027년 3월 가동률 50%',
    '매년 1·3월 예산 1억원','2027년 3월 보일러 가동률 120%','2027년 3월 예산 -1억원','2027년 3월 보일러 가동률 -5%'])
def test_ambiguity_never_mutates_current_plan(text):
    original=plan();before=deepcopy(original)
    with pytest.raises(ValueError):edit_request(original,text)
    assert original==before


def test_conversation_reconfirmation_and_history():
    from municipal_support import context
    r=plan()
    state=dict(messages=[],fields={},revision=0,result=None,history=[],question='합성 시험')
    state=calculate(state,r,context())
    old=deepcopy(state['result'])
    s=try_respond(state,'3월 보일러 설치 중단',{},today='2026-11-03')
    assert not s['result'] and '어느 해' in s['clarification']['prompt']
    assert s['fields']['pathway_request']==r
    s=try_respond(s,'매년',{},today='2026-11-03')
    assert s['result'] and s['result']['document']['request']['policies'][0]['capacity'][2]==0
    assert s['result']['observation_context']==old['observation_context']
    assert state['result']==old


def test_confirmed_past_cannot_be_edited():
    r=plan();r['frozen_months']=2
    with pytest.raises(ValueError,match='확정된'):
        edit_request(r,'2027년 1월 예산 1억원')


def test_explicit_quantity_is_fixed_order_not_a_capacity_ceiling():
    r=plan()
    changed,_=edit_request(r,'2027년 1월 보일러 2대 설치; 2027년 2월 버스 1대 설치')
    assert changed['policies'][0]['orders'][0]==2
    assert changed['policies'][1]['orders'][1]==1
    assert changed['policies'][0]['capacity']==r['policies'][0]['capacity']


def test_llm_quotes_must_cover_all_changes_and_keep_order(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.pathway_edits import llm_clauses
    text='2027년 3월 보일러 가동률 50% 하고 2027년 4월 버스 참여율 80%'
    q=['2027년 3월 보일러 가동률 50%','2027년 4월 버스 참여율 80%']
    monkeypatch.setattr(provider,'request_json',lambda *a,**kw:{'quotes':q})
    assert llm_clauses(text,plan(),object())==';'.join(q)
    for bad in ([q[0]],[q[1],q[0]],[q[0],q[0]],[q[0],'2027년 4월 버스 참여율 100%']):
        monkeypatch.setattr(provider,'request_json',lambda *a,**kw:{'quotes':bad})
        with pytest.raises(ValueError):llm_clauses(text,plan(),object())


def test_conflicting_budget_reasks_then_accepts_one_explicit_amount():
    from clicomap.assistant.conversation import respond
    r={'regions':[{'code':'11680','name':'서울 강남구'}]}
    s=respond(None,'서울 강남구에서 2027년부터 1년간 보일러 지원을 첫해 1억원, 첫해 2억원으로 단계적으로 검토해줘',r)
    assert '두 금액' in s['clarification']['prompt'] and not s['clarification']['choices']
    s=respond(s,'첫해 예산은 2억원',r)
    assert s['clarification']['choices']==['공개 참고 근거로 계획 만들기']


def test_missing_public_sources_is_a_clarification():
    from clicomap.assistant.conversation import respond
    r={'regions':[{'code':'11680','name':'서울 강남구'}]}
    s=respond(None,'서울 강남구에서 2027년부터 1년간 첫해 1억원으로 보일러 지원을 단계적으로 검토해줘',r)
    s=respond(s,'공개 참고 근거로 계획 만들기',r)
    assert not s['result'] and '자료' in s['clarification']['prompt']


def test_every_three_months_has_explicit_origin_and_fixed_quantity():
    changed,_=edit_request(plan(),'2027년 2월부터 매 3개월마다 보일러 2대 설치')
    expected=[None]+[0]*23
    for index in range(1,24,3):expected[index]=2
    assert changed['policies'][0]['orders']==expected
    with pytest.raises(ValueError,match='시작'):
        edit_request(plan(),'매 3개월마다 보일러 2대 설치')


def test_unsplit_conditions_never_apply_only_first_value(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.pathway_edits import try_edit
    text='2027년 3월 보일러 가동률 50% 하고 2027년 4월 버스 참여율 80%'
    with pytest.raises(ValueError,match='여러 변경'):
        edit_request(plan(),text)
    state=calculate(dict(messages=[],fields={},revision=0,result=None,history=[],question='합성 시험'),plan())
    monkeypatch.setattr(provider,'request_json',lambda *a,**kw:{'quotes':text.split(' 하고 ')})
    done=try_edit(state,text,use_llm=True,config=object())
    req=done['result']['document']['request']
    assert req['policies'][0]['duty'][2]==.5
    assert req['policies'][1]['participation'][3]==.8
    monkeypatch.setattr(provider,'request_json',lambda *a,**kw:pytest.fail('명확한 재확인에는 AI 호출 불필요'))
    assert try_edit(state,'3월 보일러 가동률 50%',use_llm=True,config=object())['clarification']
    assert try_edit(state,'평가기간 3년',use_llm=True,config=object())['clarification']['choices']


def test_month_range_is_not_just_the_last_month_and_uncertain_values_are_not_collapsed():
    r=plan()
    changed,_=edit_request(r,'매년 3~5월 보일러 가동률 50%')
    assert changed['policies'][0]['duty']==[.5 if i%12 in [2,3,4] else 1. for i in range(24)]
    for text in ['매년 11~2월 보일러 설치 중단','2027년 3월 보일러 참여율 50~80%',
                 '보일러 효과 지연 3~6개월','보일러 효과 지연 최소 6개월',
                 '2027년 3월 예산 100만~200만원','2027년 3월 보일러 2~5대 설치']:
        with pytest.raises(ValueError):edit_request(r,text)
