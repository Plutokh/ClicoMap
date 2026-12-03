from copy import deepcopy
import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.grounded_reply import applied_ai_inputs
from clicomap.dashboard.conversation_history import HistoryStore, new_id
from clicomap.data_access.voc import load_voc


VOC = 'VOC 용제 기준 사용량 1,000L, 대안 사용량 1,200L, 기준 함유량 300g/L, 대안 함유량 100g/L.'
ANNUAL = '가축 분뇨 처리량을 계산해줘. 하루 6톤을 연 250일 처리하면 연간 총량은 얼마야?'
SHORE = ('부산 강서구입니다. 접안 중 450kW로 1,200시간 전기를 쓰는 선박을 검토합니다. '
         'kW와 kWh를 구분해서 필요한 총 전력량을 알려주세요.')
STACK_STANDARD = ('굴뚝 먼지 배출량을 비교해줘. 교체 전 농도 20 mg/S㎥, 교체 후 농도 8 mg/Sm³, '
                  '전 유량(산소보정 전) 300 S㎥/분, 후 유량(산소보정 전) 360 Sm3/min, 전 가동시간 4,000시간, 후 가동시간 5,000시간.')


def ask(state, question, **options):
    return respond(state,question,{'regions':[{'code':'26440','name':'부산광역시 강서구'}], 'voc':load_voc()},
                   today='2026-11-12', **options)


def test_edit_uses_the_latest_verified_value_and_preserves_the_other_side():
    opening = ask(None,VOC)
    before = deepcopy(opening)
    update = ask(opening,'대안 사용량만 절반으로 줄여줘.')
    assert opening==before
    assert update['fields']=={**before['fields'],'policy_quantity':600}
    assert update['history'][-1]['result']==before['result']
    assert update['extraction']['contextual_edit']['before']==1200
    again = ask(update,'그 값만 20% 늘려줘.')
    assert again['fields']=={**before['fields'],'policy_quantity':720}
    assert again['result']['metrics'][1]['value']==72
    assert again['messages'][-2]['content']=='그 값만 20% 늘려줘.'


@pytest.mark.parametrize('opening,wording,key,value',[
    (VOC,'기준 사용량은 그대로 두고 대안 사용량만 절반으로 줄여줘.','policy_quantity',600),
    (VOC,'대안 사용량은 절반으로, 기준 함유량은 유지해줘.','policy_quantity',600),
    (VOC,'기준 함유량은 유지하되 대안 사용량만 절반으로 줄여줘.','policy_quantity',600),
    (SHORE,'전기부하는 그대로 두고 사용시간만 절반으로 줄여줘.','hours',600),
    (ANNUAL,'일일 처리량은 유지한 채 연간 실제 가동일수만 절반으로 줄여줘.','annual_operating_days',125),
])
def test_named_keep_clauses_do_not_become_edits_or_confirmation_questions(monkeypatch,opening,wording,key,value):
    calls = []

    def confirm(_i,payload,_schema,**_opts):
        calls.append({row['key']:row['value'] for row in payload['source_inputs']})
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',confirm)
    start = ask(None,opening)
    state = ask(start,wording,use_llm=True,config=object())
    assert calls==[{key:value}] and state['fields']=={**start['fields'],key:value}
    assert not state['clarification'] and state['result']!=start['result']


@pytest.mark.parametrize('reply,expected',[
    ('기준 사용량은 유지해주세요.',{'base_quantity':1000,'policy_content':80}),
    ('기준 사용량 800L로 바꿔주세요.',{'base_quantity':800,'policy_content':80}),
])
def test_conflicting_keep_asks_about_only_the_ambiguous_field(monkeypatch,reply,expected):
    from clicomap.dashboard.conversation_history import snapshot

    calls = []

    def confirm(_i,payload,_schema,**_opts):
        calls.append({row['key']:row['value'] for row in payload['source_inputs']})
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',confirm)
    start = ask(None,VOC)
    options = dict(use_llm=True,config=object())
    held = ask(start,'기준 사용량은 그대로 두고, 기준 사용량을 절반으로 줄여줘. 대안 함유량만 20% 낮춰줘.',**options)
    assert not calls and held['result']==start['result'] and held['fields']==start['fields']
    assert held['input_disambiguation']['fields']==['base_quantity']
    assert '기준 사용량' in held['clarification']['prompt'] and '대안 함유량' not in held['clarification']['prompt']
    stored = snapshot(held,{},held['messages'])['state']
    result = ask(stored,reply,**options)
    assert calls==[expected] and result['fields']=={**start['fields'],**expected}
    assert not result['clarification'] and 'input_disambiguation' not in result


def test_ambiguous_edit_survives_reopening_without_replacing_the_saved_result(tmp_path):
    initial = ask(None,VOC)
    pending = ask(initial,'사용량만 절반으로 바꿔줘.')
    assert pending['result']==initial['result'] and pending['fields']==initial['fields']
    assert pending['input_disambiguation']['fields']==['base_quantity','policy_quantity']
    owner, thread = new_id(), new_id()
    store = HistoryStore(tmp_path/'history.sqlite3')
    store.save(owner,thread,pending,{},pending['messages'])
    saved = store.load(owner,thread)['state']
    selected = ask(saved,'두 번째로')
    assert 'input_disambiguation' not in selected
    assert selected['fields']=={**initial['fields'],'policy_quantity':600}


def test_bare_number_and_unit_fill_only_the_open_input():
    pending = ask(None,VOC.replace('대안 사용량 1,200L, ',''))
    assert pending['pending_recheck']['keys']==['policy_quantity']
    result = ask(pending,'1,200리터요.')
    assert result['fields']['policy_quantity']==1200 and result['fields']['base_quantity']==1000
    assert result['extraction']['contextual_edit']['operation']=='set'
    assert result['result']['metrics'][1]['value']==120


def test_shared_relative_handler_reuses_existing_domain_validation_and_calculation():
    annual = ask(ask(None,ANNUAL),'연간 실제 가동일수만 절반으로 바꿔줘.')
    assert annual['result']['document']['values']['annual_kg']==750_000
    assert annual['fields']['daily_throughput_kg']==6000
    fractional = ask(annual,'그 값만 반으로.')
    assert fractional['result']==annual['result'] and '정수' in fractional['clarification']['prompt']
    shore = ask(ask(None,SHORE),'사용시간만 절반으로.')
    assert shore['fields']['hours']==600 and shore['fields']['load']==450
    assert shore['result']['document']['results']=={'demand':270000}


def test_stack_operating_time_replay_preserves_basis_and_previous_calculation():
    from clicomap.reporting.calculation_record import build

    question = ('같은 굴뚝의 먼지 배출량을 비교해주세요. 교체 전 농도 18mg/m³, 교체 후 농도 7mg/m³, '
                '교체 전 유량 20,000m³/h, 교체 후 유량 24,000m³/h, 교체 전 가동시간 4,000시간, 교체 후 가동시간 5,000시간.')
    original = ask(ask(None,question),'네.')
    reduced = ask(original,'교체 후 가동시간만 절반으로 줄여줘.')
    assert reduced['fields']=={**original['fields'],'after_hours':2500}
    assert reduced['extraction']['applied_fields']=={'after_hours':2500}
    assert reduced['history'][-1]['result']==original['result']
    assert [item['value'] for item in reduced['result']['metrics']]==[1440,420,1020]
    assert build(reduced['result'])[1][1].expression=='7 × 24,000 × 2,500 ÷ 1,000,000'
    restored = ask(reduced,'이전 계산의 교체 후 가동시간으로 되돌려줘.')
    assert restored['fields']==original['fields']
    assert restored['extraction']['contextual_edit']['source_revision']==original['revision']


def test_stack_flow_can_be_entered_once_for_both_conditions():
    initial=ask(None,'울산 남구 공장의 집진기 교체 전후 굴뚝 먼지가 18에서 7mg/㎥가 됐어요. 가동시간이 다르면 감축량은 어떻게 구하죠?')
    supplied=ask(initial,'시험성적서에 교체 전과 교체 후 유량이 각각 5,000 m³/h로 나와요. 다음에는 가동일지에서 어떤 값을 찾아야 하나요?')
    assert supplied['fields']['before_flow']==supplied['fields']['after_flow']==5000
    assert '가동시간' in supplied['clarification']['prompt']
    supplied=ask(supplied,'교체 전 가동시간 1,000 h, 교체 후 가동시간 1,200 h입니다.')
    calculated=ask(supplied,'전후 농도와 유량의 온도·압력·수분·산소 기준이 같아요')
    rates=ask(calculated,'연간 먼지 배출량은 몇 퍼센트 줄었나요? 굴뚝 먼지 농도가 줄어든 비율과 구분해 주세요.')
    assert '53.3% 감소' in rates['result']['summary'] and '61.111%' in rates['result']['summary']


def test_stack_new_measurements_wait_once_and_keep_both_edited_values():
    from clicomap.assistant.stack_mass_question import BASIS_CONFIRMATION, CONFIRMED

    question = ('같은 굴뚝 먼지 배출량. 기준 농도 18mg/m³, 대안 농도 7mg/m³. 기준 유량 20,000m³/h, '
                '대안 유량 24,000m³/h. 기준 가동시간 4,000시간, 대안 가동시간 5,000시간.')
    original = ask(ask(None,question),CONFIRMED)
    pending = ask(original,'교체 후 농도를 6mg/m³로 바꾸고 후 유량은 20,000m³/h로 바꿔줘.')
    assert pending['result'] is None and pending['clarification']['choices']==[CONFIRMED]
    assert pending['extraction']['applied_fields']=={'after_concentration':6,'after_flow':20000}
    assert pending['pending_recheck']['origin']==BASIS_CONFIRMATION
    assert pending['fields']=={**{key:value for key,value in original['fields'].items() if key!='matched_basis'},
                              'after_concentration':6,'after_flow':20000}
    assert pending['history'][-1]['result']==original['result']
    confirmed = ask(pending,'네, 전후 같은 기준입니다.')
    assert [metric['value'] for metric in confirmed['result']['metrics']]==[1440,600,840]


def test_stack_rechecks_only_the_missing_side_or_ambiguous_edit_side():
    from clicomap.assistant.stack_mass_question import CONFIRMED

    pending = ask(None,'굴뚝 NOx 배출량. 전 농도 18mg/m³, 후 농도 7mg/m³. 전 유량 20,000m³/h. '
                       '전 가동시간 4,000시간, 후 가동시간 5,000시간.')
    assert pending['pending_recheck']['keys']==['after_flow']
    complete = ask(pending,'24,000㎥/h요.')
    assert complete['fields']['after_flow']==24000 and complete['clarification']['choices']==[CONFIRMED]
    calculated = ask(complete,CONFIRMED)
    ambiguous = ask(calculated,'농도만 20% 낮춰줘.')
    assert ambiguous['result']==calculated['result']
    assert ambiguous['input_disambiguation']['fields']==['before_concentration','after_concentration']
    redirected = ask(ambiguous,'교체 후')
    assert redirected['fields']['after_concentration']==5.6 and redirected['fields']['before_concentration']==18
    assert redirected['clarification']['choices']==[CONFIRMED]


def test_stack_disallows_value_restore_from_a_different_facility():
    from clicomap.assistant.stack_mass_question import CONFIRMED

    first = ('울산 울주군 굴뚝 NOx 배출량. 전 농도 18mg/m³, 후 농도 7mg/m³. 전 유량 20,000m³/h, '
             '후 유량 24,000m³/h. 전 가동시간 4,000시간, 후 가동시간 5,000시간.')
    old = ask(ask(None,first),CONFIRMED)
    second = '새 질문입니다. '+first.replace('울산 울주군','부산 강서구').replace('5,000','2,500')
    current = ask(ask(old,second),CONFIRMED)
    retained=ask(current,f'계산 #{old["revision"]}의 교체 후 가동시간을 가져와줘.')
    assert retained['result']==current['result'] and retained['fields']==current['fields']
    assert '같은 굴뚝의 검토 기록인지 확인할 수 없습니다' in retained['clarification']['prompt']


def test_stack_standard_flow_keeps_raw_input_in_audited_calculation_and_report():
    from clicomap.assistant.conversation import exports
    from clicomap.assistant.conversation_models import validate_result
    from clicomap.reporting.calculation_record import build

    pending = ask(None,STACK_STANDARD)
    assert pending['route']=='stack_mass' and pending['result'] is None
    result = ask(pending,'네, 양쪽 같은 기준입니다.')['result']
    validate_result(result)
    assert result['adapter_request']['fields']['before_flow']==300
    assert result['adapter_request']['fields']['before_flow_unit']=='Sm³/min'
    assert result['inputs'][1]['unit']=='Sm³/min' and result['inputs'][1]['value']==300
    assert [metric['value'] for metric in result['metrics']]==[1440,864,576]
    applied, equations, outputs = build(result)
    assert '300 Sm³/min' in applied[1].expression
    assert '산소보정 전' in applied[-1].expression
    assert [row.expression for row in equations[:2]]==['300 × 60 = 18,000 Sm³/h','360 × 60 = 21,600 Sm³/h']
    assert equations[2].expression=='20 × 18,000 × 4,000 ÷ 1,000,000'
    assert outputs[2].expression=='576 kg'
    assert '대기분야 측정기록부' in exports(result)['html']


def test_stack_switches_flow_time_unit_in_a_batch_and_restores_compatible_history():
    from clicomap.assistant.stack_mass_question import CONFIRMED

    original = ask(ask(None,STACK_STANDARD),CONFIRMED)
    draft = ask(original,'교체 후 유량만 절반으로 줄여줘.')
    assert draft['fields']['after_flow']==180 and draft['fields']['after_flow_unit']=='Sm³/min'
    confirmed = ask(draft,CONFIRMED)
    switched = ask(confirmed,'교체 후 유량을 12,000 Sm³/h로 바꾸고 교체 후 가동시간을 4,500시간으로 바꿔줘.')
    assert switched['result'] is None and switched['clarification']['choices']==[CONFIRMED]
    assert switched['fields']['after_flow']==12_000 and switched['fields']['after_flow_unit']=='Sm³/h'
    assert switched['fields']['after_hours']==4500 and switched['fields']['after_flow_oxygen']=='before'
    assert switched['extraction']['contextual_edits'][0]['before_unit']=='Sm³/min'
    replacement=ask(switched,CONFIRMED)
    assert [row['value'] for row in replacement['result']['metrics']]==[1440,432,1008]
    restored = ask(replacement,f'계산 #{original["revision"]}의 교체 후 유량으로 되돌려줘.')
    assert restored['fields']['after_flow']==21_600 and restored['fields']['after_flow_unit']=='Sm³/h'
    assert restored['fields']['after_hours']==4500
    assert ask(restored,CONFIRMED)['result']['metrics'][1]['value']==777.6


def test_stack_rejects_mixed_volume_and_oxygen_bases_before_requesting_confirmation():
    from clicomap.assistant.stack_mass_question import CONFIRMED

    standard_mix = ask(None,STACK_STANDARD.replace('8 mg/Sm³','8 mg/Nm³'))
    assert standard_mix['result'] is None and '체적 기준이 섞여' in standard_mix['clarification']['prompt']
    assert not standard_mix['clarification']['choices']
    oxygen_mix = ask(None,STACK_STANDARD.replace('후 유량(산소보정 전)','후 유량(산소보정 후)'))
    assert oxygen_mix['result'] is None and '산소보정 전 값과 보정 후 값이 섞여' in oxygen_mix['clarification']['prompt']
    assert not oxygen_mix['clarification']['choices']
    corrected = ask(oxygen_mix,'교체 후 유량(산소 보정 전) 360 S㎥/분입니다.')
    assert corrected['clarification']['choices']==[CONFIRMED]
    assert ask(corrected,CONFIRMED)['result']['metrics'][1]['value']==864


def test_stack_accepts_one_missing_standard_flow_with_its_own_unit():
    from clicomap.assistant.stack_mass_question import CONFIRMED

    pending = ask(None,STACK_STANDARD.replace('후 유량(산소보정 전) 360 Sm3/min, ',''))
    assert pending['pending_recheck']['keys']==['after_flow'] and 'Sm³/분' in pending['clarification']['prompt']
    revised = ask(pending,'360 S㎥ / 분이요.')
    assert revised['fields']['after_flow']==360 and revised['fields']['after_flow_unit']=='Sm³/min'
    assert revised['clarification']['choices']==[CONFIRMED]
    assert ask(revised,CONFIRMED)['result']['metrics'][1]['value']==864


def test_provider_failure_does_not_block_a_deterministically_valid_edit(monkeypatch):
    initial = ask(None,VOC)
    config = provider.connection('https://api.groq.com/openai/v1','openai/gpt-oss-120b','test-key')
    calls = []

    def failed(instructions,payload,schema,**kwargs):
        calls.append(payload)
        return {'input_ids':['invalid']}

    monkeypatch.setattr(provider,'request_json',failed)
    revised = ask(initial,'대안 사용량만 절반으로.',use_llm=True,config=config)
    assert len(calls)==2 and revised['fields']['policy_quantity']==600
    assert revised['extraction']['interpreter']=='local_fallback'
    assert revised['extraction']['failure_code']=='schema_mismatch' and not applied_ai_inputs(revised)


def test_two_edits_use_one_engine_request_and_preserve_the_previous_calculation(monkeypatch):
    from clicomap.assistant import conversation
    from clicomap.reporting.calculation_record import build
    from clicomap.reporting.worked_model import substitutions

    initial = ask(None,VOC)
    calls = []
    route_response = conversation._route_response

    def counted(state,text,*args,**kwargs):
        calls.append(text)
        return route_response(state,text,*args,**kwargs)

    monkeypatch.setattr(conversation,'_route_response',counted)
    revised = ask(initial,'대안 사용량을 900L로 바꾸고 기준 함유량을 20% 낮춰줘. 나머지 조건은 그대로 유지해줘.')
    assert len(calls)==1
    assert revised['fields']=={**initial['fields'],'policy_quantity':900,'base_content':240}
    assert len(revised['history'])==1 and revised['history'][0]['result']==initial['result']
    assert revised['extraction']['applied_fields']=={'policy_quantity':900,'base_content':240}
    saved = revised['result']
    _, equations, outputs = build(saved,worked=substitutions(saved))
    assert [row.expression for row in equations][:2]==['1,000 × 240 ÷ 1,000 ≈ 240 kg','900 × 100 ÷ 1,000 ≈ 90 kg']
    assert {row.label:row.expression for row in outputs}=={'기준 함유 VOC':'240 kg','대안 함유 VOC':'90 kg','함유 VOC 기준−대안':'150 kg'}


def test_ambiguous_batch_keeps_an_unchanged_result_and_resumes_all_edits_after_reopen(tmp_path):
    initial = ask(None,VOC)
    pending = ask(initial,'사용량은 절반으로 줄이고 기준 함유량은 20% 낮춰줘.')
    assert pending['fields']==initial['fields'] and pending['result']==initial['result']
    assert pending['input_disambiguation']['fields']==['base_quantity','policy_quantity']
    owner, thread = new_id(), new_id()
    store = HistoryStore(tmp_path/'history.sqlite3')
    store.save(owner,thread,pending,{},pending['messages'])
    saved = store.load(owner,thread)['state']
    resolved = ask(saved,'대안')
    assert resolved['fields']=={**initial['fields'],'policy_quantity':600,'base_content':240}
    assert len(resolved['history'])==1 and resolved['history'][0]['result']==initial['result']


def test_unit_or_model_range_error_preserves_valid_draft_changes_until_correction():
    initial = ask(None,VOC+' 기준 배출분율 70%, 대안 배출분율 50%.')
    wrong_unit = ask(initial,'기준 함유량을 20% 낮추고 대안 사용량을 900kg으로 바꿔줘.')
    assert wrong_unit['fields']==initial['fields'] and wrong_unit['result']==initial['result']
    assert '대안 사용량(L)' in wrong_unit['clarification']['prompt']
    corrected = ask(wrong_unit,'900리터요.')
    assert corrected['fields']=={**initial['fields'],'policy_quantity':900,'base_content':240}
    wrong_range = ask(initial,'기준 함유량은 두 배로, 대안 공기배출분율은 120%로 바꿔줘.')
    assert wrong_range['result']==initial['result'] and wrong_range['fields']==initial['fields']
    assert wrong_range['input_disambiguation']['fields']==['policy_airborne']
    corrected = ask(wrong_range,'60%예요.')
    assert corrected['fields']=={**initial['fields'],'base_content':600,'policy_airborne':60}


def test_conflicting_edits_to_one_field_are_resolved_before_any_other_field_changes():
    initial = ask(None,VOC)
    pending = ask(initial,'기준 함유량은 두 배로, 대안 사용량은 절반으로, 대안 사용량은 900L로 바꿔줘.')
    assert pending['fields']==initial['fields'] and '서로 다른 변경' in pending['clarification']['prompt']
    revised = ask(pending,'800L')
    assert revised['fields']=={**initial['fields'],'base_content':600,'policy_quantity':800}


def test_compound_change_phrasings_share_the_same_grounded_inputs():
    initial = ask(None,VOC)
    variants = (
        '기준 함유량 240g/L, 대안 사용량 900L로 변경해 주세요.',
        '대안 사용량을 25% 줄이고, 기준 함유량을 20% 낮춰서 계산해줘.',
        '다른 조건은 그대로 두고, 대안 사용량을 900L, 기준 함유량은 240g/L로 바꿔줘.',
        '기존 함유량 240g/L, 대안 사용량 900L로 같이 조정해줘.',
    )
    for text in variants:
        revised = ask(initial,text)
        assert revised['extraction']['applied_fields']=={'base_content':240,'policy_quantity':900}, text
        assert revised['fields']=={**initial['fields'],'base_content':240,'policy_quantity':900}, text


def test_partial_ai_selection_never_saves_a_partial_change(monkeypatch):
    initial = ask(None,VOC)
    config = provider.connection('https://api.groq.com/openai/v1','openai/gpt-oss-120b','test-key')
    calls = []

    def incomplete(instructions,payload,schema,**kwargs):
        calls.append(payload)
        return {'input_ids':['input_1']}

    monkeypatch.setattr(provider,'request_json',incomplete)
    revised = ask(initial,'대안 사용량을 900L로 바꾸고 기준 함유량을 20% 낮춰줘.',use_llm=True,config=config)
    assert len(calls)==2 and all(len(call['source_inputs'])==2 for call in calls)
    assert revised['extraction']['interpreter']=='local_fallback' and applied_ai_inputs(revised)==0
    assert revised['fields']=={**initial['fields'],'base_content':240,'policy_quantity':900}
    assert len(revised['history'])==1 and revised['history'][0]['result']==initial['result']


def test_voc_clear_distinguishes_missing_from_zero_and_binds_an_explicit_restore():
    initial = ask(None,VOC+' 기준 배출분율 80%, 대안 배출분율 0%.')
    assert [row['value'] for row in initial['result']['metrics']]==[300,120,240]
    cleared = ask(initial,'대안 공기배출분율 가정만 빼줘.')
    assert set(initial['fields'])-set(cleared['fields'])=={'policy_airborne'}
    assert cleared['fields']['base_airborne']==80
    assert [row['value'] for row in cleared['result']['metrics']]==[300,120,None]
    assert cleared['history'][-1]['result']==initial['result']
    assert cleared['extraction']['contextual_edit']['before']==0
    assert cleared['extraction']['contextual_edit']['after'] is None
    repeated = ask(cleared,'대안 방출분율 없이 다시 계산해줘.')
    assert repeated['result']==cleared['result']
    restored = ask(cleared,'다시 50%요.')
    assert restored['fields']['policy_airborne']==50
    assert [row['value'] for row in restored['result']['metrics']]==[300,120,180]


def test_voc_clears_both_assumptions_and_edits_volume_in_a_single_calculation():
    initial = ask(None,VOC+' 기준 배출분율 80%, 대안 배출분율 50%.')
    revised = ask(initial,'기준·대안 공기배출분율을 빼고, 대안 사용량을 900L로 바꿔줘.')
    assert [row['value'] for row in revised['result']['metrics']]==[300,90,None]
    assert revised['extraction']['applied_fields']=={'base_airborne':None,'policy_airborne':None,'policy_quantity':900}
    assert {'base_airborne','policy_airborne'}.isdisjoint(revised['fields'])
    assert len(revised['history'])==1 and revised['history'][0]['result']==initial['result']


def test_voc_clear_of_required_value_holds_batch_until_replaced_and_target_withdrawal_waits():
    initial = ask(None,VOC+' 기준 배출분율 80%, 대안 배출분율 50%. VOC 최소 100kg 감축 목표.')
    required = ask(initial,'대안 사용량을 빼고 기준 함유량만 절반으로 바꿔줘.')
    assert required['result']==initial['result'] and required['fields']==initial['fields']
    assert required['input_disambiguation']['fields']==['policy_quantity']
    patched = ask(required,'900리터요.')
    assert [row['value'] for row in patched['result']['metrics']]==[150,90,75]
    pending = ask(initial,'대안 공기배출분율을 빼고, 대안 사용량을 900L로 바꿔줘.')
    assert not pending['result'] and pending['pending_recheck']['keys']==['policy_airborne']
    assert pending['fields']['policy_quantity']==900 and 'policy_airborne' not in pending['fields']
    assert pending['history'][-1]['result']==initial['result']
    resumed = ask(pending,'50%요.')
    assert [row['value'] for row in resumed['result']['metrics']]==[300,90,195]


def test_shore_clears_factor_with_source_units_but_keeps_direct_no_x_and_total_energy():
    initial = ask(None,SHORE)
    connected = ask(initial,'실제 접속시간은 900시간이고 보조엔진을 모두 끕니다.')
    full = ask(connected,'보조엔진 전기 생산 기준 NOx 계수 8g/kWh, 소비단 전력 NOx 계수 1.5kg/MWh입니다.')
    assert full['fields']['grid_nox_source_unit']=='kg/MWh'
    partial = ask(full,'전력망 NOx 계수만 고려하지 말아줘.')
    assert set(full['fields'])-set(partial['fields'])=={'grid_nox','grid_nox_source_unit','grid_nox_source_value'}
    assert [row['value'] for row in partial['result']['metrics']]==[540000,405000,3240]
    assert '육상전력 소비단 NOx 계수' in partial['clarification']['prompt']


def test_recorded_value_restoration_preserves_other_changes_and_engine_outputs():
    from clicomap.reporting.calculation_record import build
    from clicomap.reporting.worked_model import substitutions

    opening = ask(None,VOC)
    adjusted = ask(opening,'대안 사용량은 900L, 기준 함유량은 240g/L로 바꿔줘.')
    for phrase in ('직전 계산의 대안 사용량으로 되돌려줘.', '지난 분석에서 대안 사용량 값만 가져와줘.',
                   '대안 사용량만 직전 계산과 같은 값으로 되돌려줘.', '대안 사용량은 이전 값으로 돌려줘.'):
        restored = ask(adjusted,phrase)
        assert restored['fields']=={**adjusted['fields'],'policy_quantity':1200}
        assert restored['extraction']['contextual_edit']['source_revision']==opening['revision']
        assert '계산 기록 #1' in restored['messages'][-1]['content']
        result = restored['result']
        _, equations, outputs = build(result,worked=substitutions(result))
        assert '1,200 × 100 ÷ 1,000' in equations[1].expression
        assert {row.label:row.expression for row in outputs}=={'기준 함유 VOC':'240 kg','대안 함유 VOC':'120 kg','함유 VOC 기준−대안':'120 kg'}


def test_numbered_and_immediately_previous_record_refer_to_distinct_calculations():
    opening = ask(None,ANNUAL)
    middle = ask(opening,'연간 실제 가동일수만 20% 줄여줘.')
    current = ask(middle,'연간 실제 가동일수는 절반으로, 하루 처리량을 두 배로 바꿔줘.')
    older = ask(current,'계산 1번의 연간 실제 가동일수를 다시 적용해줘.')
    immediate = ask(current,'직전 계산의 연간 실제 가동일수는 가져와줘.')
    assert older['fields']['annual_operating_days']==250 and older['fields']['daily_throughput_kg']==12_000
    assert older['result']['document']['values']['annual_kg']==3_000_000
    assert immediate['fields']['annual_operating_days']==200 and immediate['fields']['daily_throughput_kg']==12_000
    assert immediate['extraction']['contextual_edit']['source_revision']==middle['revision']


def test_ambiguous_history_reference_resumes_in_saved_thread_and_applies_batch(tmp_path):
    opening = ask(None,VOC)
    current = ask(opening,'대안 사용량만 25% 줄여줘.')
    pending = ask(current,'계산 #1의 사용량을 쓰고, 기준 함유량은 20% 낮춰줘.')
    assert pending['result']==current['result'] and pending['fields']==current['fields']
    assert pending['input_disambiguation']['fields']==['base_quantity','policy_quantity']
    owner, thread = new_id(), new_id()
    store = HistoryStore(tmp_path/'history.sqlite3')
    store.save(owner,thread,pending,{},pending['messages'])
    answer = ask(store.load(owner,thread)['state'],'대안')
    assert answer['fields']=={**opening['fields'],'base_content':240}
    assert answer['extraction']['contextual_edits'][0]['source_revision']==1
    assert [item['revision'] for item in answer['history']]==[1,2]


def test_history_reference_rejects_missing_records_different_models_and_units():
    opening = ask(None,VOC)
    held = ask(opening,'직전 계산의 대안 사용량을 가져와줘.')
    assert held['fields']==opening['fields'] and '참조할 이전 계산 기록이 없습니다' in held['clarification']['prompt']
    mass = ask(opening,'새 질문입니다. VOC 용제 사용량100kg 기존 함유량30질량% 대안 함유량10질량%.')
    assert mass['fields']['quantity_unit']=='kg' and mass['result']
    held = ask(mass,'직전 계산의 대안 사용량을 가져와줘.')
    assert held['result']==mass['result'] and '같은 단위·적용 범위' in held['clarification']['prompt']

    other = ask(mass,'새 질문. '+ANNUAL)
    back = ask(other,'새 질문. '+VOC)
    held = ask(back,'직전 계산의 대안 사용량을 가져와줘.')
    assert held['result']==back['result'] and '계산 기록 #3' in held['clarification']['prompt']
    explicit = ask(back,'계산 #1의 대안 사용량을 가져와줘.')
    assert explicit['fields']['policy_quantity']==1200 and explicit['extraction']['contextual_edit']['source_revision']==1


def test_history_reference_preserves_explicit_zero_and_rejects_unvalidated_record():
    opening = ask(None,VOC+' 기준 배출분율 80%, 대안 배출분율 0%.')
    current = ask(opening,'대안 공기배출분율 조건만 빼줘.')
    restored = ask(current,'직전 계산의 대안 배출분율을 적용해줘.')
    assert restored['fields']['policy_airborne']==0
    assert [row['value'] for row in restored['result']['metrics']]==[300,120,240]
    tampered = deepcopy(current)
    tampered['history'][0]['result']['adapter_request']['fields']['policy_airborne'] = 17
    held = ask(tampered,'직전 계산의 대안 배출분율을 적용해줘.')
    assert held['fields']==current['fields'] and held['result']==current['result']
    assert '#1의 입력을 검증할 수 없습니다' in held['clarification']['prompt']


def test_provider_can_confirm_a_record_reference_without_supplying_the_numeric_value(monkeypatch):
    opening = ask(None,VOC)
    current = ask(opening,'대안 사용량은 절반으로 바꿔줘.')
    config = provider.connection('https://api.groq.com/openai/v1','openai/gpt-oss-120b','test-key')

    def select(instructions,payload,schema,**kwargs):
        expected = {'id':'input_1','key':'policy_quantity','label':'대안 사용량(L)','quote':payload['question'],
                    'value':1200,'operation':'refer','existing_value':600,'operand':None,'source_revision':1}
        assert payload['source_inputs']==[expected]
        assert set(schema['properties'])=={'input_ids'}
        return {'input_ids':['input_1']}

    monkeypatch.setattr(provider,'request_json',select)
    restored = ask(current,'대안 사용량을 직전 계산 값으로 되돌려줘.',use_llm=True,config=config)
    assert applied_ai_inputs(restored)==1 and restored['fields']['policy_quantity']==1200


@pytest.fixture(scope='module')
def relative_policy_examples():
    import test_port_ice_load as ice
    import test_pump_replacement as pump
    import test_shipyard_dust as ship
    import test_wheelwash as wash

    return {
        'shipyard_dust':(ship.REGIONS,ship.moved(),
            '연간 연마재 사용량은 두 배로 늘리고 옥내 집진 포집률은 5%p 높여 주세요.',
            {'activity':200,'capture':85},['100 톤/년 × 2 = 200 톤/년','80 % + 5 %p = 85 %'],1092),
        'pump_replacement':(pump.REGIONS,pump.ask(pump.PRIORITY,pump.BASE,pump.REFERENCE,pump.ELECTRIC,pump.MONSOON,pump.DAILY),
            '이동식 하루 평균 사용량을 1L/일 더 가져가고 고정식 값은 그대로 유지해줘.',
            {'mobile_per_day':8},['7 L/일 + 1 L/일 = 8 L/일'],360),
        'wheelwash':(wash.REGIONS,wash.ask(wash.CAP,wash.ask(wash.COST,wash.ask(wash.OPEN))),
            '하루 통과차량을 20대 늘리고 공용 세륜장의 처리능력도 시간당 10대 늘려 주세요.',
            {'trips':90,'shared_capacity':60},['70 대/일 + 20 대/일 = 90 대/일','50 대/시간 + 10 대/시간 = 60 대/시간'],10_150_000),
        'port_ice_load':(ice.REGIONS,ice.scenario(),
            '성수기 월 공통 전력량만 20% 늘리고 평가기간을 4년으로 맞춰주세요.',
            {'peak_energy':12000,'years':4},['10,000 kWh/월 × 1.2 = 12,000 kWh/월','4 년 · 입력값 대입'],64000),
    }


@pytest.mark.parametrize('route',['shipyard_dust','pump_replacement','wheelwash','port_ice_load'])
def test_relative_policy_edits_are_replayed_together_with_visible_arithmetic(route,monkeypatch,relative_policy_examples):
    from clicomap.assistant.conversation_models import validate_result
    from clicomap.dashboard.model_implementation import _relative_rows

    regions,state,question,expected,expressions,metric = relative_policy_examples[route]
    requests = []
    def confirm(_instructions,payload,_schema,**options):
        requests.append(payload)
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}
    monkeypatch.setattr(provider,'request_json',confirm)
    reply = respond(state,question,{'regions':regions},today='2026-11-24',use_llm=True,config=object())
    assert reply['route']==route and applied_ai_inputs(reply)==len(expected)
    assert requests[0]['question']==question and len(requests)==1
    assert {row['key']:row['value'] for row in requests[0]['source_inputs']}==expected
    assert all(reply['fields'][key]==value for key,value in expected.items())
    assert reply['history'][-1]['result']==state['result']
    result = validate_result(reply['result'])
    assert any(row['value']==pytest.approx(metric) for row in result['metrics'])
    proof = _relative_rows(reply['extraction']['contextual_edits'],result['adapter_request'])
    assert [row[1].expression for row in proof]==expressions
    if route=='wheelwash':
        assert 'peak_a' not in reply['fields'] and '시간당 첨두' in reply['clarification']['prompt']
    elif route=='pump_replacement':
        assert reply['fields']['fixed_per_day']==state['fields']['fixed_per_day']==6


def test_unclear_relative_edit_preserves_other_changes_for_the_reply(monkeypatch,relative_policy_examples):
    regions,state,_,_,_,_ = relative_policy_examples['port_ice_load']
    def ask_ice(old,text,**options):
        return respond(old,text,{'regions':regions},today='2026-11-24',**options)
    held = ask_ice(state,'성수기 월 공통 전력량은 20% 늘리고 최대 생산량은 12톤으로 해줘.')
    assert held['fields']==state['fields'] and held['result']==state['result']
    assert held['input_disambiguation']['operations'][0]['fields']==['peak_energy']
    assert '최대 생산량' in held['clarification']['prompt']
    received = []
    def confirm(_instructions,payload,_schema,**options):
        received.append(payload)
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}
    monkeypatch.setattr(provider,'request_json',confirm)
    final = ask_ice(held,'평가기간은 4년이에요.',use_llm=True,config=object())
    assert applied_ai_inputs(final)==2
    assert final['fields']['peak_energy']==12000 and final['fields']['years']==4
    assert '20% 늘리고' in received[0]['question'] and '평가기간은 4년이에요.' in received[0]['question']


def test_specialist_edits_keep_absolute_targets_and_withhold_unverified_changes(monkeypatch,relative_policy_examples):
    regions,state,question,_,_,_ = relative_policy_examples['shipyard_dust']
    def ask_ship(text,**options):
        return respond(state,text,{'regions':regions},today='2026-11-24',**options)
    upper = ask_ship('옥내 집진 포집률을 90%로 올려 주세요.')
    assert upper['fields']['capture']==90
    doubled = ask_ship('연간 연마재 사용량을 2배로 늘려줘.')
    assert doubled['fields']['activity']==200
    unclear = ask_ship('옥내 집진 포집률 5%p.')
    assert unclear['result']==state['result'] and unclear['fields']==state['fields']
    def reject(*args,**kwargs):
        raise provider.ProviderError('schema_mismatch')
    monkeypatch.setattr(provider,'request_json',reject)
    held = ask_ship(question,use_llm=True,config=object())
    assert held['fields']==state['fields'] and held['result']==state['result']
    assert held['extraction']['interpreter']=='llm_rejected'


@pytest.fixture(scope='module')
def additional_policy_examples():
    import test_cargo_equipment as cargo
    import test_excavator_upgrade as excavator
    import test_quarry_transport as quarry
    import test_stockpile_control as stockpile

    return {
        'cargo_equipment':(cargo.REGIONS,cargo.full(),
            '공회전 시간 감축률을 10%p 높이고 단속 첫해 공공지출을 20% 늘려 주세요.',
            {'idle_cut':60,'idle_cost':24_000_000},'20,000,000 원 × 1.2 = 24,000,000 원',60),
        'excavator_upgrade':(excavator.REGIONS,excavator.ask(excavator.PAYBACK,excavator.COST),
            '대당 순초기비는 10% 줄이고 대당 연간 추가 고정비를 100만원/년 늘려 주세요.',
            {'investment':10_800_000,'fixed':4_000_000},'3,000,000 원/년 + 1,000,000 원/년 = 4,000,000 원/년',2.16),
        'quarry_transport':(quarry.REGIONS,quarry.made_road(),
            '하루 왕복을 10회 더 늘리고 변경 전체 운행 평균중량을 10% 높여 주세요.',
            {'passes':70,'after_weight':35.2},'60 회/일 + 10 회/일 = 70 회/일',33_600),
        'stockpile_control':(stockpile.REGIONS,stockpile.ask(stockpile.EFFECT,stockpile.priced()),
            '회당 살수량을 1m³/회 늘리고 덮개 초기비는 10% 줄여 주세요.',
            {'water_amount':3,'cover_start':4_500_000},'2 m³/회 + 1 m³/회 = 3 m³/회',10_500_000),
    }


@pytest.mark.parametrize('route',['cargo_equipment','excavator_upgrade','quarry_transport','stockpile_control'])
def test_relative_policy_edits_preserve_the_units_and_model_boundary(route,monkeypatch,additional_policy_examples):
    from clicomap.assistant.conversation_models import validate_result
    from clicomap.dashboard.model_implementation import _relative_rows

    regions,state,question,changes,equation,metric = additional_policy_examples[route]
    received = []
    def verify(_instructions,payload,_schema,**options):
        received.append(payload)
        return {'input_ids':[item['id'] for item in payload['source_inputs']]}
    monkeypatch.setattr(provider,'request_json',verify)
    final = respond(state,question,{'regions':regions},today='2026-11-24',use_llm=True,config=object())
    result = validate_result(final['result'])
    assert final['route']==route and final['history'][-1]['result']==state['result']
    assert len(received)==1 and received[0]['question']==question and applied_ai_inputs(final)==2
    assert {item['key']:item['value'] for item in received[0]['source_inputs']}==changes
    assert {key:final['fields'][key] for key in changes}==changes
    assert any(row['value']==pytest.approx(metric) for row in result['metrics'])
    proof = _relative_rows(final['extraction']['contextual_edits'],result['adapter_request'])
    assert equation in [row[1].expression for row in proof]


def test_quarry_round_trip_edit_preserves_the_existing_trip_basis(additional_policy_examples):
    regions,base,question,_,_,_ = additional_policy_examples['quarry_transport']
    def ask(state,text):
        return respond(state,text,{'regions':regions},today='2026-11-24')
    measured = ask(base,'기존 사유지 GPS 주행량 27000대·km, 공공도로 하루 교통량 1000대/일.')
    assert measured['fields']['site_vkt']==27000 and measured['fields']['public_passes']==1000
    revised = ask(measured,question)
    assert revised['fields']['count_basis']=='round'
    assert {'site_vkt','public_passes'}.isdisjoint(revised['fields'])
    assert any(row['value']==33600 for row in revised['result']['metrics'])
    traverse = ask(base,'양방향의 편도 통과를 합한 횟수\n하루 사유지 통과 횟수 120회/일')
    assert traverse['fields']['count_basis']=='traverse'
    held = ask(traverse,question)
    assert held['fields']==traverse['fields'] and held['result']==traverse['result']


def test_stockpile_relative_changes_keep_wet_baseline_distinct(additional_policy_examples):
    regions,base,_,_,_,_ = additional_policy_examples['stockpile_control']
    final = respond(base,'비가 잦은 달에는 살수를 절반으로 줄이고 회당 살수량을 1m³/회 늘려 주세요.',
                    {'regions':regions},today='2026-11-24')
    assert final['fields']['wet_cut']==50 and final['fields']['water_amount']==3
    assert final['fields']['wet_passes']==40 and final['fields']['wet_effect']==40
    assert final['result']['document']['work']['wet_after']==20
    assert final['pending_recheck']['keys']==['reduced_effect']


@pytest.mark.parametrize(('route','wording','field'),[
    ('cargo_equipment','지금 표에 적힌 공회전 시간 감축률 항목을 10%p 높이고 단속 첫해 공공지출을 20% 늘려 주세요.','idle_cut'),
    ('excavator_upgrade','현재 비교표에 보이는 대당 순초기비 수치를 10% 줄이고 대당 연간 추가 고정비를 100만원/년 늘려 주세요.','investment'),
    ('quarry_transport','하루 왕복을 10회 더 늘리고 지금 표에 나온 변경 전체 운행 평균중량 값을 10% 높여 주세요.','after_weight'),
    ('stockpile_control','회당 살수량을 1m³/회 늘리고 기존 계산에 잡아둔 덮개 초기비 항목을 10% 줄여 주세요.','cover_start'),
])
def test_provider_can_bind_a_previously_unmapped_clause(route,wording,field,monkeypatch,additional_policy_examples):
    from clicomap.assistant.conversation_models import validate_result
    from clicomap.dashboard.model_implementation import _relative_rows

    regions,before,_,expected,equation,result_value = additional_policy_examples[route]
    def ask(use_llm=False):
        return respond(before,wording,{'regions':regions},today='2026-11-24',use_llm=use_llm,config=object())

    held = ask()
    assert held['fields']==before['fields'] and held['result']==before['result']
    calls = []
    def bind(_instructions,payload,schema,**_options):
        calls.append(payload)
        clause, = payload['clauses']
        assert payload['question']==wording and clause['quote'] in wording
        assert field in schema['properties'][clause['id']]['enum']
        assert (set(expected)-{field}).isdisjoint(row['field'] for row in clause['fields'])
        return {clause['id']:field}
    monkeypatch.setattr(provider,'request_json',bind)

    answer = ask(True)
    assert len(calls)==1
    assert answer['extraction']['applied_fields']==expected
    assert answer['extraction']['ai_updates']=={field:expected[field]}
    assert answer['extraction']['recovered_inputs']==[field] and applied_ai_inputs(answer)==1
    result = validate_result(answer['result'])
    proof = _relative_rows(answer['extraction']['contextual_edits'],result['adapter_request'])
    assert equation in [row[1].expression for row in proof]
    assert any(metric['value']==pytest.approx(result_value) for metric in result['metrics'])


@pytest.mark.parametrize('wrong', ['unlisted', 'invented_quote','wrong_field','null'])
def test_unbound_clause_cannot_be_rewritten_by_the_provider(wrong,monkeypatch,additional_policy_examples):
    regions,before,*_ = additional_policy_examples['excavator_upgrade']
    wording = '현재 계산에 나온 대당 순초기비 항목을 10% 낮추고 대당 연간 추가 고정비를 100만원/년 늘려 주세요.'
    def bind(_instructions,payload,schema,**_options):
        clause, = payload['clauses']
        if wrong=='wrong_field':
            assert 'days_before' in schema['properties'][clause['id']]['enum']
        proposed = {'unlisted':'baseline','invented_quote':{'field':'investment','quote':'20% 낮추고'},
                    'wrong_field':'days_before','null':None}[wrong]
        return {clause['id']:proposed}
    monkeypatch.setattr(provider,'request_json',bind)
    answer = respond(before,wording,{'regions':regions},today='2026-11-24',use_llm=True,config=object())
    assert answer['fields']==before['fields'] and answer['result']==before['result']
    assert not applied_ai_inputs(answer) and answer['input_disambiguation']['refinement']=='suggested_field'
    assert '10% 낮추고' in answer['clarification']['prompt'] and '20% 낮추고' not in answer['clarification']['prompt']


def test_reviewing_a_suggested_field_keeps_the_other_edit_and_original_operand(monkeypatch,additional_policy_examples):
    regions,before,*_ = additional_policy_examples['excavator_upgrade']
    wording = '장비 한 대를 바꾸는 데 드는 돈을 10% 줄이고 대당 연간 추가 고정비를 100만원/년 늘려 주세요.'
    def bind(_instructions,payload,_schema,**_options):
        if 'clauses' in payload:
            return {payload['clauses'][0]['id']:'investment'}
        assert '확인 답변: 대당 순초기비' in payload['question']
        assert {item['key']:item['value'] for item in payload['source_inputs']}=={'investment':10800000,'fixed':4000000}
        return {'input_ids':[item['id'] for item in payload['source_inputs']]}
    monkeypatch.setattr(provider,'request_json',bind)
    def ask(state,text):
        return respond(state,text,{'regions':regions},today='2026-11-24',use_llm=True,config=object())

    held = ask(before,wording)
    assert held['fields']==before['fields'] and held['result']==before['result']
    assert '대당 순초기비' in held['clarification']['prompt']
    rejected = ask(held,'아니요.')
    assert rejected['fields']==before['fields'] and rejected['result']==before['result']
    assert '입력 항목의 이름만' in rejected['clarification']['prompt']
    assert rejected['input_disambiguation']['fields']==[] and rejected['input_disambiguation']['operations'][0]['fields']==['fixed']
    accepted = ask(rejected,'대당 순초기비')
    assert {key:accepted['fields'][key] for key in ('investment','fixed')}=={'investment':10800000,'fixed':4000000}
    assert accepted['extraction']['contextual_edits'][-1]['quote']=='장비 한 대를 바꾸는 데 드는 돈을 10% 줄이고'
    assert accepted['result']!=before['result'] and 'input_disambiguation' not in accepted


def test_absolute_edit_can_recover_a_colloquial_field_and_keep_the_original_value(monkeypatch,additional_policy_examples):
    regions,before,*_ = additional_policy_examples['excavator_upgrade']
    wording = '장비 한 대를 바꾸는 데 드는 돈을 900만원으로 맞춰줘.'
    requests = []

    def model(_instructions,payload,_schema,**_options):
        requests.append(payload)
        if 'clauses' in payload:
            clause, = payload['clauses']
            assert {item['field'] for item in clause['fields']} >= {'investment'}
            assert all(item['unit']=='원' for item in clause['fields'])
            return {clause['id']:'investment'}
        item, = payload['source_inputs']
        assert item['field_quote']=='대당 순초기비요.'
        assert item['quote']==wording and item['value']==9_000_000
        return {'input_ids':[item['id']]}

    monkeypatch.setattr(provider,'request_json',model)
    def ask(state,text):
        return respond(state,text,{'regions':regions},today='2026-11-24',use_llm=True,config=object())

    pending = ask(before,wording)
    assert pending['fields']==before['fields'] and pending['result']==before['result']
    assert pending['input_disambiguation']['refinement']=='suggested_field'
    assert '대당 순초기비' in pending['clarification']['prompt']
    final = ask(pending,'대당 순초기비요.')
    assert len(requests)==2 and final['fields']['investment']==9_000_000
    assert final['fields']['fixed']==before['fields']['fixed']
    assert final['result']!=before['result'] and applied_ai_inputs(final)==1


@pytest.mark.parametrize('mode',['separate','model_abstains','together'])
def test_compound_llm_bindings_preserve_both_values_across_targeted_followups(monkeypatch,additional_policy_examples,mode):
    from clicomap.assistant.conversation_models import validate_result
    from clicomap.dashboard.conversation_history import snapshot
    from clicomap.dashboard.model_implementation import _relative_rows

    regions,before,*_ = additional_policy_examples['excavator_upgrade']
    first = '장비 한 대를 바꾸는 데 드는 돈을 900만원으로 바꿔 주세요.'
    second = '해마다 내는 추가 관리 돈을 100만원/년 늘려 주세요.'
    requests = []

    def model(_instructions,payload,schema,**_options):
        requests.append(payload)
        if 'clauses' in payload:
            a,b = payload['clauses']
            assert (a['id'],b['id'])==('clause_1','clause_2')
            assert (a['quote'],b['quote'])==(first.removesuffix('.'),second)
            assert 'investment' in schema['properties'][a['id']]['enum']
            assert 'investment' not in schema['properties'][b['id']]['enum']
            return {a['id']:'investment',b['id']:None if mode=='model_abstains' else 'fixed'}
        item_by_key = {item['key']:item for item in payload['source_inputs']}
        assert {key:item['value'] for key,item in item_by_key.items()}=={'investment':9_000_000,'fixed':4_000_000}
        assert {key:item['field_quote'] for key,item in item_by_key.items()}=={'investment':'대당 순초기비','fixed':'대당 연간 추가 고정비'}
        assert all(item['quote'] in payload['question'] and item['field_quote'] in payload['question'] for item in item_by_key.values())
        return {'input_ids':[item['id'] for item in item_by_key.values()]}

    monkeypatch.setattr(provider,'request_json',model)
    def ask(state,text):
        return respond(state,text,{'regions':regions},today='2026-11-24',use_llm=True,config=object())

    first_check = ask(before,first+' '+second)
    assert '대당 순초기비' in first_check['clarification']['prompt']
    assert first_check['input_disambiguation']['field_queue']==[1]
    if mode=='together':
        final = ask(first_check,'대당 연간 추가 고정비, 대당 순초기비')
    else:
        next_check = ask(first_check,'대당 순초기비')
        expected_label = '입력 항목의 이름만' if mode=='model_abstains' else '대당 연간 추가 고정비'
        assert expected_label in next_check['clarification']['prompt']
        assert next_check['fields']==first_check['fields']==before['fields']
        assert next_check['result']==first_check['result']==before['result']
        restored = snapshot(next_check,{},next_check['messages'])['state']
        final = ask(restored,'대당 연간 추가 고정비')
    assert len(requests)==2 and applied_ai_inputs(final)==2
    assert final['extraction']['applied_fields']=={'investment':9_000_000,'fixed':4_000_000}
    result = validate_result(final['result'])
    proof = _relative_rows(final['extraction']['contextual_edits'],result['adapter_request'])
    assert '3,000,000 원/년 + 1,000,000 원/년 = 4,000,000 원/년' in [row[1].expression for row in proof]
    assert any(row['value']==pytest.approx(1.8) for row in result['metrics'])


def test_two_field_confirmation_corrects_a_models_wrong_cost_category(monkeypatch,additional_policy_examples):
    regions,before,*_ = additional_policy_examples['cargo_equipment']
    wording = ('공회전을 덜 하도록 줄이는 비율을 60%로 맞춰줘. '
               '트랙터 공회전을 단속하는 데 첫해 들어갈 공공 돈을 400만원 늘려 주세요.')
    confirmation = '단속 첫해 공공지출, 공회전 시간 감축률'

    def model(_instructions,payload,_schema,**_options):
        if 'clauses' in payload:
            return {'clause_1':'idle_cut','clause_2':'budget'}
        assert {item['key']:item['value'] for item in payload['source_inputs']}=={'idle_cut':60,'idle_cost':24_000_000}
        return {'input_ids':[item['id'] for item in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',model)
    def ask(state,text):
        return respond(state,text,{'regions':regions},today='2026-11-24',use_llm=True,config=object())

    pending = ask(before,wording)
    assert pending['result']==before['result'] and pending['input_disambiguation']['operations'][1]['fields']==['budget']
    final = ask(pending,confirmation)
    assert final['fields']['budget']==before['fields']['budget']
    assert final['extraction']['applied_fields']=={'idle_cut':60,'idle_cost':24_000_000}
    assert applied_ai_inputs(final)==2


def test_duplicate_llm_proposals_keep_each_explicit_amount_for_manual_binding(monkeypatch,additional_policy_examples):
    regions,before,*_ = additional_policy_examples['cargo_equipment']
    wording = ('차량을 전기로 돌리는 데 먼저 들어가는 공공 돈을 400만원 줄여줘. '
               '트랙터 공회전을 단속하는 데 첫해 들어갈 공공 돈을 400만원 늘려 주세요.')

    def model(_instructions,payload,_schema,**_options):
        if 'clauses' in payload:
            return {'clause_1':'budget','clause_2':'budget'}
        return {'input_ids':[item['id'] for item in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',model)
    def ask(state,text):
        return respond(state,text,{'regions':regions},today='2026-11-24',use_llm=True,config=object())

    initial = ask(before,wording)
    assert '입력 항목의 이름만' in initial['clarification']['prompt']
    assert initial['result']==before['result'] and initial['input_disambiguation']['field_queue']==[1]
    second = ask(initial,'전동화 첫해 공공지출')
    assert '400만원 늘려' in second['clarification']['prompt'] and second['fields']==before['fields']
    final = ask(second,'단속 첫해 공공지출')
    assert final['fields']['budget']==before['fields']['budget']
    assert final['extraction']['applied_fields']=={'fork_cost':76_000_000,'idle_cost':24_000_000}
    assert applied_ai_inputs(final)==2


@pytest.mark.parametrize(('question','key','answer','operand','value'),[
    ('장비 한 대를 처음 바꾸는 데 드는 돈을 절반으로 줄여줘.','investment','대당 순초기비','0.5',6_000_000),
    ('해마다 고정으로 나가는 추가 관리 돈을 두 배로 올려줘.','fixed','대당 연간 추가 고정비','2',6_000_000),
    ('처음 장비를 들이는 데 쓸 내 돈은 기존 값의 1.5배로 해줘.','investment','대당 순초기비','1.5',18_000_000),
])
def test_recovery_binds_an_explicit_factor_without_asking_for_the_number_again(monkeypatch,additional_policy_examples,question,key,answer,operand,value):
    from clicomap.dashboard.model_implementation import _relative_rows

    regions,before,*_ = additional_policy_examples['excavator_upgrade']
    calls = []

    def model(_instructions,payload,_schema,**_options):
        calls.append(payload)
        if 'clauses' in payload:
            clause, = payload['clauses']
            assert clause['quote']==question
            return {clause['id']:key}
        item, = payload['source_inputs']
        assert (item['key'],item['operand'],item['value'])==(key,operand,value)
        assert item['field_quote']==answer
        return {'input_ids':[item['id']]}

    monkeypatch.setattr(provider,'request_json',model)
    def ask(state,text):
        return respond(state,text,{'regions':regions},today='2026-11-24',use_llm=True,config=object())

    pending = ask(before,question)
    assert pending['result']==before['result'] and pending['fields']==before['fields']
    assert pending['input_disambiguation']['refinement']=='suggested_field'
    assert f'{before["fields"][key]:,} → {value:,}' in pending['clarification']['prompt']
    final = ask(pending,answer)
    assert len(calls)==2 and final['extraction']['applied_fields']=={key:value} and applied_ai_inputs(final)==1
    unit = '원' if key=='investment' else '원/년'
    [entry] = _relative_rows(final['extraction']['contextual_edits'],final['result']['adapter_request'])
    assert entry[1].expression==f'{before["fields"][key]:,} {unit} × {operand} = {value:,} {unit}'
    assert entry[2].expression==f'{value:,} {unit} · 계산에 적용'


def test_ambiguous_factor_asks_only_for_final_factor_and_preserves_companion_edit(monkeypatch,additional_policy_examples):
    from clicomap.dashboard.conversation_history import snapshot
    from clicomap.dashboard.model_implementation import _relative_rows

    regions,before,*_ = additional_policy_examples['excavator_upgrade']
    wording = '대당 연간 추가 고정비는 두 배 증가, 대당 순초기비만 10% 줄여줘.'
    received = []

    def model(_instructions,payload,_schema,**_options):
        received.append(payload)
        sources = {row['key']:row for row in payload['source_inputs']}
        assert (sources['fixed']['quote'],sources['fixed']['operand'])==('기존의 2배로요.','2')
        assert sources['fixed']['amount_quote']=='대당 연간 추가 고정비는 두 배 증가'
        return {'input_ids':[row['id'] for row in sources.values()]}

    monkeypatch.setattr(provider,'request_json',model)
    def ask(state,text):
        return respond(state,text,{'regions':regions},today='2026-11-24',use_llm=True,config=object())

    pending = ask(before,wording)
    assert '변경 후 값이 기존의 몇 배' in pending['clarification']['prompt']
    assert pending['input_disambiguation']['operations'][0]['operand'] is None
    assert pending['input_disambiguation']['operations'][1]['operand']=='0.9'
    repeated = ask(pending,'2배 증가요.')
    assert not received and repeated['result']==before['result'] and repeated['fields']==before['fields']
    assert repeated['input_disambiguation']['operations']==pending['input_disambiguation']['operations']
    restored = snapshot(repeated,{},repeated['messages'])['state']
    final = ask(restored,'기존의 2배로요.')
    assert len(received)==1 and applied_ai_inputs(final)==2
    assert final['extraction']['applied_fields']=={'fixed':6_000_000,'investment':10_800_000}
    proof = _relative_rows(final['extraction']['contextual_edits'],final['result']['adapter_request'])
    assert '배율 확인 “기존의 2배로요.”' in proof[0][0].expression
    assert proof[0][1].expression=='3,000,000 원/년 × 2 = 6,000,000 원/년'


def test_unknown_factor_can_confirm_field_and_multiplier_in_one_reply(monkeypatch,additional_policy_examples):
    regions,before,*_ = additional_policy_examples['excavator_upgrade']
    question = '해마다 고정으로 나가는 추가 관리 돈을 두 배 증가시켜줘.'
    confirmation = '대당 연간 추가 고정비, 기존의 세 배로요.'

    def model(_instructions,payload,_schema,**_options):
        if 'clauses' in payload:
            return {payload['clauses'][0]['id']:'fixed'}
        item, = payload['source_inputs']
        assert (item['field_quote'],item['amount_quote'],item['operand'],item['value'])==('대당 연간 추가 고정비',question,'3',9_000_000)
        return {'input_ids':[item['id']]}

    monkeypatch.setattr(provider,'request_json',model)
    def ask(state,text):
        return respond(state,text,{'regions':regions},today='2026-11-24',use_llm=True,config=object())

    waiting = ask(before,question)
    assert '변경 후 값이 기존의 몇 배' in waiting['clarification']['prompt']
    assert waiting['result']==before['result']
    final = ask(waiting,confirmation)
    assert final['extraction']['applied_fields']=={'fixed':9_000_000} and applied_ai_inputs(final)==1
