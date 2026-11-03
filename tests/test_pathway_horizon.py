from copy import deepcopy
import pytest

from pathway_support import request,policy
from clicomap.assistant.pathway_edits import edit_request
from clicomap.assistant.pathway_conversation import calculate,try_respond


def test_extension_requires_confirmation_and_repeats_all_monthly_contracts():
    r=request()
    r['budget_krw'][12]=200000
    p=r['policies'][0]
    p['orders'][13]=1
    p['monthly_activity']=[4]*24;p['activity_limit']=1000
    p['monthly_effects_kg']={c:{s:[v/12]*24 for s,v in es.items()} for c,es in p['effects_annual_kg'].items()}
    before=deepcopy(r)
    with pytest.raises(ValueError,match='追加|추가 기간'):
        edit_request(r,'평가기간을 3년으로 늘려줘')
    assert r==before
    changed,_=edit_request(r,'평가기간을 3년으로 늘려줘 추가 기간은 마지막 12개월 조건 반복')
    assert changed['months']==36 and changed['budget_krw'][24:]==r['budget_krw'][12:]
    assert changed['policies'][0]['orders'][25]==1
    assert changed['policies'][0]['monthly_effects_kg']['low']['NOx']==[5.]*36
    assert changed['provenance']['conversation_assumptions']


def test_shortening_preserves_target_and_observation_records():
    r=request(targets=[dict(month=23,species='NOx',minimum_kg=100,kind='cumulative')])
    with pytest.raises(ValueError,match='목표'):
        edit_request(r,'평가기간 1년')
    assert r['months']==24 and r['targets'][0]['month']==23
    r['targets']=[]
    changed,_=edit_request(r,'평가기간 1년')
    assert changed['months']==12 and len(changed['policies'][0]['capacity'])==12
    r['frozen_months']=13
    with pytest.raises(ValueError,match='확정된'):
        edit_request(r,'평가기간 1년')


def test_extension_conversation_choice_recalculates_and_cancel_keeps_plan():
    state=dict(messages=[],fields={},revision=0,result=None,history=[],question='합성 시험')
    s=calculate(state,request())
    pending=try_respond(s,'평가기간을 3년으로 늘려줘',{},today='2026-11-04')
    assert pending['clarification']['choices'] and not pending['result']
    done=try_respond(pending,'추가 기간은 마지막 12개월 조건 반복',{},today='2026-11-04')
    assert done['result']['document']['request']['months']==36
    assert any(i['label']=='대화에서 확인한 미래 가정' for i in done['result']['inputs'])
    assert 'pending_pathway_edit' not in done['fields']
    cancelled=try_respond(pending,'기간 변경 취소',{},today='2026-11-04')
    assert cancelled['result']['document']['request']['months']==24
