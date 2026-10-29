"""Draft regressions for vehicle intent; to run after implementation."""
import json
from pathlib import Path
import pytest
from clicomap.assistant.conversation import new_state,respond
from clicomap.assistant.conversation_parse import local,llm_patch
from clicomap.assistant.portfolio_parse import CONFIRM
from municipal_support import resources

def ask(s,text,r,**kw):return respond(s,text,r,today='2026-10-29',**kw)

@pytest.mark.parametrize('text',[
 '서울 강남구에서 공공시설 차량을 개선하는 데 1억원을 쓰면?',
 '울산 남구 보유 차량을 친환경화하고 싶어요.',
 '부산 사상구 관용차를 교체하면 비용과 효과가 어떻게 돼요?',
 '서울 강남구에서 차량 배출 저감에 5억원을 쓰려면?',
])
def test_ambiguous_vehicle_improvement_does_not_become_restriction(text):
 r=resources();s=ask(new_state(),text,r)
 assert s['fields'].get('policy')!='vehicle_restriction'
 assert 'vehicle_scope' in s['fields'].get('unmodeled_conditions','').split('|')
 assert not s['result']

def test_scope_recheck_persists_and_preserves_followup_period_and_budget():
 r=resources();s=ask(new_state(),'서울 강남구 공공시설 차량 개선에 예산 1억원을 쓸게요.',r)
 s=ask(s,'기간은 1년이야',r)
 assert s['fields']['years']==1 and s['fields']['budget_million']==100
 assert 'vehicle_scope' in s['fields'].get('unmodeled_conditions','').split('|') and not s['result']
 s=ask(s,CONFIRM,r)
 assert not s['result'] and 'vehicle_scope' in s['fields'].get('unmodeled_conditions','').split('|')
 s=ask(s,'차량 운행제한으로 검토해줘',r)
 assert 'vehicle_scope' not in s['fields'].get('unmodeled_conditions','').split('|')
 assert s['fields'].get('policy')=='vehicle_restriction' and s['fields']['budget_million']==100
 assert 'vehicle_scope' not in s['fields'].get('waived_conditions','').split('|')

def test_negated_restriction_is_never_reintroduced():
 r=resources();s=ask(new_state(),'서울 강남구에서 차량 통행을 줄이지 않고 1억원으로 미세먼지를 줄이고 싶어.',r)
 assert 'vehicle_restriction' in s['fields'].get('excluded_policies','').split('|')
 assert s['fields'].get('policy')!='vehicle_restriction'

def test_choosing_bus_device_preserves_prior_budget_region_and_period_across_routes():
 r=resources();s=ask(new_state(),'서울 강남구 공공시설 차량 개선에 예산 1억원을 쓰면 어떨까요?',r)
 s=ask(s,'기간은 1년이야',r)
 s=ask(s,'대형 경유버스에 PM·NOx 저감장치를 설치하는 걸 검토해줘',r)
 assert s['route']=='portfolio' and s['fields']['region']=='11680'
 assert s['fields']['budget_million']==100 and s['fields']['years']==1
 assert 'vehicle_scope' not in s['fields'].get('unmodeled_conditions','').split('|')
 assert 'ownership' in s['fields'].get('unmodeled_conditions','').split('|') and not s['result']

def test_explicit_other_vehicle_technology_is_not_restriction():
 r=resources();s=ask(new_state(),'서울 강남구에서 노후 차량을 조기폐차하고 싶어요.',r)
 assert s['fields'].get('policy')!='vehicle_restriction' and not s['result']
 assert s['fields'].get('execution_scope')=='outside_supported_menu'

def test_unspecified_vehicle_retrofit_does_not_select_a_different_policy():
 r=resources();s=ask(new_state(),'서울 강남구 시청 업무용 차량 10대를 배출가스 저감 설비로 개조한다면?',r)
 assert 'vehicle_scope' in s['fields'].get('unmodeled_conditions','').split('|')
 assert not s['result'] and s['fields'].get('policy')!='vehicle_restriction'

def test_public_vehicle_only_is_not_treated_as_unrestricted_fleet():
 r=resources();s=ask(new_state(),'서울 강남구에서 버스 배출저감장치를 지원할 때 공공 차량만 대상으로 해줘.',r)
 assert 'ownership' in s['fields'].get('unmodeled_conditions','').split('|') and not s['result']

def test_double_negative_traffic_reduction_is_not_treated_as_an_exclusion():
 r=resources();s=ask(new_state(),'서울 강남구에서 차량 통행을 줄이지 않으면 안 돼. 예산은 1억원이야.',r)
 assert 'vehicle_restriction' not in s['fields'].get('excluded_policies','').split('|')
 assert 'traffic_reduction_required' in s['fields'].get('unmodeled_conditions','').split('|') and not s['result']

def test_policy_proposals_need_local_grounding(monkeypatch):
 from clicomap.assistant import provider
 monkeypatch.setattr(provider,'request_json',lambda *a,**k:dict(route='comparison',updates=[dict(key='policy',value='vehicle_restriction',quote='차량')]))
 route,fields=llm_patch('차량 개선을 검토해줘',{},resources()['regions'],object())
 assert 'policy' not in fields
 s=ask(new_state(),'서울 강남구 차량 개선에 예산1억원을 쓰고 싶어',resources(),use_llm=True,config=object())
 assert s['fields'].get('policy')!='vehicle_restriction' and not s['result']

def test_year_specific_funds_remain_pending_until_cashflow_is_known():
 r=resources();s=ask(new_state(),'서울 강남구에서 1억원으로 공공시설 차량 개선을 하되 2027년에만 쓸 수 있는 돈이야.',r)
 assert 'annual_funds' in s['fields'].get('funding_pending','').split('|') and not s['result']
