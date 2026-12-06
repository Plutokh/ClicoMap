from copy import deepcopy

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build


REGIONS = [{'code':'44270','name':'충청남도 당진시'},{'code':'52130','name':'전북특별자치도 군산시'}]
OPEN = ('충남 당진시입니다. 정박 선박용 전원 투자와 부두의 방풍망 보강을 예산으로 경쟁시키려고 합니다. '
        '공공 예산 14억원으로 둘을 함께 추진할지 하나를 집중할지 검토해주세요.')
PAYER = '방풍망은 자부담이 없고 육상전력은 선사 부담이 있어요.'
COSTS = ('공공 설치비 예산. 육상전력 전체 설치비 10억원, 선사 설치부담률 20%, 연간 공공 운영비 1천만원/년. '
         '방풍망 전체 설치비 5억원, 연간 공공 운영비 2천만원/년.')
SHIP = '육상전력 연간 대체 전력량 120,000kWh/년, 선내 전기생산 NOx 계수 8g/kWh.'
WIND = ('야적장 노출 표면적 10,000m². AP-42 콘크리트 위 미세 석탄분진 적용. '
        '겨울 독립 교란 구간 20회, 설치 전 표면 마찰속도 0.80m/s, 설치 후 표면 마찰속도 0.50m/s. '
        '겨울 외 독립 교란 구간 30회, 설치 전 표면 마찰속도 0.60m/s, 설치 후 표면 마찰속도 0.56m/s.')


def ask(text,state=None,**kwargs):
    return respond(state,text,{'regions':REGIONS},today='2026-11-22',**kwargs)


def work(state):
    return validate_result(state['result'])['document']['work']


def priced():
    return ask(COSTS,ask(PAYER,ask(OPEN)))


def test_negating_an_installation_only_scope_does_not_select_it():
    waiting = ask('공공 설치비 기준은 아닙니다.',ask(OPEN))
    assert 'scope' not in waiting['fields']
    assert waiting['pending_recheck']['keys'] == ['scope']


def test_port_costs_and_separate_targets_across_budget_scopes():
    opening = ask(OPEN)
    assert opening['pending_recheck']['keys']==['scope']
    assert 'shore_pct' not in ask(PAYER,opening)['fields']
    selected = ask(WIND,ask(SHIP,priced()))
    model = work(selected)
    assert model['plans'][-1]['cost']==1_300_000_000
    assert model['impacts']==pytest.approx({'NOx':960,'PM10':1219.92})
    assert model['decision']['status']=='tradeoff'
    by_target = ask('연간 NOx 최소 목표 500kg/년, 연간 직접 PM10 최소 목표 1,000kg/년.',selected)
    assert work(by_target)['decision']['best']==[['shore','wind']]
    program = ask('기간 전체 공공예산, 평가 기간 5년.',by_target)
    assert work(program)['plans'][-1]['remaining']==-50_000_000
    assert work(program)['decision']['status']=='target_unmet'
    _, steps, outputs = build(program['result'])
    assert any('5 × (10,000,000 + 20,000,000)' in row.expression for row in steps)
    assert '1,450,000,000 원' in [row.expression for row in outputs]
    damaged = deepcopy(program['result'])
    damaged['metrics'][0]['value'] = 0
    with pytest.raises(ValueError,match='일치하지'):
        validate_result(damaged)


def test_public_profiles_apply_only_with_required_conditions_and_can_be_replaced():
    state = ask('육상전력 연간 대체 전력량 120,000kWh/년.',priced())
    assert state['pending_recheck']['keys']==['ship_factor']
    assert 'EPA C3 중속 보조디젤 MGO/MDO Tier II 적용' in state['clarification']['choices']
    repeated = ask('공개 참고값으로 채워주세요.',state)
    assert repeated['result']==state['result'] and repeated['clarification']['choices']==state['clarification']['choices']
    held = ask('Tier II',state)
    assert 'ship_tier' not in held['fields']
    edit = to_question(checklist(state,REGIONS),{'ship_tier':'II'})
    tier = ask(edit,state)
    assert work(tier)['direct_nox'] is None and tier['pending_recheck']['keys']==['efficiency']
    complete = ask(WIND,ask('선내 발전효율 87.5%.',tier))
    model = work(complete)
    assert model['ship_factor']==pytest.approx(12)
    assert model['impacts']==pytest.approx({'NOx':1440,'PM10':1219.92})
    inputs, steps, outputs = build(complete['result'])
    assert any('EPA Tier II 대용' in row.expression for row in inputs)
    assert any('10.5 ÷ 87.5%' in row.expression and '1,440 kg/년' in row.expression for row in steps)
    assert '1,440 kg/년' in [row.expression for row in outputs]
    assert 'P1014J1S.TXT' in exports(complete['result'])['html']
    net = ask('순NOx 소비단 전력 NOx 계수 2g/kWh.',complete)
    assert work(net)['net_nox']==pytest.approx(1200)
    changed = ask('선내 전기생산 NOx 계수 8g/kWh.',net)
    assert 'ship_tier' not in changed['fields'] and work(changed)['net_nox']==pytest.approx(720)


def test_source_counts_and_season_totals_do_not_fill_field_costs_or_energy():
    existing = ask(PAYER,ask(OPEN))
    evidence = ask('방풍망 설치 전후의 비산먼지와 선박 보조엔진 배출을 같은 자료에서 확인할 수 있나요?',existing)
    assert '124항차' in evidence['result']['summary']
    assert not {'energy','shore_capex','wind_capex','grid_factor'}&evidence['fields'].keys()
    winter = ask('겨울 강풍일에만 야적장 먼지가 많이 난다면 우선순위가 달라질까요?',existing)
    assert winter['pending_recheck']['keys']==['area','threshold']
    assert 'AP-42 콘크리트 위 미세 석탄분진 적용' in winter['clarification']['choices']
    partial = ask(WIND.split('겨울 외')[0],winter)
    assert work(partial)['impacts']['PM10'] is None
    assert work(partial)['seasons']['winter']['kg']==pytest.approx(1042.08)
    changed = ask('겨울 설치 전 표면 마찰속도 0.9m/s로 바꿔줘.',ask(WIND,winter))
    assert work(changed)['impacts']['PM10']==pytest.approx(1829.52)
    assert work(changed)['seasons']['rest']['before_u']==.6
    assert ask('지역은 군산시입니다.',changed)['fields']=={'region':'전북특별자치도 군산시','mode':'wind'}


def test_direct_public_costs_accept_normalized_energy_and_preserve_unknown_private_amounts():
    opened = ask('공공 설치비 예산',ask(OPEN))
    direct = ask('육상전력 공공 설치비 8억원, 방풍망 공공 설치비 5억원이에요.',opened)
    assert direct['fields']['shore_public']==800_000_000 and direct['fields']['wind_public']==500_000_000
    assert not {'shore_capex','shore_pct','wind_capex','wind_pct'}&direct['fields'].keys()
    assert all(row['private'] is None for row in work(direct)['costs'].values())
    assert direct['pending_recheck']['keys']==['energy','ship_factor']
    estimate = ask('육상전력 연간 대체 전력량 120MWh/년, 선내 전기생산 NOx 계수 8kg/MWh.',direct)
    assert estimate['fields']['energy']==120_000 and estimate['fields']['ship_factor']==8
    assert work(estimate)['direct_nox']==960
    mismatch = ask('육상전력 전체 설치비 10억원, 선사 설치부담률 30%.',estimate)
    assert mismatch['result']==estimate['result'] and '같은 설치 범위' in mismatch['clarification']['prompt']


def test_named_nox_goal_uses_only_required_evidence_without_equating_missing_pm10_to_zero():
    state = ask(SHIP,priced())
    rank = ask('NOx 감축 우선으로 골라줘.',state)
    assert not rank['clarification'] and work(rank)['decision']['best']==[['shore']]
    assert work(rank)['impacts']['PM10'] is None
    direct = ask('최소 NOx 0.5톤/년.',rank)
    assert not direct['clarification'] and work(direct)['decision']['targets']=={'NOx':500}
    _,steps,outputs = build(direct['result'])
    assert '1,400,000,000 − 1,300,000,000 = 100,000,000 원' in [row.expression for row in steps]
    assert '육상전력 · 공공 800,000,000 원' in [row.expression for row in outputs]
    unmet = ask('최소 NOx 2톤/년.',direct)
    assert not unmet['clarification'] and work(unmet)['decision']['status']=='target_unmet'


def test_dual_targets_only_ask_for_the_material_that_can_affect_a_feasible_plan():
    state = ask(SHIP,priced())
    request = ask('NOx 최소 목표 0.5톤/년, PM10 최소 목표 1t/년.',state)
    assert request['pending_recheck']['keys']==['area','threshold']
    reduced = ask('당장은 두 사업 설치비에만 12억원까지 쓸게요.',request)
    assert work(reduced)['decision']['status']=='target_unmet' and 'budget' in reduced['fields']
    assert reduced['fields']['budget']==1_200_000_000 and not reduced['clarification']
    _,steps,outputs = build(reduced['result'])
    assert '1,300,000,000 − 1,200,000,000 = 100,000,000 원' in [row.expression for row in steps]
    assert any(row.label=='동시 시행 예산 초과액' and row.expression=='100,000,000 원' for row in outputs)
