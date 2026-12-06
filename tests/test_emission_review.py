from copy import deepcopy

import pandas as pd
import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.conversation_parse import local
from clicomap.assistant.interpretation import create as trace, validate as validate_trace
from clicomap.reporting.emission_review import columns, rows, scope_for
from clicomap.scenarios.regional import POLICY_SECTORS


QUESTION = ('서울 강남구에서 차량 운행제한을 2027-01-04부터 2일 동안 하고 NOx 순감축률은 10%로 가정해 계산해줘.')
WHY = '서울 강남구 계산에서 같은 비용인데 질소산화물이 줄고 초미세먼지 결과는 왜 비어 있죠?'
REGIONS = [{'code':'11680','name':'서울특별시 강남구'}, {'code':'26350','name':'부산광역시 해운대구'}]


@pytest.fixture
def resources():
    sectors = set(POLICY_SECTORS['vehicle_restriction']) | set(POLICY_SECTORS['industrial_control'])
    return dict(regions=REGIONS, versions={'edition': 'frozen example'},
                capss=pd.DataFrame([dict(sgg_code='11680',year=2023,sector=sector,nox_tpy=365,
                                         pm25_tpy=3.65,sox_tpy=0) for sector in sorted(sectors)]))


def ask(text, resources, state=None, **options):
    return respond(state,text,resources,today='2026-11-21',**options)


def findings(state):
    result = state['result']
    scope = scope_for(state,result)
    return {row['pollutant']:row for row in rows(result,scope)}


def test_read_then_edit_uses_current_record_and_archives_it_once(resources):
    initial = ask(QUESTION,resources)
    read = ask(WHY,resources,initial)
    assert read['result']==initial['result'] and read['fields']==initial['fields']
    assert read['history']==[] and read['result_revision']==initial['revision']
    found = findings(read)
    assert found['NOx']['reduction_tonnes']==pytest.approx(.2)
    assert found['PM2.5']['reduction_tonnes'] is None and found['PM2.5']['period_tonnes']==pytest.approx(.02)
    assert '연중 균등 환산' in read['messages'][-1]['content']
    active = scope_for(read,read['result'])
    proof = columns(read['result'],active)
    assert any('3.65 × (2/365) ≈ 0.02 t' in row.expression for row in proof[1])
    assert any('대기화학' in row.expression for row in proof[2])
    updated_resources = deepcopy(resources)
    updated_resources['capss']['pm25_tpy'] = 100
    edit = ask('PM2.5 직접 배출 순감축률을 20%로 넣어줘.',updated_resources,read)
    validate_result(edit['result'])
    audit = trace(edit['result'],edit['extraction'])
    assert validate_trace(audit,edit['result'])==audit and len(audit['steps'])==2
    first, second = (item['result']['document'] for item in (initial,edit))
    for key in ('baseline','versions','stages'):
        assert first[key]==second[key]
    for key in ('start','days','budget_million','price_year','primary_pollutant'):
        assert first['request'][key]==second['request'][key]
    assert [r['result'] for r in edit['history']]==[initial['result']]
    assert findings(edit)['PM2.5']['reduction_tonnes']==pytest.approx(.004)
    assert findings(edit)['NOx']['reduction_tonnes']==pytest.approx(.2)
    assert second['ambient_concentration'] is None


def test_only_one_missing_pair_can_receive_an_unlabeled_percentage(resources):
    first = ask(QUESTION,resources)
    read = ask(WHY,resources,first)
    edit = ask('20%로',resources,read)
    assert edit['fields']['vehicle_pm25_pct']==20
    ambiguous = ask('PM2.5랑 SOx 직접 배출 결과는 왜 비어 있죠?',resources,first)
    rejected = ask('20%로',resources,ambiguous)
    assert rejected['result']==first['result']
    assert '어느 후보의 어느 물질' in rejected['messages'][-1]['content']
    different_region = ask(WHY.replace('서울 강남구','부산 해운대구'),resources,first)
    assert different_region['result']==first['result']
    assert '요청하신 지역' in different_region['messages'][-1]['content']


def test_zero_inventory_and_absent_inventory_are_distinct(resources):
    first = ask(QUESTION,resources)
    read = ask('SOx랑 PM10 직접 배출 감축은 왜 비어 있죠?',resources,first)
    found = findings(read)
    assert found['SOx']['inventory_tpy']==0 and found['SOx']['period_tonnes']==0
    assert found['SOx']['reduction_tonnes'] is None
    assert found['PM10']['inventory_tpy'] is None and '공표 배출 소계' in found['PM10']['reason']
    zero = ask('SOx 직접 배출 순감축률 20% 적용해줘.',resources,read)
    assert findings(zero)['SOx']['reduction_tonnes']==0
    pending = ask('PM10 직접 배출 순감축률 20% 적용해줘.',resources,zero)
    assert pending['result']==zero['result']
    assert '공표 배출 소계' in pending['messages'][-1]['content']


def test_multiple_policies_keep_separate_effects_and_costs(resources):
    question = ('서울 강남구 2027-01-04부터 이틀 동안 차량 운행제한과 사업장 가동조정을 비교해줘. '
                '차량 NOx 10%; 산업 NOx 15%.')
    initial = ask(question,resources)
    read = ask('PM2.5 직접 배출 감축량은 왜 비어 있나요?',resources,initial)
    scope = scope_for(read,read['result'])
    assert len(scope['ids'])==2
    bare = ask('20%로',resources,read)
    assert bare['result']==read['result'] and '어느 후보' in bare['messages'][-1]['content']
    edited = ask('사업장 가동조정에 PM2.5 직접 배출 순감축률 20%를 적용해줘.',resources,bare)
    before, after = (r['result']['document']['candidates'] for r in (initial,edited))
    assert before[0]==after[0]
    assert after[1]['reductions']['PM2.5']>0
    assert after[1]['reductions']['NOx']==before[1]['reductions']['NOx']


def test_concentration_request_and_ambiguous_ranges_keep_the_previous_result(resources):
    initial = ask(QUESTION,resources)
    read = ask('지역 농도는 왜 안 나오나요?',resources,initial)
    assert read['result']==initial['result']
    assert scope_for(read,read['result'])['endpoint']=='concentration'
    for question in ('PM2.5 농도 20%로 넣어줘.','PM2.5 직접 배출 순감축률 20%에서 30%로 바꿔줘.'):
        changed = ask(question,resources,read)
        assert changed['result']==initial['result']
    standalone = ask(WHY,resources)
    assert standalone['result'] is None and '분석 기록을 열어' in standalone['messages'][-1]['content']


def test_different_calendar_years_use_their_own_day_counts(resources):
    first = ask(QUESTION.replace('2027-01-04','2027-12-31'),resources)
    read = ask(WHY,resources,first)
    entry = findings(read)['PM2.5']
    assert entry['day_fraction']=='1/365 + 1/366'
    assert entry['period_tonnes']==pytest.approx(3.65*(1/365+1/366))


def test_explicit_increase_keeps_its_sign_and_preserves_the_other_pollutant(resources):
    initial = ask(QUESTION,resources)
    read = ask(WHY,resources,initial)
    changed = ask('PM2.5 직접 배출 증가율 5%로 계산해줘.',resources,read)
    assert findings(changed)['PM2.5']['reduction_tonnes']==pytest.approx(-.001)
    assert findings(changed)['NOx']['reduction_tonnes']==pytest.approx(.2)
    assert '직접 증가율 5%' in changed['messages'][-1]['content']


def test_explicit_secondary_species_does_not_change_generic_or_primary_rate():
    _, fields, issues = local('차량 NOx 10%; 차량 PM2.5 직접 배출 순감축률은 20%', REGIONS)
    assert not issues and fields['vehicle_nox_pct']==10 and fields['vehicle_pm25_pct']==20
    _, fields, _ = local('PM2.5 직접 배출 순감축률은 20%',REGIONS)
    assert fields['pm25_pct']==20
    assert not {'reduction_pct','nox_pct','industrial_reduction_pct'} & fields.keys()
    _, fields, _ = local('SOx 직접 배출 감소율 17%를 적용해줘.',REGIONS)
    assert fields['sox_pct']==17 and 'reduction_pct' not in fields


def test_provider_outage_withholds_explicit_edit(resources, monkeypatch):
    initial = ask(QUESTION,resources)
    read = ask(WHY,resources,initial)

    def fail(*args,**kwargs):
        raise provider.ProviderError('timeout')

    monkeypatch.setattr(provider,'request_json',fail)
    changed = ask('PM2.5 직접 배출 순감축률 20% 적용해줘.',resources,read,use_llm=True,config=object())
    assert changed['result']==initial['result'] and changed['history']==[]
    assert changed['extraction']['interpreter']=='llm_rejected'
    assert 'vehicle_pm25_pct' not in changed['fields']


def test_provider_confirms_grounded_initial_intake_and_signed_edit_for_reporting(resources,monkeypatch):
    def confirm(instructions, payload, schema, **kwargs):
        return {'input_ids':[candidate['id'] for candidate in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',confirm)
    options = dict(use_llm=True,config=object())
    original = ask(QUESTION,resources,**options)
    assert original['extraction']['ai_updates']['days']==2
    assert original['extraction']['ai_updates']['nox_pct']==10
    validate_trace(trace(original['result'],original['extraction']),original['result'])
    read = ask(WHY,resources,original,**options)
    changed = ask('PM2.5 직접 배출 증가율 5%로 계산해줘.',resources,read,**options)
    assert changed['extraction']['ai_updates']=={'vehicle_pm25_pct':-5.0}
    validate_trace(trace(changed['result'],changed['extraction']),changed['result'])
