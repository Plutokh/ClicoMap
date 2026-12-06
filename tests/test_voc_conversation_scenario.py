from copy import deepcopy
import csv
import io
import json

import pytest

from clicomap.assistant.conversation import new_state,respond,exports
from clicomap.data_access.voc import load_voc


QUESTION='VOC 용제 기준 사용량1000L, 대안 사용량1200L, 기존 함유량300g/L 대안 함유량100g/L'
PAINT_QUESTION=('VOC 도료 기준 모노탄 1액형 노출방수재 플러스 사용량 1000L, '
                '대안 숲으로슁글방수재 사용량 1000L로 비교해줘.')
PAINT_BASIS='사용량은 각 시험성적서와 같은 조제 상태의 부피 기준'


def ask(s,text,**kwargs):
    return respond(s,text,dict(regions=[],capss=None,versions={},voc=load_voc()),today='2026-11-04',**kwargs)


def test_existing_and_new_solvents_stay_in_the_material_balance():
    from clicomap.assistant.pathway_conversation import recognizes

    first=('인천 자동차 정비소 도장실 월간 점검표에 넣으려고 합니다. 같은 한 달 동안 기존 용제를 쓴 경우와 '
           '신규 용제를 쓴 경우 공기 중으로 나가는 VOC 양을 kg으로 비교해 주세요. 사용량은 기존 900L, '
           '신규 1,050L이고 VOC 함유량은 기존 420g/L, 신규 180g/L입니다. '
           '공기배출분율은 기존 75%, 신규 65%로 가정합니다. 용제를 바꾸면 몇 kg, 몇 % 줄어드나요?')
    region=[dict(code='28200',name='인천광역시 남동구')]
    resources=dict(regions=region,voc=load_voc())
    initial=respond(None,first,resources,today='2026-11-04')
    assert initial['route']=='voc' and initial['result'],initial['clarification']
    assert initial['result']['document']['result']['conditional_air_voc_change_kg']==pytest.approx(160.65)
    wording='납품사 성적서가 정정됐어요. 신규 용제의 VOC 함유량을 220g/L로 바꿔 다시 계산해 주세요.'
    updated=respond(initial,wording,resources,today='2026-11-04')
    assert updated['route']=='voc' and updated['result'],updated['clarification']
    old,new=(state['result']['document']['request']['segments'][0] for state in (initial,updated))
    assert old['policy_content']==180 and new=={**old,'policy_content':220}
    assert updated['result']['document']['result']['conditional_air_voc_change_kg']==pytest.approx(133.35)
    assert recognizes('기존 보일러는 유지하고 신규 보일러는 20대를 지원하려고 합니다.')
    assert recognizes('기존 도료와 신규 도료를 비교하고 연차별 전환 계획을 검토해 주세요.')


@pytest.mark.parametrize('fraction_reply', [
    '기존과 신규 모두 공기배출분율 80%로 계산해줘.',
    '둘 다 80%요.',
    '기존과 신규 80%로 계산해줘.',
])
def test_home_example_keeps_voc_scope_when_only_air_fraction_is_supplied(monkeypatch, fraction_reply):
    from clicomap.assistant import provider
    from clicomap.dashboard.policy_workbench import EXAMPLES

    calls = []

    def confirm(_prompt, payload, _schema, **_):
        calls.append(payload['source_inputs'])
        return {'input_ids': [row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider, 'request_json', confirm)
    resources = dict(regions=[dict(code='28200', name='인천광역시 남동구')], voc=load_voc())
    question = dict(EXAMPLES['효과 계산'])['자동차 도장용 도료의 VOC']
    initial = respond(None, question, resources)
    assert initial['route'] == 'voc'
    assert initial['result']['document']['result']['conditional_air_voc_change_kg'] is None

    answered = respond(initial, fraction_reply, resources, use_llm=True, config=object())
    assert answered['route'] == 'voc' and answered['clarification'] is None
    assert answered['fields'] == {**initial['fields'], 'base_airborne': 80, 'policy_airborne': 80}
    assert answered['extraction']['interpreter'] == 'compatible_llm'
    assert {row['key'] for row in calls[0]} == {'base_airborne', 'policy_airborne'}
    assert answered['result']['document']['result']['conditional_air_voc_change_kg'] == 216

    revised = respond(answered, '신규 도료 사용량만 1,500L로 바꿔줘.', resources, use_llm=True, config=object())
    before, after = (item['result']['document']['request']['segments'][0] for item in (answered, revised))
    assert after == {**before, 'policy_quantity': 1500}
    assert revised['result']['document']['result']['conditional_air_voc_change_kg'] == 144


def test_currently_used_solvent_stays_distinct_after_mentioning_the_new_product():
    first = ('지금 간판 만들 때 쓰는 용제 대신 견적 받은 새 용제로 바꾸면 공기로 나가는 VOC가 얼마나 줄까요? '
             '지금 쓰는 건 720 L에 VOC 360 g/L이고 공기 중 배출률을 75%로 봅니다. '
             '새 제품은 810 L를 쓰고 VOC는 140 g/L, 공기 중 배출률은 60%로 봅니다. '
             '견적 회의에서 볼 수 있게 두 제품의 배출량과 차이를 비교해 주세요.')
    state = ask(None, first)
    assert state['route'] == 'voc' and state['result'], state['clarification']
    doc = state['result']['document']
    assert doc['result']['base_conditional_air_voc_kg'] == pytest.approx(194.4)
    assert doc['result']['policy_conditional_air_voc_kg'] == pytest.approx(68.04)
    updated = ask(state, '견적서의 새 제품 VOC가 175 g/L로 정정됐어요. 그 함량만 바꿔 다시 계산해 주세요.')
    assert updated['result'], updated['clarification']
    next_doc = updated['result']['document']
    assert next_doc['request']['segments'][0] == {**doc['request']['segments'][0], 'policy_content': 175}
    assert next_doc['result']['policy_conditional_air_voc_kg'] == pytest.approx(85.05)


def test_named_paint_reference_requires_matching_volume_and_keeps_air_release_separate():
    from clicomap.assistant.structured_retry import checklist
    from clicomap.reporting.worked_model import substitutions

    pending=ask(None,'공공청사 실내 도료의 함유 VOC를 검토합니다. '+PAINT_QUESTION)
    assert pending['result'] is None and '증류수' in pending['clarification']['prompt']
    rows={field.key:(value,status) for field,value,status in checklist(pending,[])}
    assert rows['base_content']==(30,'공개 시험 참고값 · 부피 기준 확인 필요')
    assert not ask(pending,'희석 전 제품 부피 기준입니다.')['result']

    state=ask(pending,PAINT_BASIS)
    result=state['result']
    assert [metric['value'] for metric in result['metrics']]==[30,23,None]
    assert result['document']['result']['ambient_pm25_change_ug_m3'] is None
    assert result['document']['request']['segments'][0]['evidence']=='대용값'
    inputs,steps,outputs=substitutions(result)
    assert 'TAK-2024-047080' in next(row.expression for row in inputs if row.label=='기준 함유 VOC')
    assert '1,000 × 23 ÷ 1,000' in steps[1].expression and outputs[-1].expression=='7 kg'
    html=exports(result)['html']
    assert all(value in html for value in ('공개 시료 시험값을 현장에 대용','TAK-2024-052375','2024-04-25'))
    continued=ask(state,'양쪽 공기배출분율 80%로 계산해줘.')
    assert continued['result']['metrics'][-1]['value']==pytest.approx(5.6)


def test_paint_reference_changes_are_scoped_and_direct_content_overrides_reference():
    state=ask(ask(None,PAINT_QUESTION),PAINT_BASIS)
    state=ask(state,'양쪽 공기배출분율 80%로 계산해줘.')
    state=ask(state,'대안 함유량 20g/L로 바꿔줘.')
    assert 'policy_content_ref' not in state['fields']
    assert state['result']['metrics'][1]['value']==20
    state=ask(state,'대안 숲으로퍼티(내부용)으로 바꿔줘.')
    assert state['result'] is None and state['fields']['base_airborne']==80
    assert 'policy_airborne' not in state['fields'] and 'policy_content' not in state['fields']
    state=ask(state,PAINT_BASIS)
    assert [metric['value'] for metric in state['result']['metrics']]==[30,27,None]
    state=ask(state,'대안 내츄럴듀프리코트수성결로보완용도료로 바꿔줘.')
    assert state['result'] is None and state['fields']['policy_content_ref']=='natural-dew-precoat'
    assert ask(state,PAINT_BASIS)['result']['metrics'][1]['value']==23


def test_unmatched_paint_name_and_mass_units_do_not_get_a_volume_reference():
    unknown=ask(None,PAINT_QUESTION.replace('숲으로슁글방수재','일반 수성 도료'))
    assert unknown['fields']['base_content_ref']=='monotan-plus'
    assert 'policy_content_ref' not in unknown['fields']
    assert not ask(unknown,PAINT_BASIS)['result']
    mass=ask(None,PAINT_QUESTION.replace('1000L','1000kg'))
    assert not ask(mass,PAINT_BASIS)['result']


def test_steel_coating_samples_follow_model_name_and_preparation_volume():
    question = ('교량 강재 도료의 VOC를 비교해줘. 기준 dhdc-1800bg 사용량 2000L, '
                '대안 수용성 애니탄 BG 사용량 1500L.')
    pending = ask(None,question)
    assert pending['result'] is None
    assert '액상 주제:분말 1:1.8 질량비' in pending['clarification']['prompt']
    assert '주제:경화제 5.5:1 질량비' in pending['clarification']['prompt']
    assert ask(pending,'사용량은 희석 전 제품 부피 기준입니다.')['result'] is None
    result = ask(pending,PAINT_BASIS)['result']
    assert [metric['value'] for metric in result['metrics']] == [972,67.5,None]
    assert result['document']['request']['segments'][0]['evidence']=='대용값'
    assert 'TAK-2024-180227' in exports(result)['html']
    assert 'TAK-2024-025115' in exports(result)['html']
    unmatched = ask(None,question.replace('dhdc-1800bg','dhdc-1800bg-x'))
    assert 'base_content_ref' not in unmatched['fields']


def test_independent_usage_changes_the_mass_balance_and_air_fraction_is_not_invented():
    s=ask(new_state(),QUESTION);assert s['result'],s['clarification']
    x=s['result']['document']['result']
    assert (x['base_contained_voc_kg'],x['policy_contained_voc_kg'])==(300,120)
    assert x['conditional_air_voc_change_kg'] is None
    old=deepcopy(s['result']);s=ask(s,'양쪽 공기배출분율80%')
    assert s['result']['document']['result']['conditional_air_voc_change_kg']==144
    assert s['history'][-1]['result']==old
    s=ask(s,'대안 사용량을1500L로 바꿔줘')
    assert s['result'] and s['result']['document']['result']['conditional_air_voc_change_kg']==120
    out=exports(s['result']);assert json.loads(out['json'])==s['result']
    csv_text=out['csv'].decode('utf-8-sig')
    assert '1500' in out['html'] and '대안 용제 사용량' in csv_text and '1500' in csv_text
    rows=list(csv.reader(io.StringIO(csv_text)))
    row=next(row for row in rows if row[0]==json.dumps({'text':'기준 함유VOC'},ensure_ascii=False))
    assert json.loads(row[2])=={'text':'kg'}


def test_uncontrolled_coating_reference_fills_only_missing_fractions_and_keeps_provenance():
    from clicomap.assistant.structured_retry import checklist
    from clicomap.assistant.voc_intake import AIR_REFERENCE_CHOICE
    from clicomap.reporting.calculation_record import build
    from clicomap.reporting.worked_model import substitutions

    state = ask(None, '표면 도장 ' + QUESTION)
    assert state['result']['metrics'][-1]['value'] is None
    state = ask(state, AIR_REFERENCE_CHOICE)
    assert state['result']['metrics'][-1]['value'] == 180
    state = ask(state, '대안 공기배출분율을 60%로 바꿔줘.')
    result = state['result']
    inputs, equations, outputs = build(result, worked=substitutions(result))
    assert sum('EPA AP-42' in row.expression for row in inputs) == 1
    assert any('120 × 0.6' in row.expression for row in equations)
    assert '228 kg' in outputs[-1].expression
    assert '표 4.2.2.1-1' in exports(result)['html']
    assert result['document']['result']['ambient_pm25_change_ug_m3'] is None
    rows = {field.key:(value, status) for field, value, status in checklist(state, [])}
    assert rows['base_airborne'] == (100, '공개 참고값 · 무방지 도장 가정')
    assert rows['policy_airborne'] == (60, '사용자 입력')
    state = ask(state, '공개 참고값은 빼고 계산해줘.')
    assert state['result']['metrics'][-1]['value'] is None
    assert 'base_airborne' not in state['fields'] and state['fields']['policy_airborne'] == 60


def test_uncontrolled_coating_reference_is_inapplicable_to_controlled_or_noncoating_processes():
    from clicomap.assistant.voc_intake import AIR_REFERENCE_CHOICE, air_release_reference

    assert air_release_reference('앞으로 대안에 회수 설비를 설치하겠습니다.', continuation=True) == 'off'
    assert air_release_reference('양쪽 도장에 방지장치가 없는지 확인한 뒤 참고값을 적용해야 하나요?') is None
    assert air_release_reference('양쪽 도장 중 기준만 방지시설이 없다고 가정하고 참고값 적용') is None
    assert air_release_reference('양쪽 도장 방지장치는 없다고 가정하되 대안은 회수 설비를 가동 중입니다.') is None
    printing = ask(None, '인쇄 공정 ' + QUESTION)
    assert ask(printing, AIR_REFERENCE_CHOICE)['result']['metrics'][-1]['value'] is None
    measured = ask(None, '실측만 사용해줘. 표면 도장 ' + QUESTION)
    held = ask(measured, AIR_REFERENCE_CHOICE)
    assert held['result'] is None and held['fields']['evidence_preference'] == 'observed_only'


def test_fixed_coating_goal_can_confirm_the_reference_instead_of_entering_two_percentages():
    from clicomap.assistant.voc_intake import AIR_REFERENCE_CHOICE

    pending = ask(None, '표면 도장 ' + QUESTION + '. VOC 최소 150kg 감축 가능한가요?')
    assert pending['route'] == 'voc'
    assert AIR_REFERENCE_CHOICE in pending['clarification']['choices']
    evaluated = ask(pending, AIR_REFERENCE_CHOICE)
    assert evaluated['result']['tables']['명시 목표의 판정'][0]['판정'] == '조건부 충족'


def test_only_one_side_usage_never_populates_the_other_side():
    s=ask(new_state(),QUESTION.replace('대안 사용량1200L, ',''))
    assert not s['result'] and '대안 용제 사용량' in s['clarification']['prompt']
    assert s['fields']['base_quantity']==1000 and 'quantity' not in s['fields']
    s=ask(s,'대안 사용량1200L');assert s['result'],s['clarification']


def test_one_quantity_explicitly_used_by_each_keeps_baseline_on_a_side_edit():
    from clicomap.reporting.calculation_record import build
    from clicomap.reporting.worked_model import substitutions

    opening='기존 도료 450g/L, 대안 도료 180g/L를 각각 1,000L 쓴다고 가정합니다.'
    state=ask(new_state(),opening+' 각각의 함유 VOC를 kg으로 계산해주세요.')
    assert state['fields']['quantity']==1000 and 'policy_quantity' not in state['fields']
    state=ask(state,'대안 도료 사용량만 1,200L로 변경할게요.')
    result=state['result']
    values=result['document']['result']
    assert (values['base_contained_voc_kg'],values['policy_contained_voc_kg'])==(450,216)
    assert any('1,200 × 180' in row.expression for row in build(result,worked=substitutions(result))[1])
    state=ask(new_state(),opening+' 기준 배출분율 70%, 대안 50%면 공기 방출 차이는 얼마인가요?')
    assert state['result']['document']['result']['conditional_air_voc_change_kg']==225


def test_g_per_l_and_usage_volume_wait_for_a_matching_basis_before_calculation():
    from clicomap.reporting.calculation_record import build
    from clicomap.reporting.worked_model import substitutions

    opening = '기존 도료 450g/L, 대안 도료 180g/L를 각각 1,000L 쓴다고 가정합니다.'
    pending = ask(None,opening+' g/L가 제품 부피 기준인지 희석한 뒤의 부피 기준인지 확인해야 하나요?')
    assert not pending['result'] and pending['fields']['quantity']==1000
    fractions = ask(pending,'기준 배출분율 70%, 대안 배출분율 50%로 계산해줘.')
    assert not fractions['result'] and fractions['fields']['policy_airborne']==50
    confirmed = ask(fractions,'희석 전 제품 부피 기준입니다.')
    result = confirmed['result']
    assert '희석 전 제품 부피 기준' in result['summary']
    assert result['document']['result']['conditional_air_voc_change_kg']==225
    inputs, equations, outputs = build(result,worked=substitutions(result))
    assert all('희석 전 제품 부피' in row.expression for row in inputs if row.label in ('기준 함유 VOC','대안 함유 VOC'))
    assert any('1,000 × 450 ÷ 1,000' in row.expression for row in equations)
    assert '225 kg' in outputs[-1].expression


def test_mixed_product_and_diluted_volume_requires_fresh_values_on_the_same_basis():
    pending = ask(None,QUESTION+' 함유량은 원액 기준이고 사용량은 희석액 기준입니다.')
    assert not pending['result'] and pending['fields']['voc_volume_ref']=='mismatch'
    assert not ask(pending,'둘 다 원액 기준입니다.')['result']
    matched = ask(pending,'함유량과 사용량 모두 희석 후 혼합액 부피 기준입니다. '
                  '기준 사용량2000L, 대안 사용량2400L, 기준 함유량150g/L, 대안 함유량50g/L.')
    assert matched['fields']['voc_volume_ref']=='mixture'
    values = matched['result']['document']['result']
    assert (values['base_contained_voc_kg'],values['policy_contained_voc_kg'])==(300,120)


def test_unspecified_side_edit_asks_then_accepts_explicit_side_or_both():
    s=ask(new_state(),QUESTION)
    s=ask(s,'사용량1500L로 바꿔줘')
    assert not s['result'] and '어느 쪽' in s['clarification']['prompt']
    assert s['fields']['base_quantity']==1000 and s['fields']['policy_quantity']==1200
    s=ask(s,'대안 사용량1500L');assert s['result'],s['clarification']
    s=ask(s,'양쪽 사용량2000L');assert s['result'],s['clarification']
    x=s['result']['document']['result'];assert (x['base_contained_voc_kg'],x['policy_contained_voc_kg'])==(600,200)
    assert 'base_quantity' not in s['fields']


@pytest.mark.parametrize('text',[
    'VOC 용제 사용량100kg 기존 함유량300g/L 대안 함유량100g/L',
    'VOC 용제 사용량100L 기존 함유량30질량% 대안 함유량10질량%',
    'VOC 용제 사용량100L 기존 함유량30질량% 대안 함유량100g/L',
    QUESTION+' 대안 사용량1400L'])
def test_conflicting_units_or_two_values_do_not_produce_a_result(text):
    s=ask(new_state(),text);assert not s['result'] and s['clarification']


def test_mass_system_and_unit_change_do_not_reinterpret_old_volume_contents():
    s=ask(new_state(),'VOC 용제 사용량100kg 기존 함유량30질량% 대안 함유량10질량% 양쪽 공기배출분율50%')
    assert s['result'] and s['result']['document']['result']['conditional_air_voc_change_kg']==10
    s=ask(s,'사용량100L 함유량은g/L로 바꿔줘')
    assert not s['result'] and '단위체계' in s['clarification']['prompt']
    s=ask(s,'기존 함유량300g/L 대안 함유량100g/L')
    assert s['result'],s['clarification']
    assert s['result']['document']['result']['conditional_air_voc_change_kg']==10


def test_budget_cannot_be_ignored_and_partial_scope_is_explicit():
    s=ask(new_state(),QUESTION+' 예산1억원')
    assert not s['result'] and '투자 가능성' in s['clarification']['prompt']
    s=ask(s,'전체 사업비 판단과 별도로 VOC 물질수지만 비교')
    assert s['result'],s['clarification']
    assert s['fields']['budget_million']==100 and '실행 가능성과 별도' in s['result']['summary']


def test_air_target_requires_both_fractions_and_failure_survives_exports():
    s=ask(new_state(),QUESTION+' VOC 최소200kg 감축')
    assert not s['result'] and '공기배출분율' in s['clarification']['prompt']
    s=ask(s,'양쪽 공기배출분율80%')
    assert s['result'],s['clarification']
    assert s['result']['tables']['명시 목표의 판정'][0]['판정']=='미충족'
    assert '미달' in s['result']['summary'] and '명시 목표의 판정' in exports(s['result'])['html']
    s=ask(s,'VOC 최소100kg 감축')
    assert s['result'] and s['result']['tables']['명시 목표의 판정'][0]['판정']=='조건부 충족'


def test_pm_target_cannot_be_replaced_with_contained_voc_change():
    s=ask(new_state(),QUESTION+' PM2.5도 증가하면 안 돼')
    assert not s['result'] and s['fields']['pm25_minimum_tonnes']==0
    s=ask(s,'양쪽 공기배출분율80%')
    assert not s['result'] and '다른 물질' in s['clarification']['prompt']


def test_invalid_fraction_edits_stay_unresolved_until_every_bad_side_is_corrected():
    s=ask(new_state(),QUESTION+' 양쪽 공기배출분율80%')
    s=ask(s,'양쪽 공기배출분율110%')
    assert not s['result'] and s.get('pending_recheck')
    s=ask(s,'대안 사용량1500L');assert not s['result']
    s=ask(s,'기준 공기배출분율60%');assert not s['result']
    assert s['pending_recheck']['keys']==['policy_airborne']
    s=ask(s,'대안 공기배출분율40%')
    assert s['result'],s['clarification']
    assert s['result']['document']['result']['conditional_air_voc_change_kg']==120


def test_voc_ai_audits_roles_and_units_in_reversed_natural_language(monkeypatch):
    from clicomap.assistant import provider

    text = ('새 페인트는 1,200리터를 쓰고 VOC 함량은 200 g/리터, 대기로 나가는 비율은 50%입니다. '
            '기존 페인트는 1,000리터를 쓰고 500 g/리터 중 80%가 공기 중으로 배출됩니다.')
    proposals = [('policy_quantity', 1200, '1,200리터'), ('base_quantity', 1000, '1,000리터'),
                 ('policy_content', 200, '200 g/리터'), ('base_content', 500, '500 g/리터'),
                 ('base_airborne', 80, '80%'), ('policy_airborne', 50, '50%')]

    def extract(_, payload, schema, **kwargs):
        assert payload['question'] == text
        candidates = payload['source_inputs']
        assert {(row['key'], row['value'], row['quote']) for row in candidates} == set(proposals)
        return {'input_ids': [row['id'] for row in candidates]}

    monkeypatch.setattr(provider, 'request_json', extract)
    state = ask(new_state(), text, config=object(), use_llm=True)
    assert state['extraction']['interpreter'] == 'compatible_llm'
    assert all(proposal['status'] == 'accepted' for proposal in state['extraction']['proposals'])
    assert state['result']['document']['result']['conditional_air_voc_change_kg'] == 280


def test_voc_ai_cannot_invent_a_new_side_or_input(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.grounded_reply import applied_ai_inputs

    def mock_updates(*args, **kwargs):
        return {'input_ids': ['made_up']}

    monkeypatch.setattr(provider, 'request_json', mock_updates)
    prior = ask(new_state(), QUESTION+' 기준 공기배출분율80% 대안 공기배출분율50%')
    state = ask(prior, '대안 공기배출분율80%', config=object(), use_llm=True)
    assert state['result'] is None and state['fields'] == prior['fields']
    assert state['extraction']['interpreter'] == 'llm_rejected' and applied_ai_inputs(state) == 0


@pytest.mark.parametrize('first_selection', [[], ['input_1']])
def test_voc_shared_input_retries_omission_and_applies_both_sides(monkeypatch, first_selection):
    from clicomap.assistant import provider
    from clicomap.assistant.grounded_reply import applied_ai_inputs

    calls = []

    def mock_updates(_, payload, schema, **kwargs):
        calls.append(payload)
        return {'input_ids': [item['id'] for item in payload['source_inputs']] if len(calls) > 1 else first_selection}

    monkeypatch.setattr(provider, 'request_json', mock_updates)
    prior = ask(new_state(), QUESTION+' 기준 공기배출분율80% 대안 공기배출분율50%')
    state = ask(prior, '양쪽 공기배출분율은 60%로 맞추고 함량은 유지해줘', config=object(), use_llm=True)
    assert '누락된 ID' in calls[1]['validation_feedback']
    assert {row['key'] for row in calls[0]['source_inputs']} == {'base_airborne', 'policy_airborne'}
    assert applied_ai_inputs(state) == 2
    assert state['result']['document']['result']['conditional_air_voc_change_kg'] == 108


def test_only_the_named_fraction_changes_and_a_missing_role_prompts():
    state = ask(new_state(), QUESTION+' 공기배출분율은 둘 다 80퍼센트')
    state = ask(state, '대안 공기배출분율만 50%로 바꿔줘')
    assert state['fields']['base_airborne'] == 80 and state['fields']['policy_airborne'] == 50
    assert state['result']['document']['result']['conditional_air_voc_change_kg'] == 180
    state = ask(state, '대안 공기배출분율은 50%가 아니라 60%로 바꿔줘')
    assert state['fields']['base_airborne'] == 80 and state['fields']['policy_airborne'] == 60
    assert state['result']['document']['result']['conditional_air_voc_change_kg'] == 168
    state = ask(state, '공기배출분율 70%로 바꿔줘')
    assert state['result'] is None and '어느 쪽' in state['clarification']['prompt']


@pytest.mark.parametrize('shared_fraction', [
    '두 용제 모두 공기 배출분율은 75%로 봐 주세요.',
    '공기 배출분율은 두 제품 다 75퍼센트로 적용해 주세요.',
    '기존 용제와 대안 용제 모두 공기 방출률 75%예요.',
])
def test_named_shared_voc_fraction_is_applied_to_both_sides_in_the_first_question(monkeypatch, shared_fraction):
    from clicomap.assistant import provider
    from clicomap.assistant.grounded_reply import turn_extraction

    def confirm(_prompt, payload, _schema, **_):
        candidates = payload['source_inputs']
        fractions = {row['key']: row['value'] for row in candidates if row['key'].endswith('_airborne')}
        assert fractions == {'base_airborne': 75, 'policy_airborne': 75}
        return {'input_ids': [row['id'] for row in candidates]}

    monkeypatch.setattr(provider, 'request_json', confirm)
    question = ('도장 공정에서 용제를 바꾸면 공기 중으로 나가는 VOC가 얼마나 줄어요? '
                '기존 용제는 1,200 L에 320 g/L, 대안은 1,500 L에 140 g/L이고 ' + shared_fraction)
    state = ask(new_state(), question, config=object(), use_llm=True)
    extraction = turn_extraction(state)
    assert state['clarification'] is None and extraction['interpreter'] == 'compatible_llm'
    for key in ('base_airborne', 'policy_airborne'):
        assert extraction['ai_updates'][key] == extraction['applied_fields'][key] == 75
    assert state['result']['document']['result']['conditional_air_voc_change_kg'] == 130.5


def test_short_percentage_edits_use_the_confirmed_volume_context_only(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.grounded_reply import applied_ai_inputs

    def confirm(_prompt,payload,_schema,**_):
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',confirm)
    initial = ask(new_state(), QUESTION+' 공기배출분율은 둘 다 80퍼센트')
    both = ask(initial,'이번에는 둘 다 65%로 다시 계산해줘.',config=object(),use_llm=True)
    assert applied_ai_inputs(both)==2
    assert both['fields'] == {**initial['fields'],'base_airborne':65,'policy_airborne':65}
    assert both['result']['document']['result']['conditional_air_voc_change_kg']==117
    alternative = ask(initial,'대안 쪽만 65%로 바꾸면?',config=object(),use_llm=True)
    assert applied_ai_inputs(alternative)==1
    assert alternative['fields'] == {**initial['fields'],'policy_airborne':65}
    assert alternative['result']['document']['result']['conditional_air_voc_change_kg']==162
    mass = ask(new_state(), 'VOC 용제 사용량 1000kg 기존 함유량 20질량% 대안 함유량 10질량% 양쪽 공기배출분율 80%')
    assert mass['result']['document']['result']['conditional_air_voc_change_kg']==80
    held = ask(mass,'대안 쪽만 65%로 바꾸면?')
    assert held['fields']['policy_airborne']==80 and held['fields']['policy_content']==10


def test_paired_fraction_with_omitted_label_is_retained_while_waiting_for_content():
    first = ask(new_state(), '공장에서 기존 도료 1,200L와 대안 도료 950L를 사용합니다. '
                '기존 배출분율 70%, 대안 50%를 적용한 경우 대기 방출 변화도 계산해주세요.')
    assert first['fields']['base_airborne'] == 70 and first['fields']['policy_airborne'] == 50
    assert first['result'] is None and '함유량' in first['clarification']['prompt']
    from clicomap.dashboard.policy_workbench import context_facts

    assert dict(context_facts(first, [])) == {'기준 도료·용제': '사용량 1,200 L · 공기배출분율 70%',
                                            '대안 도료·용제': '사용량 950 L · 공기배출분율 50%'}
    calculated = ask(first, '기존 함유량 420g/L, 대안 175g/L예요')
    assert calculated['result']['document']['result']['conditional_air_voc_change_kg'] == pytest.approx(269.675)


def test_quantity_change_with_named_alternative_keeps_the_saved_baseline():
    first = ask(new_state(), '대안 장비의 연간 용제 사용량이 600L에서 350L로 바뀔 때 VOC 물질수지를 보여주세요.')
    assert first['fields']['base_quantity'] == 600 and first['fields']['policy_quantity'] == 350
    state = ask(first, '함유량은 기존과 대안 모두 300g/L입니다.')
    assert state['result']['document']['result']['base_contained_voc_kg'] == 180
    assert state['result']['document']['result']['policy_contained_voc_kg'] == 105
    state = ask(state, '대안 사용량을 350L에서 400L로 바꿔주세요.')
    assert state['fields']['base_quantity'] == 600 and state['fields']['policy_quantity'] == 400
    state = ask(state, '대안 함유량 300g/L에서 250g/L로 바꿔주세요.')
    assert state['fields']['base_content'] == 300 and state['fields']['policy_content'] == 250


def test_mixed_voc_units_answer_the_density_question_instead_of_opening_budget_plans():
    first = ask(new_state(), '공장에서 기존 도료 1,200L와 대안 도료 950L를 사용합니다. '
                '납품서에 g/L와 질량%가 섞여 있을 때 필요한 변환 입력은 뭐예요?')
    assert first['route'] == 'voc' and first['result'] is None
    assert '제품별 밀도(kg/L)' in first['clarification']['prompt']
    assert '질량% = 함유량(g/L) ÷ (10 × 밀도(kg/L))' in first['clarification']['prompt']


def test_mixed_content_uses_only_the_missing_product_density_then_replays_the_raw_record():
    from clicomap.assistant.conversation_models import validate_result
    from clicomap.reporting.calculation_record import build

    state=ask(None,'공장에서 기존 도료 1,200L와 대안 도료 950L를 사용합니다. '
                   '납품서에 g/L와 질량%가 섞여 있을 때 필요한 변환 입력은 뭐예요?')
    state=ask(state,'기준 함유량 420g/L이며 대안 함유량 15질량%입니다.')
    assert state['pending_recheck']['keys']==['policy_density']
    assert 'base_density' not in state['fields']
    state=ask(state,'1.25kg/L입니다.')
    record=validate_result(state['result'])
    assert record['document']['result']['policy_contained_voc_kg']==178.125
    assert record['document']['result']['conditional_air_voc_change_kg'] is None
    inputs,equations,outputs=build(record)
    assert [r.label for r in inputs]==[r.label for r in equations]==[r.label for r in outputs]
    assert '(950 × 1.25) × 15 ÷ 100 ≈ 178.125 kg' in [r.expression for r in equations]
    assert '950 L · 밀도 1.25 kg/L → 1,187.5 kg' in inputs[1].expression
    state=ask(state,'기준 공기배출분율 70%, 대안 공기배출분율 50%.')
    result=validate_result(state['result'])['document']['result']
    assert result['conditional_contained_voc_change_kg']==325.875
    assert result['conditional_air_voc_change_kg']==pytest.approx(263.7375)
    second=ask(state,'대안 함유량을 15질량%에서 14질량%로 바꿔주세요.')
    assert second['fields']['base_content_basis']=='volume'
    assert second['fields']['policy_density']==1.25
    assert second['result']['document']['result']['policy_contained_voc_kg']==166.25


def test_density_conversion_is_bidirectional_and_a_matching_use_unit_resolves_it():
    first=ask(None,'VOC 도료 기준 사용량 1440kg, 대안 사용량 950kg. '
                     '기준 함유량 420g/L, 대안 함유량 15질량%.')
    assert first['pending_recheck']['keys']==['base_density']
    converted=ask(first,'기준 제품 밀도 1200kg/m³.')
    assert converted['result']['document']['result']['base_contained_voc_kg']==504
    direct=ask(first,'기준 사용량 1200L.')
    assert direct['result']['document']['result']['base_contained_voc_kg']==504
    assert 'base_density' not in direct['fields']


def test_density_range_reasks_and_keeps_units_after_invalid_content_edit():
    state=ask(None,'VOC 도료 기준 사용량 1000L, 대안 사용량 950L. 기준 함유량 420g/L, 대안 함유량 15질량%.')
    ambiguous=ask(state,'대안 밀도 1.1~1.4kg/L입니다.')
    assert ambiguous['result'] is None and 'policy_density' not in ambiguous['fields']
    assert '적용값을 하나' in ambiguous['clarification']['prompt']
    revised=ask(ask(None,QUESTION),'대안 함유량 -10질량%로 바꾸고 기준 공기배출분율 70%.')
    assert revised['fields']['voc_basis']=='volume' and revised['fields']['policy_content']==100
    assert revised['fields'].get('policy_content_basis') in (None,'volume')


@pytest.mark.parametrize('include_hint',[False,True])
def test_old_contained_only_voc_record_replays_with_its_own_summary(include_hint):
    from clicomap.assistant.conversation_models import validate_result, voc

    question='표면 도장 '+QUESTION
    state=ask(None,question)
    historic=voc(state['fields'],{'voc':load_voc()},question,'2026-11-04',
                 presentation_version=1,include_air_reference_hint=include_hint)
    assert 'presentation_version' not in historic['adapter_request']
    assert validate_result(historic)==historic
