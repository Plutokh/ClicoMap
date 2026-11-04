from copy import deepcopy
import json

import pytest

from pathway_support import request,policy
from clicomap.assistant.conversation import respond,exports
from clicomap.assistant.pathway_conversation import calculate
from clicomap.assistant.pathway_edits import edit_request
from clicomap.assistant.pathway_cohorts import ScopeRequired
from clicomap.assistant.conversation_models import validate_result


def plan():
    r=request()
    r['policies']=[policy(id='bus',name='버스',existing=[dict(quantity=2,age_months=0,activity_used=0.)]),policy(id='boiler',name='보일러',pool='other')]
    return r


def state():
    return calculate(dict(messages=[],fields={},revision=0,result=None,history=[],question='합성 대화 시험'),plan())


def test_ambiguous_lag_reasks_then_explicit_new_only_calculates_and_exports():
    original=state();before=deepcopy(original)
    hold=respond(original,'버스 효과지연6개월',{},use_llm=False)
    assert hold['result'] is None
    assert '신규 설치분만' in hold['clarification']['choices']
    assert hold['fields']['pathway_request']==plan()
    done=respond(hold,'신규 설치분만',{},use_llm=False)
    out=done['result'];validate_result(out)
    assert out['document']['schema']==5
    req=out['document']['request'];assert req['policies']==plan()['policies']
    assert req['cohort_response'][0]['lag_months']==6
    assert req['cohort_response'][0]['from_month']==0
    assert out['tables']['발주 시점별 효과 조건'][0]['적용']=='기존 설치분'
    assert out['tables']['발주 시점별 효과 조건'][0]['효과지연개월']==0
    assert json.loads(exports(out)['json'])==out
    assert '신규 발주분' in exports(out)['html']
    assert original==before
    assert done['history'][-1]['result']==original['result']


def test_new_regimes_keep_other_fields_and_propagate_changed_field_to_later_regimes():
    r,_=edit_request(plan(),'2028년1월부터 버스 신규 설치분 효과지연6개월')
    r,_=edit_request(r,'2028년3월부터 버스 신규 설치분 상승 시간상수2개월')
    r,_=edit_request(r,'2028년2월부터 버스 신규 설치분 효과지연3개월')
    ps=r['cohort_response']
    assert [(p['from_month'],p['lag_months'],p['ramp_months']) for p in ps]==[(12,6,0.),(13,3,0.),(14,3,2.)]
    assert r['policies'][0]['lag_months']==0
    assert r['policies'][1]==plan()['policies'][1]


def test_other_edits_and_fiscal_upgrade_preserve_response_profiles():
    from clicomap.assistant.pathway_fiscal import apply as fiscal
    r,_=edit_request(plan(),'버스 신규 설치분 효과지연6개월')
    changed,_=edit_request(r,'2028년1월 예산2억원; 매년6~8월 보일러 가동률0%')
    assert changed['cohort_response']==r['cohort_response']
    assert changed['budget_krw'][12]==200_000_000
    assert changed['policies'][1]['duty'][5:8]==[0.,0.,0.]
    upgraded=fiscal(changed,[dict(field='policy_cap',policy='bus',period=dict(kind='all'),amount=100_000,quote='전체 기간 버스 지출 상한10만원')])
    assert upgraded['schema']==5 and upgraded['base_schema']==2
    assert upgraded['cohort_response']==r['cohort_response']
    done=calculate(state(),upgraded);validate_result(done['result'])
    assert '정책별 지출 상한' in done['result']['tables']


@pytest.mark.parametrize('text',['버스 신규 설치분 효과지연-1개월','버스 신규 설치분 효과지연3.5개월','버스 신규 설치분 효과지연3~6개월',
    '2027년1월 버스 신규 설치분 효과지연6개월','버스 기존 장치도 신규 설치분과 함께 효과지연6개월',
    '버스 신규 설치분 효과지연6개월 참여율50%','매년1월 버스 신규 설치분 효과지연6개월'])
def test_invalid_or_unsplit_scopes_do_not_change_the_saved_plan(text):
    r=plan();before=deepcopy(r)
    with pytest.raises(ValueError):edit_request(r,text)
    assert r==before


def test_frozen_orders_require_new_scope_and_never_change_history():
    r=plan();r['frozen_months']=2
    for p in r['policies']:p['orders'][:2]=[1,0]
    with pytest.raises(ScopeRequired):edit_request(r,'버스 효과지연6개월')
    with pytest.raises(ValueError,match='과거'):edit_request(r,'2027년1월부터 버스 신규 설치분 효과지연6개월')
    changed,_=edit_request(r,'버스 신규 설치분 효과지연6개월')
    assert changed['cohort_response'][0]['from_month']==2
    assert changed['policies']==r['policies']


def test_sensitivity_changes_all_declared_lags_without_mutating_main_plan():
    from clicomap.planning.pathway_comparison import requests
    r,_=edit_request(plan(),'버스 신규 설치분 효과지연6개월');before=deepcopy(r)
    zero=requests(r,['zero_lag'])[0]['request']
    assert zero['cohort_response'][0]['lag_months']==0 and r==before


def test_llm_clause_helper_cannot_drop_existing_asset_scope(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.pathway_edits import llm_clauses
    text='기존과 신규 설치분 버스 효과지연6개월 하고2028년1월 보일러 가동률50%'
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:{'quotes':['신규 설치분 버스 효과지연6개월','2028년1월 보일러 가동률50%']})
    with pytest.raises(ValueError,match='빠뜨렸습니다'):llm_clauses(text,plan(),object())


@pytest.mark.parametrize('explicit',[False,True])
def test_first_question_preserves_new_scope_and_date_with_existing_assets(explicit):
    from calendar_support import resources
    from clicomap.assistant.pathway_edits import PUBLIC
    data=resources()
    question='서울 강남구에서2027년1월부터2년간 버스와 보일러를 첫해10억원, 둘째해20억원으로 단계적으로 지원해줘. 기존 버스 장치2대, 준공 후1개월, 기사용 주행량0km. '
    question+=('2028년1월부터 버스 신규 설치분 효과지연6개월.' if explicit else '버스 효과지연6개월.')
    s=respond(None,question,data,use_llm=False);s=respond(s,PUBLIC,data,use_llm=False)
    if not explicit:
        assert not s['result'] and '신규 설치분만' in s['clarification']['choices']
        s=respond(s,'신규 설치분만',data,use_llm=False)
    assert s['result'],s['clarification']
    r=s['result']['document']['request'];assert r['schema']==5
    assert r['cohort_response'][0]['from_month']==(12 if explicit else 0)
    assert r['policies'][0]['lag_months']==0
    assert r['policies'][0]['existing'][0]['quantity']==2


def test_complete_correction_replaces_rejected_negative_and_cancel_keeps_last_profile():
    s=respond(state(),'버스 신규 설치분 효과지연-1개월',{},use_llm=False)
    assert not s['result']
    s=respond(s,'버스 신규 설치분 효과지연6개월',{},use_llm=False)
    assert s['result'],s['clarification']
    valid=deepcopy(s['result'])
    s=respond(s,'버스 신규 설치분 효과지연3~6개월',{},use_llm=False)
    assert not s['result']
    s=respond(s,'변경 취소',{},use_llm=False)
    assert s['result']==valid
