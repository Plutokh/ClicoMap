import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.shore_load_question import GRID_SOX_MENU, SULFUR_CAP_CHOICE, VESSEL_CHOICES, VESSEL_MENU, build as build_shore
from clicomap.assistant.structured_retry import checklist
from clicomap.reporting.calculation_record import build, shore_vessel_summary
from clicomap.reporting.conversation import exports


REGIONS = [{'code': '26440', 'name': '부산광역시 강서구'}]
QUESTION = ('부산 강서구에서 선박이 접안 중 450kW로 1200시간 동안 전기를 사용하면 '
            '선내 전력수요와 육상전력 전환 배출을 보여줘.')
CONNECTION = '실제 접속시간은 900시간이고 보조엔진을 모두 끕니다.'


def ask(text, previous=None):
    return respond(previous, text, {'regions': REGIONS}, today='2026-11-21')


def selected():
    return ask(VESSEL_CHOICES['II'], ask(CONNECTION, ask(QUESTION)))


def result(state):
    value = state['result']
    validate_result(value)
    return value['document']


def test_missing_operation_inputs_do_not_fill_other_endpoints():
    scoped = ask(CONNECTION, ask(QUESTION))
    assert VESSEL_MENU in scoped['clarification']['choices']
    menu = ask(VESSEL_MENU, scoped)
    assert menu['result'] == scoped['result']
    assert set(menu['clarification']['choices']) == set(VESSEL_CHOICES.values())
    state = ask(VESSEL_CHOICES['II'], menu)
    assert '발전효율' in state['clarification']['prompt']
    assert result(state)['results'] == {'demand': 540000, 'energy': 405000}
    with_efficiency = ask('발전효율 90%', state)
    doc = result(with_efficiency)
    assert doc['results']['onsite'] == pytest.approx(4725)
    assert 'net' not in doc['results']
    assert {r['pollutant']:r['onsite_kg'] for r in doc['ship_reference']['rows']} == pytest.approx(
        {'NOx': 4725, 'CO': 495, 'VOC': 189.54})
    assert '황함유량' in with_efficiency['clarification']['prompt']
    brief = shore_vessel_summary(with_efficiency['result'], build(with_efficiency['result']))
    assert any(row.label=='선내 CO·VOC 대용값' and '1.053' in row.expression for row in brief[0])
    assert any('450,000 × 0.4212' in row.expression for row in brief[1])
    assert any(row.expression=='CO 495 kg · VOC 189.54 kg' for row in brief[2])


def test_public_and_user_values_reach_engine_record_and_export():
    state = ask('발전효율은 90%이고 연료 황함유량은 1000ppm입니다.', selected())
    state = ask('2025년 신보령 공개 NOx 원단위를 대용값으로 적용', state)
    doc = result(state)
    ship = doc['ship_reference']
    assert ship['shaft_kwh'] == 450000 and ship['sulfur_pct'] == .1
    mass = {row['pollutant']: row['onsite_kg'] for row in ship['rows']}
    assert mass == pytest.approx({'NOx': 4725, 'PM10': 84.8843685, 'PM2.5': 78.09361902, 'SO₂': 190.911609,
                                  'CO': 495, 'VOC': 189.54})
    assert doc['results']['net'] == pytest.approx(4713.2462686567)
    assert len(doc['source_snapshot']['sources']) == 3
    check = {spec.key: (value,basis) for spec,value,basis in checklist(state,REGIONS)}
    assert check['ship_nox'][0] == pytest.approx(10.5/.9) and '대용값' in check['ship_nox'][1]
    assert check['ship_sulfur_pct'] == (.1, '사용자 입력')
    tables = state['result']['tables']
    assert set(next(iter(tables.values()))[0]) == {'물질', '축출력계수_g_kWh', '선내_직접_대체량_kg'}
    inputs, equations, outputs = build(state['result'])
    assert any(row.label=='선내 NOx 대용값' and '10.5' in row.expression for row in inputs)
    assert any(row.label=='선내 PM2.5' and '78.09362' in row.expression for row in equations)
    assert any(row.label=='선내 PM2.5 직접 대체량' and '78.09362' in row.expression for row in outputs)
    assert ship['source']['url'] in exports(state['result'])['html']


def test_power_plant_sox_reference_links_supply_and_vessel_on_same_basis():
    from clicomap.data_access.shore_grid_reference import SOX_BASIS, references

    active = ask('발전효율 90%, 연료 황함유량 0.1%.', selected())
    menu = ask('전력 공급 SOx 참고값 보여줘', active)
    assert menu['result'] == active['result']
    assert set(references(include_sox=True)) == {'보령기력', '신보령', '신서천', '제주기력', '제주내연'}
    assert len(menu['clarification']['choices']) == 5
    missing = ask('2025년 인천복합 공개 NOx·SOx 원단위를 대용값으로 적용', menu)
    assert missing['clarification']['choices'] == [GRID_SOX_MENU]
    assert missing['result'] == menu['result']
    state = ask('2025년 신보령 공개 NOx·SOx 원단위를 대용값으로 적용', menu)
    doc = result(state)
    supplied = 405_000 * .057 / (1 - .0352) / 1000
    assert doc['grid_reference']['generation_g_kwh'] == .028
    assert doc['grid_reference']['generation_sox_g_kwh'] == .057
    assert doc['grid_sox'] == pytest.approx(dict(consumer_g_kwh=.057/.9648, supplied_kg=supplied,
                                                onsite_kg=190.911609, net_kg=190.911609-supplied))
    assert result(ask('송배전 손실률 0%', state))['grid_sox']['supplied_kg'] == pytest.approx(405*.057)
    assert result(ask('연료 황함유량 0%', state))['grid_sox']['net_kg'] == pytest.approx(-supplied)
    assert 'grid_sox' not in result(ask('실측 자료로만 계산해줘.', state))
    brief = shore_vessel_summary(state['result'], build(state['result']))
    assert any('.057' in row.expression and '3.52' in row.expression for row in brief[0])
    assert any('405,000 × [0.057' in row.expression for row in brief[1])
    assert brief[2][-1].label == 'SO₂ 기준 순감축'
    assert SOX_BASIS['url'] in exports(state['result'])['html']


def test_public_supply_sox_does_not_fill_missing_ship_sulfur():
    state = ask('2025년 신보령 공개 SOx 원단위를 대용값으로 적용', ask(CONNECTION, ask(QUESTION)))
    doc = result(state)
    assert 'ship_reference' not in doc
    assert doc['grid_sox']['supplied_kg'] > 0
    assert doc['grid_sox']['onsite_kg'] is None and doc['grid_sox']['net_kg'] is None
    assert not any(row['label'] == 'SO₂ 기준 순감축' for row in state['result']['metrics'])


def test_fill_sox_preserves_a_direct_nox_factor_and_its_provenance():
    started = ask(CONNECTION, ask(QUESTION))
    local = ask('소비단 전력 NOx 계수 0.25kg/MWh입니다.', started)
    state = ask('2025년 신보령 공개 SOx 원단위를 대용값으로 적용', local)
    doc = result(state)
    assert doc['results']['grid'] == 405 * .25
    assert doc['grid_sox']['supplied_kg'] == pytest.approx(405 * .057/.9648)
    check = {spec.key: (value,basis) for spec,value,basis in checklist(state,REGIONS)}
    assert check['grid_nox'] == (.25, '사용자 입력')
    changed = result(ask('소비단 전력 NOx 계수는 0.5g/kWh입니다.', state))
    assert changed['results']['grid'] == 405 * .5 and changed['grid_sox'] == doc['grid_sox']


def test_reference_changes_only_its_own_calculation_and_honors_user_factor():
    first = ask('발전효율 90%, 연료 황함유량 0.1%.', selected())
    half = ask('연료 황함유량을 500ppm으로 변경', first)
    before, after = (result(s) for s in (first,half))
    assert before['results'] == after['results']
    before_masses, after_masses = ({row['pollutant']:row['onsite_kg'] for row in doc['ship_reference']['rows']}
                                   for doc in (before, after))
    assert after_masses['SO₂'] == pytest.approx(before_masses['SO₂']/2)
    assert after_masses['VOC'] == before_masses['VOC']
    direct = ask('보조엔진 전기 생산 기준 NOx 계수는 0g/kWh입니다.', half)
    replay = result(direct)
    assert replay['results']['onsite'] == 0
    assert [row['pollutant'] for row in replay['ship_reference']['rows']] == ['PM10','PM2.5','SO₂','CO','VOC']
    observed = ask('실측 자료로만 계산해줘.', direct)
    assert 'ship_reference' not in result(observed)
    assert '실측만 사용' in ask(VESSEL_CHOICES['II'], observed)['clarification']['prompt']


@pytest.mark.parametrize('text', ['연료 황함유량 0.1% 이하', '연료 황함유량 0.05~0.1%', '연료 황함유량은 1%'])
def test_regulatory_limit_range_or_out_of_scope_fuel_is_not_used(text):
    state = ask(text, selected())
    assert 'ship_sulfur_pct' not in state['fields']
    assert '황함유량' in state['clarification']['prompt']


def test_fuel_switch_withdraws_the_out_of_scope_reference_but_keeps_energy():
    first = ask('발전효율 90%, 연료 황함유량 0.1%.', selected())
    changed = ask('보조엔진 연료를 LNG로 변경해줘.', first)
    doc = result(changed)
    assert doc['results'] == {'demand': 540000, 'energy': 405000}
    assert 'ship_reference' not in doc and 'ship_sulfur_pct' not in changed['fields']
    assert 'LNG' in changed['messages'][-1]['content'] and VESSEL_MENU not in changed['clarification']['choices']


@pytest.mark.parametrize('choice', [SULFUR_CAP_CHOICE, '황산화물 배출규제해역의 황함유량 법정 상한값으로 추정해줘.'])
def test_regulatory_reference_fills_only_selected_ship_mass_and_replays(choice):
    state = ask('발전효율 90%', selected())
    assert SULFUR_CAP_CHOICE in state['clarification']['choices']
    reference_applied = ask(choice, state)
    doc = result(reference_applied)
    ship = doc['ship_reference']
    masses = {row['pollutant']: row['onsite_kg'] for row in ship['rows']}
    assert masses == pytest.approx({'NOx': 4725, 'PM10': 84.8843685, 'PM2.5': 78.09361902, 'SO₂': 190.911609,
                                   'CO': 495, 'VOC': 189.54})
    assert 'ship_sulfur_pct' not in reference_applied['fields'] and 'net' not in doc['results']
    inputs, _, _ = build(reference_applied['result'])
    assert any(row.label=='선내 PM·SO₂ 대용값' and '법정 상한 가정' in row.expression for row in inputs)
    check = {spec.key: (value,basis) for spec,value,basis in checklist(reference_applied,REGIONS)}
    assert check['ship_sulfur_pct'][0] == .1 and '공개 법정 상한' in check['ship_sulfur_pct'][1]
    html = exports(reference_applied['result'])['html']
    assert all(source['url'].split('&')[0] in html for source in ship['sulfur_reference']['sources'])
    user = ask('연료 황함유량은 500ppm입니다.', reference_applied)
    assert result(user)['ship_reference']['sulfur_pct'] == .05
    assert 'sulfur_reference' not in result(user)['ship_reference']
    kept = ask(choice,user)
    assert '이미 입력한 연료 황함유량' in kept['clarification']['prompt']
    assert kept['result'] == user['result']
    changed = ask('보조엔진 연료를 LNG로 변경해줘.', reference_applied)
    assert 'ship_reference' not in result(changed) and 'ship_sulfur_reference' not in changed['fields']
    observed = ask('실측 자료로만 계산해줘.', reference_applied)
    assert 'ship_sulfur_reference' not in observed['fields']
    assert 'ship_reference' not in result(observed)


def test_old_calculation_stays_replayable_and_can_request_new_reference():
    state = ask('발전효율 90%', selected())
    state['fields'].pop('ship_aux_co_voc')
    state['result'] = build_shore(state['fields'], state['question'])
    assert [row['pollutant'] for row in result(state)['ship_reference']['rows']] == ['NOx']
    changed = ask('CO와 VOC도 알려줘.', state)
    assert result(changed)['results'] == result(state)['results']
    assert changed['fields']['ship_aux_co_voc']
    assert '495kg' in changed['messages'][-1]['content'] and '189.54kg' in changed['messages'][-1]['content']
    assert not ask('VOC 함유량 320g/L 도료를 쓰면 계산해줘.', state)['route']=='shore_load'
