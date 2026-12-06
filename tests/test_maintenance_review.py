"""Verify cohort transitions, selection bias boundaries, and minimum budget rules."""

import json

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.planning.maintenance_review import EQUAL_SHARE, KEEP_FIXED, MATCHED
from clicomap.reporting.calculation_record import build
from clicomap.reporting.conversation import exports
from clicomap.reporting.model_implementation import method_for
from clicomap.reporting.maintenance_review import summary_columns


REGIONS = [{'code':'47190','name':'경상북도 구미시'}]
INTRO = '경북 구미시입니다. 도금단지 방지시설 공동관리 사업에 소규모 공장 14곳이 참여합니다. '
LEGACY = INTRO+'공동 정비팀을 둘지, 업체별 자체 수리비를 보조할지 같은 기준으로 비교해주세요.'
DROP = INTRO+'네 곳이 중도 이탈하면 남은 사업장의 비용과 시설 정지일이 얼마나 바뀌나요?'
SAMPLE = INTRO+'점검표가 있는 날의 측정만 골랐을 때 어떤 편향이 생길까요?'
ACCESS = INTRO+'사업장 규모가 작아도 지원에서 밀리지 않는 예산 기준을 보고 싶어요.'
WHEN = '평가 기간 12개월, 시작 6개월 뒤에 빠져요.'
COST = '월 공동 정비 고정비 1,400만원/월, 공통 업체당 월 변동비 20만원/곳·월.'
SPLIT = '이탈 후에도 고정비는 그대로입니다. 활성 참여 업체끼리 균등하게 분담합니다.'
DOWN = '기준 업체당 월평균 설비 정지일 0.5일/곳·월, 이탈 후 업체당 월평균 설비 정지일 0.8일/곳·월.'
DAYS = 'NOx 점검표 있는 가동 업체·일 100곳·일, 점검표 없는 가동 업체·일 300곳·일.'
LIMITS = ('점검표 있는 날 평균 배출량 0.6kg/곳·일, 점검표 없는 날 평균 하한 0.9kg/곳·일, '
          '점검표 없는 날 평균 상한 1.5kg/곳·일.')
BUDGET = '적격 소규모 업체 수 10곳, 지원 가능 공공예산 4,500만원, 소규모 업체당 최소 보장액 500만원/곳.'


def ask(*texts,state=None,**options):
    for text in texts:
        state = respond(state,text,{'regions':REGIONS},today='2026-12-02',**options)
        assert state['route']=='maintenance_review'
        if state.get('result'):
            validate_result(json.loads(json.dumps(state['result'],ensure_ascii=False)))
    return state


def work(state):
    return state['result']['document']['work']


def test_when_four_sites_leave_cost_per_remaining_rises_and_total_cost_falls():
    awaiting = ask(DROP)
    assert awaiting['fields']['exits']==4 and awaiting['pending_recheck']['keys']==['months','completed']
    partial = ask(WHEN,COST,SPLIT,state=awaiting)
    assert partial['pending_recheck']['keys']==['down_before','down_after']
    assert 'downtime_difference' not in work(partial)
    ready = ask(DOWN,state=partial)
    w = work(ready)
    assert [w[key] for key in ('old_per_firm','new_per_firm','cost_difference')]==[14400000,16800000,2400000]
    assert [w[key] for key in ('old_program','new_program')]==[201600000,196800000]
    assert w['downtime_difference']==pytest.approx(1.8) and w['cohort_downtime_difference']==pytest.approx(18)
    assert ready['result']['document']['monthly'][6]['남은 업체의 부담 (원/곳)']==1600000
    applied,eq,outputs = summary_columns(ready['result'],build(ready['result']))
    assert [x.label for x in applied]==[x.label for x in eq]==[x.label for x in outputs]
    assert outputs[-1].expression=='1.8 일/곳'
    assert 'air.go.kr' in exports(ready['result'])['html']


def test_date_and_revised_contract_change_only_the_affected_part():
    ready = ask(DROP,WHEN,COST,SPLIT,DOWN)
    shifted = ask('8개월 뒤에 빠져요.',state=ready)
    assert shifted['fields']=={**ready['fields'],'completed':8}
    assert work(shifted)['cost_difference']==1600000 and work(shifted)['downtime_difference']==pytest.approx(1.2)
    contract = ask('이탈 후 월 공동 정비 고정비 1,000만원/월.',state=ready)
    assert not contract['fields'].get('keep_fixed')
    assert work(contract)['cost_difference']==0
    assert work(contract)['downtime_difference']==pytest.approx(1.8)
    extended = ask('평가 기간은 2년입니다.',state=ready)
    assert extended['fields']['months']==24 and work(extended)['downtime_difference']==pytest.approx(5.4)
    invalid = ask('중도 이탈 업체 수 14곳.',state=ready)
    assert invalid['result']==ready['result'] and '한 곳 이상' in invalid['clarification']['prompt']


def test_sampling_distinguishes_missing_group_bounds_from_a_matched_point():
    partial = ask(SAMPLE,DAYS,LIMITS)
    assert work(partial)['coverage']==25 and 'weighted_range' not in work(partial)
    bounded = ask(MATCHED,state=partial)
    assert work(bounded)['weighted_range']==pytest.approx([.825,1.275])
    assert work(bounded)['bias_range']==pytest.approx([-.675,-.225])
    assert '낮게' in bounded['result']['summary']
    observed = ask('점검표 없는 날 평균 배출량 1.2kg/곳·일.',state=bounded)
    assert 'unchecked_low' not in observed['fields']
    assert work(observed)['weighted']==pytest.approx(1.05) and work(observed)['bias']==pytest.approx(-.45)
    audit = ask('두 기록의 기간이 달라요.',state=observed)
    assert audit['pending_recheck']['keys']==['matched'] and 'weighted' not in work(audit)
    assert audit['fields']['unchecked_mean']==1.2
    assert method_for(observed['result'])=='maintenance_review_sampling'


def test_access_uses_eligible_count_reuses_prior_cap_and_detects_budget_cap_conflict():
    legacy = respond(None,LEGACY,{'regions':REGIONS})
    legacy = respond(legacy,'정비비 한도는 업체당 600만원입니다.',{'regions':REGIONS})
    validate_result(legacy['result'])
    start = ask('사업장 규모가 작아도 지원에서 밀리지 않게 최소 보장액을 두고 싶어요.',state=legacy)
    assert start['fields']['business_count']==14 and start['fields']['limit_krw']==6_000_000
    assert 'eligible' in start['pending_recheck']['keys']
    ready = ask(BUDGET,state=start)
    assert work(ready)==dict(reserve=50_000_000,shortfall=5_000_000,covered=9,cap_conflict=False)
    cap = ask('업체당 지원 한도 400만원/곳.',state=ready)
    assert work(cap)['covered']==0 and work(cap)['cap_conflict']
    new = ask(ACCESS,BUDGET)
    assert 'covered' not in work(new) and work(new)['affordable']==9 and new['pending_recheck']['keys']==['limit_krw']
    template = to_question(checklist(new,REGIONS),{'limit_krw':6_000_000})
    assert work(ask(template,state=new))['covered']==9
    assert '2024년' in exports(ready['result'])['html']
    reverse = ask('정비비 한도는 업체당 600만원입니다.',state=new)
    assert work(reverse)['covered']==9


def test_review_purpose_switch_preserves_other_confirmed_calculations():
    dropout = ask(DROP,WHEN,COST,SPLIT,DOWN)
    sampling = ask('이번에는 점검표가 있는 날만 볼 때의 편향을 검토해줘.',state=dropout)
    assert sampling['fields']['fixed']==dropout['fields']['fixed']
    back = ask('아까 이탈 비용을 다시 비교해줘.',state=sampling)
    assert work(back)==work(dropout)


def test_provider_only_approves_explicit_roles_and_rejection_keeps_legacy_ledger(monkeypatch):
    from clicomap.assistant import provider

    current = ask(DROP,WHEN,COST)

    def accept(_instructions,payload,_schema,**_kwargs):
        assert set(row['key'] for row in payload['source_inputs'])=={'keep_fixed','equal_share'}
        assert all(row['quote'] in SPLIT for row in payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',accept)
    verified = ask(SPLIT,state=current,use_llm=True,config=object())
    assert verified['extraction']['interpreter']=='compatible_llm'
    assert verified['extraction']['applied_fields']=={'keep_fixed':True,'equal_share':True}

    def reject(*_args,**_kwargs):
        return {'input_ids':[]}

    monkeypatch.setattr(provider,'request_json',reject)
    withheld = ask(DOWN,state=verified,use_llm=True,config=object())
    assert withheld['fields']==verified['fields'] and withheld['result']==verified['result']
