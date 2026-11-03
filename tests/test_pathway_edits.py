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


@pytest.mark.parametrize('text',['3월 보일러 설치 중단','2029년 1월 보일러 설치 중단','2027년 3월 가동률 50%',
    '매년 1·3월 예산 1억원','2027년 3월 보일러 가동률 120%','2027년 3월 예산 -1억원','2027년 3월 보일러 가동률 -5%'])
def test_ambiguity_never_mutates_current_plan(text):
    original=plan();before=deepcopy(original)
    with pytest.raises(ValueError):edit_request(original,text)
    assert original==before


def test_conversation_reconfirmation_and_history():
    r=plan()
    state=dict(messages=[],fields={},revision=0,result=None,history=[],question='합성 시험')
    state=calculate(state,r)
    old=deepcopy(state['result'])
    s=try_respond(state,'3월 보일러 설치 중단',{},today='2026-11-03')
    assert not s['result'] and '어느 해' in s['clarification']['prompt']
    assert s['fields']['pathway_request']==r
    s=try_respond(s,'매년',{},today='2026-11-03')
    assert s['result'] and s['result']['document']['request']['policies'][0]['capacity'][2]==0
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
