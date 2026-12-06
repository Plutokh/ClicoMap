import json
from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.assistant.shared_asset_intake import starts
from clicomap.reporting.calculation_record import build as record
from clicomap.reporting.conversation import exports
from clicomap.reporting.shared_asset import COMPARE, COST, SOURCE


REGIONS={'regions':[{'code':'41171','name':'경기도 안양시 만안구'},
                    {'code':'41173','name':'경기도 안양시 동안구'},{'code':'41410','name':'경기도 군포시'}]}
PREFIX='경기 안양시입니다. 군포시와 공동으로 대기질 개선 장비를 운영합니다. '
OPEN=PREFIX+'운행비를 안양이 더 내지만 감축이 군포에 나타날 때 어떻게 평가하나요?'
HALF='공통 비용은 참여 도시가 절반씩 부담합니다.'
DEPOT=PREFIX+'차고지 위치를 바꾸면 통행 배출과 수혜 지역이 어떻게 변하나요?'
PUBLIC=PREFIX+'관할 밖 이동 기록까지 공개자료로 맞출 수 있나요?'
TABLE=PREFIX+'도시별 비용과 사업 전체 비용을 표로 보여주세요.'
PERIOD='노면청소차입니다. 운영 10일.'
COSTS=('공동비 40만원/일, 안양시 직접비 60만원/일, 군포시 직접비 20만원/일. '
       '공차 이동비는 별도. 공차 이동 단가 1000원/km. 공차 이동비는 차고지 소재 도시가 부담.')
WORK=('안양시 청소거리 30km/일, 군포시 청소거리 50km/일. 안양시 PM10 회피 0.05kg/km, 군포시 PM10 회피 0.05kg/km. '
      '작업 중 PM10 배출계수 1g/km, 공차 PM10 배출계수 1g/km.')
CURRENT='현재 차고지 안양시: 안양시 공차 왕복 20km/일, 군포시 공차 왕복 12km/일, 관할 밖 공차 왕복 5km/일.'
ALT='이전안 차고지 군포시: 안양시 공차 왕복 10km/일, 군포시 공차 왕복 6km/일, 관할 밖 공차 왕복 2km/일.'
SHARE='안양시 분담률을 70%로 바꿔주세요.'
BASE=(OPEN,HALF,PERIOD,COSTS,WORK,CURRENT,DEPOT,ALT)


def send(state,text,**opts):
    return respond(state,text,REGIONS,today='2026-11-18',**opts)


def run(*messages,**opts):
    state=None
    for text in messages:
        state=send(state,text,**opts)
    return state


def cases(state):
    return state['result']['document']['work']['cases']


@pytest.mark.parametrize(('question','expected'),[
    (OPEN,'도시별 부담'), (DEPOT,'주민 농도 변화'), (PUBLIC,'비식별 운행일지'), (TABLE,'하루 비용'),
])
def test_corpus_keeps_anyang_as_full_city(question,expected):
    state=send(None,question)
    assert state['route']=='shared_asset'
    assert state['fields']['area_a']['code']=='city:경기도 안양시'
    assert state['fields']['area_b']['code']=='41410'
    assert expected in state['messages'][-1]['content']


def test_farm_equipment_conversations_stay_in_their_own_domain():
    assert not starts('상주시 공동 장비 대여기록과 농지 사용 기록이 다릅니다.')
    assert not starts('평창군에서 비료 살포 장비 공동 구매 시 암모니아 효과를 알려주세요.')


def test_depot_cost_and_emissions_are_two_different_ledgers():
    state=run(*BASE)
    work=cases(state)
    original,changed=work['current'],work['alternative']
    assert original['travel_km_total']==37 and changed['travel_km_total']==18
    assert original['travel_emissions']==pytest.approx(.37) and changed['travel_emissions']==pytest.approx(.18)
    assert original['net']==pytest.approx(38.83) and changed['net']==pytest.approx(39.02)
    assert original['area']['outside']['net']==pytest.approx(-.05)
    assert changed['area']['outside']['net']==pytest.approx(-.02)
    assert original['cost']['by_city']=={'a':8_370_000.0,'b':4_000_000.0}
    assert changed['cost']['by_city']=={'a':8_000_000.0,'b':4_180_000.0}
    assert original['cost']['total']==12_370_000 and changed['cost']['total']==12_180_000
    for option in work.values():
        assert sum(option['cost']['by_city'].values())==option['cost']['total']
        assert sum(row['net'] for row in option['area'].values())==pytest.approx(option['net'])
    equations=[row.expression for row in record(state['result'])[1]]
    assert '(10 + 6 + 2) × 1 × 10 ÷ 1,000 = 0.18 kg' in equations
    assert '(30 × 0.05 + 50 × 0.05) × 10 = 40 kg' in equations
    assert '(30 + 50) × 1 × 10 ÷ 1,000 = 0.8 kg' in equations
    assert '40 − 0.8 − 0.18 = 39.02 kg' in equations
    assert '(400,000 + 600,000 + 200,000) × 10 + 180,000 = 12,180,000 원' in equations


def test_incomplete_outside_never_becomes_zero_by_default():
    state=run(*BASE[:-1],ALT.replace(', 관할 밖 공차 왕복 2km/일',''))
    proposed=cases(state)['alternative']
    assert proposed['net'] is None and proposed['cost']['total'] is None
    assert proposed['participating_net']==pytest.approx(39.04)
    assert '관할 밖' in state['clarification']['prompt']
    fixed=send(state,'이전안: 관할 밖 공차 왕복 0km/일.')
    assert cases(fixed)['alternative']['net']==pytest.approx(39.04)
    assert cases(fixed)['alternative']['travel_km_total']==16


def test_cost_only_can_be_used_before_emission_data_and_keep_missing_bearer():
    partial=run(OPEN,'운영 10일.',COSTS.split('. 공차')[0]+'.')
    current=cases(partial)['current']
    assert current['cost']['local_base']==12_000_000 and current['cost']['total'] is None
    included=send(partial,'공차 이동비는 기존 비용에 포함돼 있어요.')
    assert cases(included)['current']['cost']['total']==12_000_000
    assert cases(included)['current']['cost']['by_city']=={'a':None,'b':None}
    completed=send(included,HALF)
    assert cases(completed)['current']['cost']['by_city']=={'a':8_000_000,'b':4_000_000}
    assert cases(completed)['current']['net'] is None


def test_cost_followups_change_incidence_not_mass_and_preserve_travel_ledger():
    state=run(*BASE,TABLE,SHARE)
    selected=cases(state)['alternative']
    assert selected['cost']['by_city']=={'a':8_800_000.0,'b':3_380_000.0}
    assert selected['net']==pytest.approx(39.02)
    assert '12,180,000원' in state['messages'][-1]['content']
    shared=send(state,'공차 이동비는 공동비로 분담합니다.')
    assert cases(shared)['alternative']['cost']['by_city']=={'a':8_926_000.0,'b':3_254_000.0}
    changed=send(shared,'공차 이동비는 기존 비용에 포함돼 있어요.')
    assert cases(changed)['alternative']['cost']['total']==12_000_000
    assert cases(changed)['alternative']['travel_emissions']==pytest.approx(.18)


def test_public_evidence_is_not_a_distance_default_and_download_is_replayable():
    empty=send(None,PUBLIC)
    evidence=empty['result']
    assert len(evidence['tables'][SOURCE])==3
    assert not empty['clarification'] and cases(empty)['current']['travel_km_total'] is None
    assert all(row['사업 운영 지출(원)'] is None for row in evidence['tables'][COST])
    assert '5개 구간' in record(evidence)[1][0].expression
    result=run(*BASE,PUBLIC)['result']
    assert exports(result)['csv'].decode('utf-8-sig').find(COMPARE)>=0
    validate_result(json.loads(exports(result)['json']))
    tamper=deepcopy(result)
    tamper['tables'][COMPARE][1]['PM10 순감축(kg)']=77.0
    with pytest.raises(ValueError,match='재현'):
        validate_result(tamper)


def test_provider_accepts_only_the_quoted_fields(monkeypatch):
    drop=False

    def verification(prompt,data,schema,**opts):
        inputs=data['source_inputs']
        assert all(row['quote'] in data['question'] for row in inputs)
        return dict(input_ids=[row['id'] for row in (inputs[:-1] if drop else inputs)])

    monkeypatch.setattr(provider,'request_json',verification)
    cfg=provider.Connection('https://api.groq.com/openai/v1','mock','key')
    opts=dict(use_llm=True,config=cfg)
    state=run(*BASE,**opts)
    assert applied_ai_inputs(state)==6
    drop=True
    rejected=send(state,SHARE,**opts)
    assert rejected['extraction']['interpreter']=='llm_rejected' and rejected['fields']==state['fields']
