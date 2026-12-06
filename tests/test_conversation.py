from copy import deepcopy
import json

import pandas as pd
import pytest

from clicomap.assistant.conversation import new_state,respond,exports
from clicomap.assistant.conversation_parse import local
from clicomap.planning.documents import fingerprint

TODAY='2026-10-27'


@pytest.fixture
def resources():
    from clicomap.data_access.indoor_schedule import load_indoor_schedule
    from clicomap.data_access.voc import load_voc
    from clicomap.data_access.shore_power import load_shore_power
    return dict(regions=[dict(code='31140',name='울산광역시 남구'),dict(code='11680',name='서울특별시 강남구'),dict(code='22100',name='다른시 남구')],
        capss=pd.DataFrame([dict(sgg_code='31140',year=2023,sector=s,nox_tpy=v) for s,v in [('도로이동오염원',365.),('에너지산업 연소',100.),('제조업 연소',200.),('생산공정',65.)]]),
        versions={'fixture':'synthetic'},indoor=load_indoor_schedule(),voc=load_voc(),shore=load_shore_power())


def ask(state,text,r,**kwargs):return respond(state,text,r,today=TODAY,**kwargs)


def comparative(r):
    state=ask(new_state(),'울산 남구에서 예산 2천만원으로 이틀 동안 차량 운행제한과 사업장 가동조정을 비교해줘',r)
    assert state['result'] is None and state['clarification']
    return ask(state,'설명용 목표·비용 가정 사용',r)


def test_multi_turn_automatic_result_budget_tradeoff_history_and_exports(resources):
    original=new_state();s=comparative(resources)
    assert not original['messages']
    result=s['result'];assert result and result['document']['best_ids']==['vehicle_restriction']
    candidate=result['document']['candidates'][0]
    assert candidate['reduction_tonnes']==pytest.approx(.2)
    assert result['document']['candidates'][1]['budget_status']=='fail'
    changed=ask(s,'예산 5천만원',resources)
    assert changed['result']['document']['best_ids']==['industrial_operation']
    assert changed['history'][0]['result']==result
    out=exports(changed['result'])
    assert json.loads(out['json'])==changed['result'] and '사용한 조건과 근거' in out['html']
    assert b'api_key' not in out['csv'] and '설명용' in out['html']


@pytest.mark.parametrize('text',['울산 남구에서 차량 규제 -3일','울산 남구에서 차량 배출을 150% 감소','울산 남구 차량규제 예산 -5천만원','차량 규제 2026-02-30부터 이틀'])
def test_bad_inputs_ask_without_clamping_or_stale_result(resources,text):
    old=comparative(resources);s=ask(old,text,resources)
    assert s['result'] is None and s['clarification']
    assert len(s['history'])==1


def test_ambiguous_region_not_guessed_and_scope_switch_clears_old_cost(resources):
    s=ask(new_state(),'남구에서 차량 통행을 이틀 규제하면?',resources)
    assert 'region' not in s['fields'] and '지역' in s['clarification']['prompt']
    s=ask(comparative(resources),'새 질문 실내 50m2 높이 3m 공기청정 효과는?',resources)
    assert s['route']=='indoor' and 'budget_million' not in s['fields'] and not s['result']
    assert '시작 실내' in s['clarification']['prompt']
    assert s['fields']['volume_m3']==150.


def test_complete_indoor_derives_geometry_and_uses_real_balance(resources):
    s=ask(new_state(),'실내 50m2 높이 3m 초기 농도 35 외기 농도 35, 4시간 기준 CADR 0 대안 CADR 300 환기율 0.5 통과율 1 침착 0.1 발생량 0',resources)
    result=s['result'];assert result
    req=result['document']['request'];assert req['volume_m3']==150 and req['initial_ug_m3']==35
    assert req['segments'][0]['policy_cadr_m3h']==300
    assert result['document']['result']['policy_mean_ug_m3']<result['document']['result']['base_mean_ug_m3']
    assert result['metrics'][3]['value'] is None
    assert any('산술 유도' in i['basis'] for i in result['inputs'])
    assert exports(result)


def test_voc_partial_contains_real_derived_amount_without_air_assumption(resources):
    s=ask(new_state(),'VOC 용제 사용량 100L 기존 함유량 300g/L 대안 함유량 100g/L',resources)
    assert s['result']
    x=s['result']['document']['result']
    assert x['base_contained_voc_kg']==30 and x['policy_contained_voc_kg']==10
    assert x['conditional_air_voc_change_kg'] is None and '30kg' in s['result']['summary']
    s=ask(s,'양쪽 공기배출분율 50%',resources)
    assert s['result']['document']['result']['conditional_air_voc_change_kg']==10


def test_public_record_lookup_and_new_derived_unit_price(resources):
    s=ask(new_state(),'나라호 2023년 육상전력 사용량과 전력당 요금은?',resources)
    assert s['result'] and s['result']['kind']=='shore'
    m=s['result']['metrics'];assert m[2]['value']==pytest.approx(m[1]['value']/m[0]['value'])
    assert '일반 요금제' in m[2]['basis']
    assert exports(s['result'])
    s=ask(new_state(),'부산항 2023년 육상전력 전환 편익은?',resources)
    assert s['result'] is None and '자동 전용' in s['clarification']['prompt']


def test_future_inventory_horizon_clarifies_instead_of_silent_past_date(resources):
    r=deepcopy(resources);r['capss'].year=2020
    s=ask(new_state(),'울산 남구에서 향후 3년 전기차 전환 경제성',r)
    assert not s['result'] and '2021~2025' in s['clarification']['prompt']


def test_editor_actions_are_actual_clarification_not_repeated_old_calculation(resources):
    s=ask(comparative(resources),'예산을 바꾸고 싶어요',resources)
    assert s['result'] is None and '얼마' in s['clarification']['prompt']


def test_mock_ai_can_extract_known_new_field_but_cannot_invent_cost(resources,monkeypatch):
    from clicomap.assistant import provider
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:dict(route='indoor',updates=[
        dict(key='area_m2',value=50.,quote='바닥 50m2'),dict(key='investment',value=900.,quote='바닥 50m2')]))
    s=ask(new_state(),'교실 바닥 50m2 높이 3m',resources,use_llm=True,config=object())
    assert s['interpreter']=='compatible_llm' and s['fields']['area_m2']==50
    assert 'investment' not in s['fields']
    monkeypatch.setattr(provider,'request_json',lambda *a,**k:(_ for _ in ()).throw(ValueError('no server')))
    s=ask(new_state(),'나라호 2023년 공개 기록 보기',resources,use_llm=True,config=object())
    assert s['result'] and '로컬' in s['messages'][-1]['content']


def test_exports_reject_mutated_metric_even_if_resealed(resources):
    result=comparative(resources)['result'];bad=deepcopy(result)
    bad['metrics'][0]['value']=999999;bad.pop('seal');bad['seal']=fingerprint(bad)
    with pytest.raises(ValueError):exports(bad)
    restored=json.loads(json.dumps(result,ensure_ascii=False,sort_keys=True))
    assert exports(restored)==exports(result)


@pytest.mark.parametrize('text',['서울로 바꿔줘','뉴욕에서 차량 운행제한을 하면?'])
def test_unresolved_location_never_keeps_old_area_as_new_target(resources,text):
    s=ask(comparative(resources),text,resources)
    assert s['result'] is None and '시군구' in s['clarification']['prompt']
    assert 'region' not in s['fields']
    s=ask(s,'울산 남구',resources)
    assert s['result'] and s['result']['document']['request']['days']==2


def test_bounded_history_and_unknown_domain_are_honest(resources):
    s=comparative(resources)
    for _ in range(12):s=ask(s,'예산 5천만원',resources)
    assert len(s['history'])==10
    s=ask(s,'새 질문 화성에 나무를 심으면 행복해질까?',resources)
    assert s['result'] is None and s['clarification']


def test_explicit_correction_overrides_previously_selected_illustrative_defaults(resources):
    s=ask(comparative(resources),'도로 NOx 순감축 목표를 30%로 바꿔줘',resources)
    assert s['result']['document']['candidates'][0]['reduction_tonnes']==pytest.approx(.6)


def test_ambiguous_cost_target_is_asked_then_applied_to_named_candidate(resources):
    s=ask(comparative(resources),'초기비 3백만원으로 바꿔줘',resources)
    assert s['result'] is None and '어느 후보' in s['clarification']['prompt']
    s=ask(s,'사업장 후보 비용에 적용',resources)
    rows=s['result']['document']['request']['candidates']
    assert rows[0]['investment']==5. and rows[1]['investment']==3.


def test_unrelated_followup_never_replays_policy_result(resources):
    previous=comparative(resources)
    s=ask(previous,'내일 날씨는 어때?',resources)
    assert s['result']==previous['result'] and s['fields']==previous['fields']
    assert s['result_revision']==previous['revision'] and s['revision']>previous['revision']
    assert s['view_request']=='대화' and '범위 밖' in s['messages'][-1]['content']


@pytest.mark.parametrize('text',['가격연도 2022 할인율 5%','가격 기준연도 2022 할인율 5%'])
def test_explicit_price_and_discount_are_not_replaced_by_defaults(resources,text):
    s=ask(comparative(resources),text,resources)
    assert s['result']['document']['request']['price_year']==2022
    assert s['result']['document']['request']['discount_pct']==5.
