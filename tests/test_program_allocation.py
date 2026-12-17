"""Public programme records, transfers and ordinary chat follow-ups."""
from copy import deepcopy
import pytest

from clicomap.assistant.conversation import respond
from clicomap.planning.program_references import (
    DIESEL, SHOP_UNITS, LOCAL_FACTORS, AMP, SHREDDING, HOUSING, FERTILIZER,
)
from clicomap.reporting.joint_targets import build, validate_result
from clicomap.reporting.joint_targets_record import columns

REGIONS = [('11680','서울특별시 강남구'),('41220','경기도 평택시'),('41820','경기도 가평군'),
           ('26440','부산광역시 강서구'),('52130','전북특별자치도 군산시')]
RESOURCES = {'regions':[dict(code=k,name=v) for k,v in REGIONS]}
QUERY = '서울 강남구에서 1년간 예산 1억원으로 미세먼지 줄일 정책 추천해줘'


def ask(text,state=None):
    return respond(state,text,RESOURCES)


def work(state):
    assert state['route']=='joint_targets', state['messages'][-1]
    assert state['result'],state['messages'][-1]
    return state['result']['document']['work']


@pytest.fixture(scope='module')
def start():
    return ask(QUERY)


@pytest.fixture(scope='module')
def pm(start):
    return ask('PM2.5 최대화',start)


def test_prompt_presents_budget_aware_suggestions_before_selecting_pollutant(start):
    prompt = start['clarification']
    assert all(s in prompt['prompt'] for s in ('PM10','PM2.5','주유소','조기폐차','추정'))
    assert 'VOC 최대화' in prompt['choices']
    assert not start['result'] and 'decision' not in start['fields']
    assert '주유소' not in ask(QUERY.replace('1억원','200만원'))['clarification']['prompt']


def test_anchors_and_audit(pm):
    result = pm['result']
    w = work(pm)
    validate_result(result)
    assert len(w['review'])==47 and len(w['rows'])==24
    assert len(set(r['path'] for r in w['rows'].values()))==17
    assert len(result['tables']['추가 사업 근거'])==11
    assert all(item['출처'] and item['적용 가정'] for item in result['tables']['추가 사업 근거'])
    rows = w['rows']
    assert rows[DIESEL[0]]['effects']['PM2.5']==pytest.approx(28_000/23_045/2)
    assert rows[DIESEL[1]]['upper']=={'PM2.5':31_500/22_763}
    assert rows[SHOP_UNITS[0]]['effects']['PM2.5']==pytest.approx(7.82*3*.6)
    assert rows[HOUSING]['upper']['NOx']==pytest.approx(.81*.226)
    assert rows[HOUSING]['capacity']==41 and rows[HOUSING]['reference_capacity']==36000
    assert rows[LOCAL_FACTORS[0]]['effects']=={}
    assert any('공개자료' in r.label for r in columns(result)[0])
    tampered=deepcopy(result)
    tampered['tables']['추가 사업 근거'][0]['참고 상한']='100대'
    with pytest.raises(ValueError):
        validate_result(tampered)


def test_rollover_and_shared_diesel_cap(pm):
    p = work(pm)['plans'][0]
    assert p['cost']==99_450_000 and p['quantities'][DIESEL[0]]==21
    assert p['quantities'][SHOP_UNITS[0]]==2
    assert p['totals']['PM2.5']==pytest.approx(21*14000/23045 + 2*7.82*3*.6)
    state = ask('노후경유차 합계 최대 5대',pm)
    w = work(state)
    assert sum(w['plans'][0]['quantities'][n] for n in DIESEL)<=5
    assert all(a['quantity']<=5 for a in w['alternatives'] if a['name'] in DIESEL)
    assert all(a['cost']<=100_000_000 for a in w['alternatives'])
    assert work(ask('예산 −5000만원으로',pm))==work(pm)
    assert '음수' in ask('예산 −5000만원으로',pm)['messages'][-1]['content']


def test_voc_switch_caps_and_exclusion(pm):
    state = ask('VOC 최대화',pm)
    assert work(state)['plans'][0]['quantities'][SHOP_UNITS[2]]==15
    limited = ask('주유소는 최대 5곳으로 변경',state)
    result = work(limited)
    plan = result['plans'][0]
    assert plan['cost']==88_500_000 and plan['quantities'][SHOP_UNITS[1]]==4
    assert plan['totals']['VOC']==pytest.approx(4*(21973-9192)/72+5*300*6875000/6881440)
    assert {row['단독 대안'] for row in limited['result']['tables']['사업별 단독 시행']}=={
        SHOP_UNITS[1],SHOP_UNITS[2],'굴착기 엔진교체'}
    excluded = work(ask('주유소 제외',limited))
    assert all(a['name']!=SHOP_UNITS[2] for a in excluded['alternatives'])
    assert '주유소' in ask('주유소 근거와 가정은?',limited)['messages'][-1]['content']


def test_bounded_reference_quantity_and_nonrecurring_effect():
    s = ask('서울 강남구 3년 예산 30억원으로 세탁소와 주유소만 VOC 감축 정책 추천해줘')
    p = work(s)['plans'][0]
    assert p['quantities'][SHOP_UNITS[1]]==38 and p['quantities'][SHOP_UNITS[2]]==17
    assert p['totals']['VOC']==pytest.approx(38*3*(21973-9192)/72 + 17*300*6875000/6881440)


def test_agriculture_does_not_turn_tsp_into_pm10():
    s = ask('경기도 가평군 1년 예산 1억원 영농부산물 파쇄만 TSP 최적화해줘')
    assert '소각' in s['clarification']['prompt']
    w = work(ask('30%',s))
    assert w['plans'][0]['totals']=={'TSP':19800}
    assert 'PM10' not in w['rows'][SHREDDING]['effects']
    assert w['plans'][0]['cost']==72_000_000


def test_crop_area_from_user_or_local_scenario():
    s = ask('경기 가평군 1년 2천만원으로 깊이거름주기만 NH3 최적화해줘')
    assert '마늘' in s['clarification']['prompt']
    assert work(ask('1.2ha',s))['plans'][0]['totals']['NH3']==pytest.approx(1.2*12.7)
    s = ask('전북 군산시 1년 예산 2천만원 암모니아 감축 정책 추천해줘')
    assert work(s)['plans'][0]['totals']['NH3']==pytest.approx(.8*12.7)


@pytest.mark.parametrize(('region','name','alias','budget','quantity'),[
    ('서울 강남구',LOCAL_FACTORS[0],'GHP','1억원',31),
    ('부산 강서구',LOCAL_FACTORS[1],'야드트랙터','3억원',2)])
def test_no_guessed_effect_and_no_reuse_after_period_change(region,name,alias,budget,quantity):
    s=ask(f'{region} 1년 예산 {budget}으로 {alias}만 NOx 최적화해줘')
    assert not s['result'] and '대당' in s['clarification']['prompt']
    filled=ask('15kg',s)
    assert work(filled)['plans'][0]['quantities'][name]==quantity
    assert work(filled)['plans'][0]['totals']['NOx']==quantity*15
    assert '대당' in ask('기간 3년으로 변경',filled)['clarification']['prompt']


def test_port_screen_and_public_grant_boundary(pm):
    s=ask('경기도 평택시 1년 예산 30억원 선박 육상전원만 SOx 최적화해줘')
    assert work(s)['plans'][0]['totals']=={'SOx':1250}
    assert 'PM10' not in work(s)['rows'][AMP]['effects']
    assert not work(ask('예산 30억원 미만으로 바꿔줘',s))['plans'][0].get('cost')
    assert work(pm)['rows'][AMP]['condition']


def test_old_result_replays_without_new_programmes(pm):
    req = pm['result']['adapter_request']
    old = build(req['fields'],req['question'],version='catalog-allocation-v1')
    assert len(old['document']['work']['rows'])==13
    validate_result(old)


def test_generic_exclusion_and_unnamed_farm_followup():
    w = work(ask('서울 강남구 1년 예산 1억원 버스와 보일러 빼고 PM2.5 줄일 정책 추천해줘'))
    assert all('버스' not in k and '보일러' not in k for k in w['plans'][0]['eligible'])
    s = ask('경기 가평군 1년 예산 3천만원으로 암모니아 감축 정책 추천해줘')
    assert '마늘' in s['clarification']['prompt']
    assert work(ask('1ha',s))['plans'][0]['totals']['NH3']==pytest.approx(12.7)
