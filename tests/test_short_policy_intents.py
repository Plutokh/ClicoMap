"""Short real-user entries must recover through clarification, including AI failure.

The public coefficients are conditional evidence, never synthetic field outcomes.
These tests exercise the actual conversation adapter without a live API or browser.
"""
import pytest

from clicomap.assistant import conversation
from clicomap.assistant.conversation import new_state, respond
from clicomap.assistant.portfolio_parse import CONFIRM
from portfolio_support import resources


TODAY = '2026-10-28'
TARGET = 'NOx 최소100kg을 가장 적은 공공지원금으로 달성해줘'
READY = '서울 강남구에서 예산1억원으로 3년 NOx를 가장 많이 줄이는 정책을 추천해줘. 버스최대3대, 보일러최대60대'


def ask(state, text, material, **options):
    return respond(state, text, material, today=TODAY, **options)


def diagnostic(state):
    return dict(route=state['route'], fields=state['fields'],
                clarification=state['clarification'], message=state['messages'][-1])


def prompt(state, phrase):
    assert state['result'] is None, diagnostic(state)
    assert state['route'] == 'portfolio', diagnostic(state)
    assert phrase in state['clarification']['prompt'], diagnostic(state)


def confirm(state, material):
    assert state['result'] is None and CONFIRM in state['clarification']['choices'], diagnostic(state)
    state = ask(state, CONFIRM, material)
    assert state['result'], diagnostic(state)
    return state


def ready(material):
    return confirm(ask(new_state(), READY, material), material)


def test_short_minimum_public_funding_recovers_region_period_budget_and_target():
    material = resources()
    state = ask(new_state(), TARGET, material)
    prompt(state, '시군구')
    assert state['fields']['objective'] == 'min_cost'
    assert state['fields']['nox_minimum_tonnes'] == pytest.approx(.1)
    state = ask(state, '서울 강남구', material)
    prompt(state, '연수')
    state = ask(state, '3년', material)
    prompt(state, '예산')
    state = confirm(ask(state, '1억원', material), material)
    doc = state['result']['document']
    assert doc['request']['mode'] == 'min_cost'
    assert doc['request']['minimum_tonnes'] == {'NOx': pytest.approx(.1)}
    assert doc['request']['goal'] == 'NOx'
    assert doc['request']['region'] == '11680'
    assert doc['candidates'][0]['quantities'] == [1, 0]


def test_short_budget_maximum_entry_recovers_without_requiring_a_template():
    material = resources()
    state = ask(new_state(), '예산5천만원으로 NOx를 가장 많이 줄이고 싶어', material)
    prompt(state, '시군구')
    assert state['fields']['budget_million'] == 50
    state = ask(state, '서울 강남구', material)
    prompt(state, '연수')
    state = confirm(ask(state, '3년', material), material)
    doc = state['result']['document']
    assert doc['request']['mode'] == 'max_reduction'
    assert doc['request']['budget_krw'] == 50_000_000
    assert doc['request']['goal'] == 'NOx'
    assert doc['candidates'][0]['public_cost_krw'] <= 50_000_000


def test_short_fixed_quantities_recover_without_inventing_a_budget_or_optimization():
    material = resources()
    state = ask(new_state(), '버스3대와 보일러60대를 설치하면 NOx가 얼마나 줄어?', material)
    prompt(state, '시군구')
    state = ask(state, '서울 강남구', material)
    prompt(state, '연수')
    state = confirm(ask(state, '3년', material), material)
    doc = state['result']['document']
    assert doc['model'] == 'fixed_execution_effects_v1'
    assert doc['candidates'][0]['quantities'] == [3, 60]
    assert doc['request']['budget_krw'] is None
    assert doc['best_ids'] == []
    assert [row['quantity'] for row in doc['policy_contributions']] == [3, 60]


def test_short_minimum_funding_with_missing_target_can_complete_the_target_later():
    material = resources()
    state = ask(new_state(), '가장 적은 공공지원금으로 정책을 실행하고 싶어', material)
    prompt(state, '시군구')
    state = ask(state, '서울 강남구', material)
    prompt(state, '연수')
    state = ask(state, '3년', material)
    prompt(state, '우선 물질')
    assert not state['result'] and state['route'] == 'portfolio', diagnostic(state)
    state = confirm(ask(state, 'NOx 최소100kg', material), material)
    assert state['result']['document']['request']['mode'] == 'min_cost'
    assert state['result']['document']['request']['minimum_tonnes'] == {'NOx': pytest.approx(.1)}
    assert state['result']['document']['request']['budget_krw'] is None


def test_existing_context_retains_region_period_budget_for_short_target_followup():
    material = resources()
    state = ask(ready(material), TARGET, material)
    assert state['result'], diagnostic(state)
    request = state['result']['document']['request']
    assert (request['region'], request['years'], request['budget_krw']) == ('11680', 3, 100_000_000)
    assert request['mode'] == 'min_cost' and request['minimum_tonnes']['NOx'] == pytest.approx(.1)
    assert state['result']['document']['candidates'][0]['quantities'] == [1, 0]


def test_budget_clarification_retains_context_until_an_explicit_currency_unit():
    material = resources()
    state = ask(ready(material), '예산을 줄여줘', material)
    prompt(state, '예산')
    for text in ('50', '5천', '오천'):
        state = ask(state, text, material)
        prompt(state, '단위')
        assert state['fields']['region'] == '11680'
        assert state['fields']['years'] == 3
        assert state['pending_recheck']['keys'] == ['budget_million']
    state = ask(state, '5천만원', material)
    assert state['result'], diagnostic(state)
    request = state['result']['document']['request']
    assert (request['region'], request['years'], request['budget_krw']) == ('11680', 3, 50_000_000)


def test_incomplete_region_keeps_short_target_until_full_location_is_supplied():
    material = resources()
    state = ask(new_state(), TARGET, material)
    prompt(state, '시군구')
    state = ask(state, '서울', material)
    assert not state['result'] and state['route'] == 'portfolio', diagnostic(state)
    assert state['fields']['objective'] == 'min_cost'
    assert state['fields']['nox_minimum_tonnes'] == pytest.approx(.1)
    state = ask(state, '서울 강남구', material)
    prompt(state, '연수')
    assert state['fields']['region'] == '11680'


@pytest.mark.parametrize('reply', ['대전시 유성구', '유성구요', '지역은 대전 유성구입니다.'])
def test_region_reply_keeps_the_target_without_asking_groq(monkeypatch, reply):
    material = resources()
    material['regions'] += [dict(code='30200', name='대전광역시 유성구')]
    state = ask(new_state(), TARGET, material)
    monkeypatch.setattr(conversation, 'llm_patch', lambda *a: pytest.fail('A complete region reply must not call AI'))
    state = ask(state, reply, material, use_llm=True, config=object())
    prompt(state, '연수')
    assert state['fields']['region'] == '30200'
    assert state['fields']['objective'] == 'min_cost'
    assert state['fields']['nox_minimum_tonnes'] == pytest.approx(.1)
    assert state['extraction']['interpreter'] == 'local'
    assert 'failure_code' not in state['extraction']


def test_region_only_opening_confirms_region_and_ambiguous_reply_still_asks(monkeypatch):
    material = resources()
    material['regions'] += [dict(code='26170', name='부산광역시 남구')]
    monkeypatch.setattr(conversation, 'llm_patch', lambda *a: pytest.fail('A region-only turn must stay local'))
    opening = ask(new_state(), '강남구요', material, use_llm=True, config=object())
    assert opening['fields']['region'] == '11680'
    assert '서울특별시 강남구' in opening['clarification']['prompt']
    pending = ask(new_state(), TARGET, material)
    ambiguous = ask(pending, '남구요', material, use_llm=True, config=object())
    prompt(ambiguous, '여러 곳')
    assert 'region' not in ambiguous['fields']
    assert ambiguous['fields']['nox_minimum_tonnes'] == pytest.approx(.1)


def test_city_scope_using_compact_catalogue_names_requires_a_district(monkeypatch):
    material = resources()
    material['regions'] += [dict(code='45111', name='전라북도 전주시완산구'),
                            dict(code='45113', name='전라북도 전주시덕진구')]
    state = ask(new_state(), TARGET, material)
    monkeypatch.setattr(conversation, 'llm_patch', lambda *a: pytest.fail('Local geography should decide the scope'))
    state = ask(state, '지역은 전주시 전체로 보고 싶어요.', material, use_llm=True, config=object())
    prompt(state, '시 전체 집계')
    assert 'region' not in state['fields']
    state = ask(state, '전북 전주시 완산구요', material, use_llm=True, config=object())
    prompt(state, '연수')
    assert state['fields']['region'] == '45111'


def test_explicit_short_period_edit_keeps_the_other_conditions_without_ai(monkeypatch):
    material = resources()
    state = ask(new_state(), '울산 남구에서 이틀 동안 운행제한과 사업장 가동조정을 비교해줘. 예산 5천만원', material)
    assert state['route'] == 'comparison' and state['fields']['days'] == 2, diagnostic(state)
    monkeypatch.setattr(conversation, 'llm_patch', lambda *a: pytest.fail('Known duration should stay local'))
    state = ask(state, '기간만 사흘로 바꿔주세요.', material, use_llm=True, config=object())
    assert state['extraction']['interpreter'] == 'local'
    assert (state['fields']['region'], state['fields']['budget_million'], state['fields']['days']) == ('31140', 50, 3)


def test_explicit_budget_edit_recalculates_without_ai(monkeypatch):
    material = resources()
    state = ready(material)
    monkeypatch.setattr(conversation, 'llm_patch', lambda *a: pytest.fail('Known budget should stay local'))
    state = ask(state, '예산만 5천만원으로 바꿔줘.', material, use_llm=True, config=object())
    assert state['extraction']['interpreter'] == 'local'
    request = state['result']['document']['request']
    assert (request['region'], request['years'], request['budget_krw']) == ('11680', 3, 50_000_000)


def test_named_budget_retention_allows_a_new_evaluation_horizon():
    material = resources()
    state = ask(ready(material), '예산은 그대로 두고 기간만 2년으로 바꿔줘.', material)
    assert state['result'] and not state['clarification'], diagnostic(state)
    request = state['result']['document']['request']
    assert (request['region'], request['years'], request['budget_krw']) == ('11680', 2, 100_000_000)


def test_duplicate_total_budget_holds_only_that_field_and_keeps_the_latest_result(monkeypatch):
    from clicomap.assistant import provider

    material = resources()
    start = ready(material)
    monkeypatch.setattr(provider,'request_json',lambda *a,**kw:pytest.fail('A disputed budget is not sent to AI'))
    wording = '예산은 8천만원, 예산은 7천만원입니다. 평가 기간은 2년으로 바꿔줘.'
    held = ask(start,wording,material,use_llm=True,config=object())
    assert held['fields']=={**start['fields'],'years':2}
    assert held['result']==start['result'] and held['history']==start['history']
    assert held['pending_recheck']['keys']==['budget_million'] and not held['extraction']['applied_fields']
    assert '70,000,000원' in held['clarification']['prompt'] and '80,000,000원' in held['clarification']['prompt']
    final = ask(held,'7천만원',material)
    request = final['result']['document']['request']
    assert (request['region'],request['years'],request['budget_krw'])==('11680',2,70_000_000)
    assert not final['clarification'] and not final.get('pending_recheck')
    assert final['history'][-1]['result']==start['result']


def test_two_conflicts_resume_individually_after_history_restore():
    from clicomap.dashboard.conversation_history import snapshot

    material = resources()
    start = ready(material)
    wording = '예산은 8천만원, 예산은 7천만원입니다. 평가 기간은 2년, 평가 기간은 4년입니다.'
    held = ask(start,wording,material)
    assert held['pending_recheck']['keys']==['budget_million']
    restored = snapshot(held,{},held['messages'])['state']
    held = ask(restored,'7천만원',material)
    assert held['result']==start['result'] and held['fields']['budget_million']==70
    assert held['pending_recheck']['keys']==['years'] and '2년, 4년' in held['clarification']['prompt']
    final = ask(held,'2년',material)
    assert not final['clarification'] and not final.get('pending_recheck')
    request = final['result']['document']['request']
    assert (request['region'],request['years'],request['budget_krw'])==('11680',2,70_000_000)


@pytest.mark.parametrize('wording,expected_budget,expected_years',[
    ('예산은 8천만원이라고 했는데, 정정합니다. 예산은 7천만원입니다.',70_000_000,3),
    ('예산은 1억원에서 총예산 8천만원으로 바꿔줘.',80_000_000,3),
    ('평가 기간은 3년이 아니라 평가 연수는 두 년으로 바꿔줘.',100_000_000,2),
    ('총예산 0.29억원, 예산 29,000,000원입니다.',29_000_000,3),
])
def test_explicit_correction_or_same_normalized_value_needs_no_recheck(wording,expected_budget,expected_years):
    material = resources()
    final = ask(ready(material),wording,material)
    assert not final['clarification'], diagnostic(final)
    request = final['result']['document']['request']
    assert (request['budget_krw'],request['years'])==(expected_budget,expected_years)


def test_grounding_rejects_superseded_budget_and_keeps_fiscal_periods_distinct():
    from clicomap.assistant.extraction_grounding import grounded_numeric, repeated_limits

    wording = '예산은 8천만원이라고 했는데, 정정합니다. 예산은 7천만원입니다.'
    assert not grounded_numeric('budget_million',80,'예산은 8천만원',wording)
    assert grounded_numeric('budget_million',70,'예산은 7천만원',wording)
    assert repeated_limits('2027년 예산 1억원, 2028년 예산 2억원. 국비 예산 9천만원, 시비 예산 8천만원.')=={}


@pytest.mark.parametrize('wording,key,options,staged,reply,expected',[
    ('예산은 7천만원 또는 8천만원으로 보자. 기간은 2년이야.', 'budget_million',
     ('70,000,000원','80,000,000원'), {'years':2}, '8천만원', (80_000_000,2,None)),
    ('기간은 2년과 3년 중 하나로 잡아줘. 예산은 8천만원으로 변경해줘.', 'years',
     ('2년','3년'), {'budget_million':80}, '2년', (80_000_000,2,None)),
    ('NOx 최소 100kg 또는 200kg을 적용하고 예산은 9천만원으로 올려줘.', 'nox_minimum_tonnes',
     ('100kg','200kg'), {'budget_million':90}, '150kg으로요.', (90_000_000,3,.15)),
    ('예산 0.7억,0.8억,0.9억을 각각 비교해줘.', 'budget_million',
     ('70,000,000원','80,000,000원','90,000,000원','먼저 계산할 값'), {}, '9천만원', (90_000_000,3,None)),
    ('예산은 7천 또는 8천만원으로 보자. 기간은 2년이야.', 'budget_million',
     ('70,000,000원','80,000,000원'), {'years':2}, '8천만원', (80_000_000,2,None)),
    ('기간은 2 또는 3년 중 하나로 잡아줘. 예산은 8천만원으로 변경해줘.', 'years',
     ('2년','3년'), {'budget_million':80}, '2년', (80_000_000,2,None)),
    ('NOx 최소 100 또는 200㎏을 적용하고 예산은 9천만원으로 올려줘.', 'nox_minimum_tonnes',
     ('100kg','200kg'), {'budget_million':90}, '150kg으로요.', (90_000_000,3,.15)),
    ('예산 8천 또는 1억원으로 잡아줘.', 'budget_million',
     ('단위가 분명하지 않은',), {}, '8천만원', (80_000_000,3,None)),
])
def test_one_label_with_alternative_values_only_holds_that_input(wording,key,options,staged,reply,expected):
    material = resources()
    start = ready(material)
    held = ask(start,wording,material)
    assert held['fields']=={**start['fields'],**staged}
    assert held['result']==start['result'] and held['pending_recheck']['keys']==[key]
    assert all(option in held['clarification']['prompt'] for option in options)
    final = ask(held,reply,material)
    assert not final['clarification'], diagnostic(final)
    request = final['result']['document']['request']
    assert (request['budget_krw'],request['years'],request['minimum_tonnes'].get('NOx'))==expected


def test_alternative_values_require_grounding_in_one_resolved_choice():
    from clicomap.assistant.extraction_grounding import grounded_numeric, repeated_limits

    text='예산은 7천만원 또는 8천만원으로 보자.'
    assert not grounded_numeric('budget_million',70,'예산은 7천만원',text)
    assert not grounded_numeric('budget_million',80,'예산은 7천만원 또는 8천만원',text)
    assert repeated_limits('예산 0.29억원 또는 29,000,000원')=={'budget_million':{29}}
    assert repeated_limits('평가 기간은 3년이 아니라 2년으로 해줘.')=={'years':{2}}
    assert repeated_limits('설치 준비 기간은 2년 또는 3년입니다. 평가 기간은 5년입니다.')=={}
    assert repeated_limits('예산은 7천만원, 5천만원을 설치비로 배정해줘.')=={}


def test_elided_money_distinguishes_grouped_digits_and_ambiguous_denominations():
    from clicomap.assistant.extraction_grounding import grounded_numeric, repeated_limits

    assert repeated_limits('예산 5,600만원으로 계산해줘.')=={}
    assert repeated_limits('예산 5,6억원을 비교해줘.')=={'budget_million':{500,600}}
    assert repeated_limits('예산 5,600 또는 6,500만원입니다.')=={'budget_million':{56,65}}
    assert repeated_limits('예산 0.5 또는 0.6억으로요.')=={'budget_million':{50,60}}
    assert repeated_limits('예산 8,500 또는 1억원이에요.')=={'budget_million':{None,100}}
    assert repeated_limits('운영 기간은 2 또는 3년이고 평가 기간은 5년입니다.')=={}
    text='NOx 감축 목표는 100 또는 200kg입니다.'
    assert not grounded_numeric('nox_minimum_tonnes',.2,text,text)


@pytest.mark.parametrize('wording',[
    '연간 NOx 최소 100kg을 적용해줘.',
    'NOx 감축 목표는 100kg/년이에요.',
    '매년 최소 NOx 100kg을 적용해줘.',
])
def test_portfolio_annual_goal_waits_for_basis_and_recalculates_after_period_change(wording):
    from clicomap.assistant.conversation_models import validate_result
    from clicomap.assistant.structured_retry import checklist
    from clicomap.dashboard.conversation_history import snapshot
    from clicomap.reporting.calculation_record import build
    from clicomap.reporting.portfolio_selection import explain

    material=resources()
    start=ready(material)
    held=ask(start,wording+' 예산은 8천만원으로 바꿔줘.',material)
    assert held['route']=='portfolio' and held['result']==start['result']
    assert held['pending_recheck']['keys']==['nox_minimum_tonnes']
    assert held['fields']['budget_million']==80 and 'nox_minimum_tonnes' not in held['fields']
    assert '연도별 가동·성과' in held['clarification']['prompt']
    assert ask(held,'100kg이요.',material)['result']==start['result']
    confirmed=ask(snapshot(held,{},held['messages'])['state'],'연평균으로 계산해줘.',material)
    assert not confirmed['clarification'], diagnostic(confirmed)
    assert confirmed['fields']['nox_annual_average_tonnes']==.1
    request=confirmed['result']['document']['request']
    assert request['minimum_tonnes']=={'NOx':.3} and request['budget_krw']==80_000_000
    shorter=ask(confirmed,'기간만 2년으로 바꿔줘.',material)
    result=shorter['result']
    assert not shorter['clarification'] and shorter['fields']['nox_annual_average_tonnes']==.1
    assert result['document']['request']['minimum_tonnes']=={'NOx':.2}
    shown=next((field.label,value) for field,value,_ in checklist(shorter,material['regions'])
               if field.key=='nox_annual_average_tonnes')
    assert shown==('NOx 연평균 최소 감축량(t/년)',.1)
    validate_result(result)
    inputs,equations,outputs=build(result,selection=explain(result))
    assert inputs[0].expression=='NOx 100kg/년'
    assert equations[0].expression=='NOx 100kg/년 × 2년 = 200kg'
    assert outputs[0].label=='NOx 조건부 연평균 순감축'


def test_legacy_cumulative_scope_does_not_change_the_period_or_keep_an_old_rate():
    material=resources()
    averaged=ask(ready(material),'NOx 연평균 최소 100kg, PM2.5 최소 1kg을 적용해줘.',material)
    assert averaged['result'], diagnostic(averaged)
    final=ask(averaged,'NOx 평가기간 누적 감축 목표는 120kg이에요. 예산은 8천만원으로 바꿔줘.',material)
    assert not final['clarification'] and 'nox_annual_average_tonnes' not in final['fields']
    request=final['result']['document']['request']
    assert (request['years'],request['budget_krw'])==(3,80_000_000)
    assert request['minimum_tonnes']=={'NOx':.12,'PM2.5':.001}


def test_budgetless_support_requirement_uses_the_explicit_annual_average():
    material=resources()
    wording='서울 강남구에서 2년 동안 NOx 연평균 최소 100kg을 가장 적은 공공지원금으로 달성해줘.'
    first=ask(new_state(),wording,material)
    assert first['route']=='portfolio' and first['fields']['nox_annual_average_tonnes']==.1
    assert first['fields']['objective']=='min_cost' and 'budget_million' not in first['fields']
    final=confirm(first,material)
    assert final['result']['kind']=='requirements'
    request=final['result']['document']['request']
    assert request['budget_krw'] is None and request['minimum_tonnes']=={'NOx':.2}


@pytest.mark.parametrize('question,reply,expected',[
    ('예산은 8천 또는 7천만원으로 잡아줘.','두 번째로 하고 평가 기간은 2년으로 바꿔줘.',(70_000_000,2,None)),
    ('예산은 8천만원, 예산은 8천만원, 예산은 7천만원이야.','두 번째로요.',(80_000_000,3,None)),
    ('기간을 4년 또는 2년으로 잡아줘.','뒤 기간으로 해줘.',(100_000_000,2,None)),
    ('NOx 최소 200 또는 100kg으로 정해줘.','앞 목표로 해줘.',(100_000_000,3,.2)),
    ('NOₓ 최소 200 또는 100kg으로 정해줘.','두 번째 목표로요.',(100_000_000,3,.1)),
])
def test_short_ordered_reply_applies_the_original_choice_and_other_explicit_fields(question,reply,expected):
    from clicomap.dashboard.conversation_history import snapshot

    material=resources()
    held=ask(ready(material),question,material)
    restored=snapshot(held,{},held['messages'])['state']
    final=ask(restored,reply,material)
    assert not final['clarification'], diagnostic(final)
    request=final['result']['document']['request']
    assert (request['budget_krw'],request['years'],request['minimum_tonnes'].get('NOx'))==expected


def test_ordered_reply_requires_the_current_choices_and_their_original_order():
    import copy

    material=resources()
    start=ready(material)
    held=ask(start,'예산은 8천 또는 7천만원으로 잡아줘. 기간은 3 또는 2년으로요.',material)
    for invalid in ('세 번째로요.','둘 다 비교해줘.','두 번째 기간으로요.','두 번째로요. 예산은 8천만원으로 해줘.'):
        result=ask(held,invalid,material)
        assert result['result']==start['result'] and result['pending_recheck']==held['pending_recheck']
    reordered=copy.deepcopy(held)
    reordered['pending_recheck']['limit_options']['budget_million']['values'].reverse()
    assert ask(reordered,'두 번째로요.',material)['result']==start['result']
    partial=ask(held,'뒤 금액으로 해줘.',material)
    assert partial['result']==start['result'] and partial['pending_recheck']['keys']==['years']
    final=ask(partial,'앞 기간으로 해줘.',material)
    assert not final['clarification'] and final['result'], diagnostic(final)
    request=final['result']['document']['request']
    assert (request['budget_krw'],request['years'])==(70_000_000,3)

def test_disputed_reduction_preserves_independent_constraints_and_optimization_purpose(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.dashboard.conversation_history import snapshot
    from clicomap.reporting.calculation_record import build

    material = resources()
    start = ready(material)
    monkeypatch.setattr(provider,'request_json',lambda *a,**kw:pytest.fail('Unresolved or literal clarification is handled locally'))
    question = 'NOx 최소 100kg, NOx 최소 200kg입니다. PM2.5 최소 1kg도 적용하고 예산은 9천만원으로 바꿔줘.'
    options = dict(use_llm=True,config=object())
    pending = ask(start,question,material,**options)
    assert pending['result']==start['result'] and pending['pending_recheck']['keys']==['nox_minimum_tonnes']
    assert all(phrase in pending['clarification']['prompt'] for phrase in ('NOx','100kg','200kg'))
    assert pending['fields']['objective']=='max_reduction' and pending['fields']['budget_million']==90
    assert pending['fields']['pm25_minimum_tonnes']==pytest.approx(.001)
    stored = snapshot(pending,{},pending['messages'])['state']
    final = ask(stored,'0.15톤이요.',material,**options)
    assert not final['clarification'], diagnostic(final)
    request = final['result']['document']['request']
    assert (request['mode'],request['goal'],request['budget_krw'])==('max_reduction','NOx',90_000_000)
    assert request['minimum_tonnes']=={'NOx':pytest.approx(.15),'PM2.5':pytest.approx(.001)}
    inputs,equations,outputs = build(final['result'])
    proof = next(row.expression for row in inputs if row.label=='최소 순감축 목표')
    assert 'NOx 150kg 이상' in proof and 'PM2.5 1kg 이상' in proof
    assert all(any(row.label.startswith(species+' 감축') for row in equations) for species in ('NOx','PM2.5'))
    assert any(row.label=='NOx 조건부 최소 순감축' and '목표 150kg' in row.expression for row in outputs)


@pytest.mark.parametrize('statement,expected',[
    ('NOx 감축 목표 100kg이라고 했는데, 정정합니다. NOx 감축 목표는 200kg입니다.',.2),
    ('NOx 최소 100kg 말고 NOx 최소 200kg으로 해줘.',.2),
    ('NOx 감축 목표 100kg, NOx 감축 목표 0.1톤입니다.',.1),
    ('NOx 감축 목표 100킬로그램, NOx 감축 목표 0.1톤입니다.',.1),
])
def test_corrected_or_equal_reductions_are_applied_in_the_active_model(statement,expected):
    material = resources()
    final = ask(ready(material),statement,material)
    assert final['route']=='portfolio' and not final['clarification'], diagnostic(final)
    request = final['result']['document']['request']
    assert request['mode']=='max_reduction' and request['minimum_tonnes']=={'NOx':pytest.approx(expected)}


def test_reduction_quote_for_old_goal_is_rejected_and_emission_cap_stays_separate():
    from clicomap.assistant.extraction_grounding import grounded_numeric, repeated_limits

    wording = 'NOx 감축 목표 100kg이라고 했는데, 정정합니다. NOx 감축 목표는 200kg입니다.'
    assert not grounded_numeric('nox_minimum_tonnes',.1,'NOx 감축 목표 100kg',wording)
    assert grounded_numeric('nox_minimum_tonnes',.2,'NOx 감축 목표는 200kg',wording)
    assert repeated_limits('NOx 감축 목표 100kg, NOx 배출량 상한 200kg')=={}
    assert repeated_limits('2027년 NOx 감축 목표 100kg, 2028년 NOx 감축 목표 200kg')=={}


@pytest.mark.parametrize('target', ('NOx 목표만 200kg', 'NOx 감축 목표는 0.2톤'))
def test_named_budget_retention_allows_only_the_reduction_target_to_change(target):
    from clicomap.assistant.extraction_grounding import grounded_numeric

    material = resources()
    wording = f'예산은 그대로 두고 {target}으로 바꿔줘.'
    assert grounded_numeric('nox_minimum_tonnes', .2, target, wording)
    state = ask(ready(material), wording, material)
    assert state['result'] and not state['clarification'], diagnostic(state)
    request = state['result']['document']['request']
    assert (request['region'], request['years'], request['budget_krw']) == ('11680', 3, 100_000_000)
    assert request['minimum_tonnes'] == {'NOx': pytest.approx(.2)}


@pytest.mark.parametrize('financial_phrase', ['전체 사업비', '구비만'])
def test_unavailable_cost_boundary_is_not_silently_replaced_with_subsidy(financial_phrase):
    material = resources()
    state = ask(new_state(), f'서울 강남구 3년 {financial_phrase} 예산1억원으로 NOx를 가장 많이 줄이는 정책 조합', material)
    assert not state['result'] and state['route'] == 'portfolio', diagnostic(state)
    assert '합산 공공지원금 예산으로 검토' in state['clarification']['choices'], diagnostic(state)
    state = ask(state, CONFIRM, material)
    assert not state['result'], diagnostic(state)
    assert '합산 공공지원금 예산으로 검토' in state['clarification']['choices'], diagnostic(state)
    state = ask(state, '합산 공공지원금 예산으로 검토', material)
    if not state['result']:
        state = confirm(state, material)
    assert state['result']['document']['request']['budget_scope'] == 'public_support_reserve'


def test_short_unsupported_species_target_requires_effect_evidence_instead_of_zero():
    material = resources()
    state = ask(new_state(), 'NH3 최소100kg을 가장 적은 공공지원금으로 달성해줘', material)
    prompt(state, '시군구')
    state = ask(state, '서울 강남구', material)
    state = ask(state, '3년', material)
    state = ask(state, '예산1억원', material)
    assert state['route'] == 'portfolio' and not state['result'], diagnostic(state)
    assert '효과 근거' in state['clarification']['prompt'], diagnostic(state)
    assert state['fields']['nh3_minimum_tonnes'] == pytest.approx(.1)


def test_short_target_survives_ai_failure_and_recovers_with_local_replies(monkeypatch):
    def unavailable(*args, **kwargs):
        raise OSError('synthetic offline adapter; no network attempted')

    monkeypatch.setattr(conversation, 'llm_patch', unavailable)
    material = resources()
    state = ask(new_state(), TARGET, material, use_llm=True, config=object())
    prompt(state, '시군구')
    assert state['extraction']['interpreter'] == 'local_fallback'
    assert state['extraction']['failure_code'] == 'connection'
    assert state['extraction']['local_updates']['nox_minimum_tonnes'] == pytest.approx(.1)
    assert '로컬' in state['messages'][-1]['content']
    for text in ('서울 강남구', '3년', '1억원'):
        state = ask(state, text, material, use_llm=True, config=object())
        assert state['route'] == 'portfolio', diagnostic(state)
    state = confirm(state, material)
    assert state['result']['document']['request']['mode'] == 'min_cost'
    assert state['result']['document']['request']['minimum_tonnes']['NOx'] == pytest.approx(.1)


def test_short_context_update_survives_ai_failure_without_erasing_supported_conditions(monkeypatch):
    material = resources()
    state = ready(material)

    def unavailable(*args, **kwargs):
        raise ValueError('synthetic invalid response; no network attempted')

    monkeypatch.setattr(conversation, 'llm_patch', unavailable)
    state = ask(state, '예산은 5천만원으로 줄여줘', material, use_llm=True, config=object())
    assert state['result'], diagnostic(state)
    assert state['extraction']['interpreter'] == 'local_fallback'
    request = state['result']['document']['request']
    assert (request['region'], request['years'], request['budget_krw'], request['goal']) == ('11680', 3, 50_000_000, 'NOx')
    assert state['result']['document']['candidates'][0]['quantities'] == [3, 4]
