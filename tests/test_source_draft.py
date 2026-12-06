import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.dashboard.conversation_history import snapshot

import test_port_ice_load as port
import test_industrial_load as industry
import test_rice_ammonia_reference as rice
import test_stockpile_control as stockpile
import test_wheelwash as wheelwash


def wash_scenario():
    return wheelwash.ask(wheelwash.CAP,wheelwash.ask(wheelwash.COST,wheelwash.ask(wheelwash.OPEN)))


def complete_stockpile():
    return stockpile.ask(stockpile.EFFECT,stockpile.priced())


CASES = [
    (port,port.scenario,
     '성수기 월 공통 전력량을 12,000kWh/월로 바꿔줘. 공통 동시 최대 부하는 170kWh입니다.',
     '170kW입니다.',{'demand':170,'peak_energy':12_000},'demand'),
    (stockpile,complete_stockpile,
     '회당 살수량 3kg/회. 건조기 연간 살수 횟수 120회/년.',
     '3m³/회입니다.',{'water_amount':3,'dry_passes':120},'water_amount'),
    (wheelwash,wash_scenario,
     '공용 세륜장 시간당 처리능력은 60대/시간. 공용안 대당 세륜 운영비 4500원/일.',
     '4,500원/대입니다.',{'shared_unit':4500,'shared_capacity':60},'shared_unit'),
]


def fields_after_edits(module,original,edits):
    fields = {**original['fields'],**edits}
    if module is stockpile:
        for activity,effect in (('dry_passes','dry_effect'),('wet_passes','wet_effect')):
            if activity in edits and edits[activity]!=original['fields'].get(activity) and effect not in edits:
                fields.pop(effect,None)
    return fields


@pytest.fixture
def calls(monkeypatch):
    received=[]

    def confirm(_instructions,payload,_schema,**_options):
        rows=payload['source_inputs']
        assert all(item['quote'] in payload['question'] for item in rows)
        assert all(item.get('base_quote','') in payload['question'] for item in rows)
        received.append({item['key']:item['value'] for item in rows})
        return {'input_ids':[item['id'] for item in rows]}

    monkeypatch.setattr(provider,'request_json',confirm)
    return received


@pytest.mark.parametrize('module,setup,wording,reply,expected,issue',CASES,
                         ids=['port_energy','stockpile_watering','wheelwash_cost'])
@pytest.mark.parametrize('intervening_turns',[0,20])
def test_only_wrong_unit_is_reasked_and_other_inputs_survive_saved_chat(module,setup,wording,reply,expected,issue,calls,
                                                                       intervening_turns):
    original=setup()
    held=module.ask(wording,original,use_llm=True,config=object())
    assert not calls
    assert held['fields']==original['fields'] and held['result']==original['result']
    assert held['pending_recheck']['keys']==[issue]
    for _ in range(intervening_turns):
        held=module.ask('고마워요.',held)
    if intervening_turns:
        assert not any(turn['content']==wording for turn in held['messages'])
    held=snapshot(held,{},held['messages'])['state']
    final=module.ask(reply,held,use_llm=True,config=object())
    assert calls==[expected]
    assert final['extraction']['ai_updates']==expected
    if module is stockpile:
        assert final['pending_recheck']['keys']==['dry_effect']
    else:
        assert final['clarification'] is None
    assert final['fields']==fields_after_edits(module,original,expected)
    validate_result(final['result'])


@pytest.mark.parametrize('intervening_turns',[0,20])
def test_pending_wheelwash_cost_does_not_follow_a_new_calculation_purpose(calls,intervening_turns):
    module,setup,wording,_,_,_=CASES[2]
    baseline=setup()
    held=module.ask(wording,baseline)
    for _ in range(intervening_turns):
        held=module.ask('고마워요.',held)
    final=module.ask(module.IDLE+' '+module.TIMES,held,use_llm=True,config=object())
    assert final['fields']['mode']=='idle' and final['fields']['trips']==70 and final['fields']['days']==10
    assert final['fields']['shared_capacity']==50 and final['fields']['shared_unit']==3500
    assert not final.get('pending_recheck')
    assert calls==[dict(mode='idle',idle_species='NOx',idle_factor=180,sep_idle=2,shared_idle=5)]
    assert module.work(final)['plans']['shared']['idle']==pytest.approx(10.5)


def test_source_evidence_never_adopts_an_assistant_excerpt():
    from clicomap.assistant.source_draft import SourceDraft

    previous={'result':{'seal':'saved'},'messages':[]}
    draft=SourceDraft(previous,'sample',True)
    reply={'pending_recheck':{'keys':['days'],'origin':'sample'},'result':previous['result'],'messages':[
        {'role':'user','content':'하루 운영비 27만 원'},
        {'role':'assistant','content':'조건을 확인할까요? 운영비 50만 원'},
    ]}
    rows=[{'key':'cost','value':500_000,'quote':'운영비 50만 원'}]
    held=draft.store(reply,rows,{'days':'며칠인가요?'})
    assert held['pending_recheck']['source_draft']['source_quotes']==[]
    restored=SourceDraft(held,'sample',True)
    with pytest.raises(ValueError,match='보관한 입력의 원문'):
        restored.with_sources('5일이에요',rows)


def test_a_staged_coefficient_is_removed_when_its_basis_is_changed_or_unresolved():
    from clicomap.assistant.source_draft import SourceDraft

    items = [{'key':key,'value':value} for key,value in {'rate':45,'factor':5,'area':20}.items()]
    record = {'pending_recheck':{'origin':'sample','keys':['cost'],
                                'source_draft':{'items':items,'issues':{'cost':'비용은 얼마인가요?'}}}}
    draft = SourceDraft(record,'sample',True)
    dependents = {'rate':('factor',)}
    for current,issues,expected in [([{'key':'rate','value':45}],{}, {'rate':45,'factor':5,'area':20}),
                                    ([{'key':'rate','value':60}],{}, {'rate':60,'area':20}),
                                    ([],{'rate':'시비량을 확인해 주세요.'},{'area':20})]:
        rows,open_issues = draft.combine(current,issues,same_scope=True,dependents=dependents)
        assert {row['key']:row['value'] for row in rows} == expected
        assert set(open_issues) == {'cost',*issues}


@pytest.mark.parametrize('wording',[
    '기준 제거율 75%. 변경 제거율 85%, 변경 제거율 92%입니다.',
    '대안 제거율 92%, 변경 제거율 85%입니다. 기준 제거율은 75%로 할게요.',
])
@pytest.mark.parametrize('reply,before',[('92%예요.',75),('92%예요. 기준 제거율은 78%로 바꿔주세요.',78)])
def test_conflicting_industrial_input_only_reasks_the_affected_field(wording,reply,before,calls):
    initial = industry.ask('기준 무처리 배출량은 연간 1톤, 변경 무처리 배출량은 1100kg/년입니다.',industry.compare())
    held = industry.ask(wording,initial,use_llm=True,config=object())
    assert not calls and held['fields']==initial['fields'] and held['result']==initial['result']
    assert held['pending_recheck']['keys']==['eff_after']
    final = industry.ask(reply,held,use_llm=True,config=object())
    assert calls==[{'eff_before':before,'eff_after':92}]
    assert not final.get('pending_recheck') and industry.work(final)['outlet1']==88


def test_industrial_checklist_can_correct_only_a_conflicting_mass_period(calls):
    from clicomap.assistant.structured_retry import checklist, to_question

    initial = industry.ask('기준 무처리 배출량은 연간 1톤, 변경 무처리 배출량은 1100kg/년입니다.',industry.compare())
    held = industry.ask('기준 제거율 75%. 변경 무처리 배출량은 월간 1150kg/년입니다.',initial,
                         use_llm=True,config=object())
    assert not calls and held['pending_recheck']['keys']==['mass_after_period']
    stored = snapshot(held,{},held['messages'])['state']
    app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.structured_retry import render\n'
                              'render(st.session_state["state"],[],lambda _: None)')
    app.session_state['state'] = stored
    app.run(timeout=45)
    assert not app.exception
    status = next(element.proto.body for element in app.get('html') if 'cw-retry-status' in element.proto.body)
    assert '변경 무처리 배출량 집계 기간</span><small>재확인 필요' in status
    assert '1,150 · 보관한 입력 · 계산 대기' in status
    reply = to_question(checklist(stored,industry.RESOURCES['regions']),{'mass_after_period':'annual'})
    final = industry.ask(reply,stored,use_llm=True,config=object())
    assert calls==[{'eff_before':75,'mass_after':1150,'mass_after_period':'annual'}]
    assert industry.work(final)['outlet0']==250 and industry.work(final)['outlet1']==172.5


def test_industrial_draft_does_not_carry_to_another_region(calls):
    initial = industry.compare()
    held = industry.ask('기준 제거율 75%. 변경 제거율 85%, 변경 제거율 92%.',initial)
    final = industry.ask('광산구',held,use_llm=True,config=object())
    assert set(final['fields'])=={'mode','region'} and final['fields']['region']['code']=='29200'
    assert final['pending_recheck']['keys']==['load_before','load_after']
    assert calls==[{'region':final['fields']['region']}]


@pytest.mark.parametrize('bad,answer,key,value,area,expected',[
    ('대안 질소 시비량 70 kg/ha입니다.','45 kg N/ha입니다.','after_rate',45,30,540.9642857142857),
    ('대안 질소 시비량 70 kg/ha입니다.','45 kg N/ha입니다. 대상 면적은 35ha로 바꿔주세요.',
     'after_rate',45,35,631.125),
    ('대안 NH3-N 배출분율 200%.','5%예요.','after_factor',5,30,672.1071428571428),
])
def test_paddy_keeps_area_when_dose_unit_or_factor_is_unusable(bad,answer,key,value,area,expected,calls):
    initial = rice.ask(rice.QUESTION+' '+rice.REFERENCE_CHOICE)
    held = rice.ask('대상 면적 30ha. '+bad,initial,use_llm=True,config=object())
    assert not calls and held['result']==initial['result'] and held['pending_recheck']['keys']==[key]
    stored = snapshot(held,{},held['messages'])['state']
    final = rice.ask(answer,stored,use_llm=True,config=object())
    assert calls==[{'area':area,key:value}] and not final.get('pending_recheck')
    assert final['result']['document']['work']['reduction_kg']==pytest.approx(expected)


@pytest.mark.parametrize('intervening_turns',[0,20])
def test_relative_edit_keeps_earlier_evidence_outside_the_visible_chat(calls,intervening_turns):
    module,setup,wording,*_=CASES[0]
    held=module.ask(wording,setup())
    for _ in range(intervening_turns):
        held=module.ask('고마워요.',held)
    answer='170kW이고 보관한 성수기 월 공통 전력량 기준으로 두 배로 바꿔줘.'
    final=module.ask(answer,held,use_llm=True,config=object())
    assert calls==[dict(demand=170,peak_energy=24000)]
    assert final['fields']['peak_energy']==24000


def test_explicit_policy_switch_does_not_inherit_an_unconfirmed_value(calls):
    module,setup,wording,*_=CASES[0]
    held=module.ask(wording,setup())
    final=respond(held,wheelwash.OPEN+' '+wheelwash.COST,{'regions':module.REGIONS+wheelwash.REGIONS},
                  use_llm=True,config=object(),today='2026-11-24')
    assert final['route']=='wheelwash' and len(calls)==1
    assert 'peak_energy' not in final['fields'] and 'demand' not in final['fields']
    assert wheelwash.work(final)['plans']['shared']['total']==9_450_000


def test_two_questions_preserve_other_inputs_and_checklist_shows_pending_status():
    initial=port.scenario()
    held=port.ask('공통 동시 최대 부하는 170kWh. 경유 단가는 1600원/kWh. 성수기 월 공통 전력량 12,000kWh/월.',initial)
    assert set(held['pending_recheck']['keys'])=={'demand','fuel_price'}
    held=port.ask('공통 동시 최대 부하는 170kW입니다.',held)
    assert held['result']==initial['result'] and held['pending_recheck']['keys']==['fuel_price']
    app=AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.structured_retry import render\n'
                            'render(st.session_state["state"],[],lambda _: None)')
    app.session_state['state']=held
    app.run(timeout=45)
    assert not app.exception
    checklist=next(element.proto.body for element in app.get('html') if 'cw-retry-status' in element.proto.body)
    assert '12,000 · 보관한 입력 · 계산 대기' in checklist
    final=port.ask('1,600원/L입니다.',held)
    assert port.work(final)['annual']==64_000
    assert final['fields']['demand']==170 and final['fields']['fuel_price']==1600


MIXED_CASES = [
    ('port_short',0,'170kW입니다. 비수기 월 공통 전력량은 두 배로 바꿔줘.',
     {'demand':170,'peak_energy':12000,'quiet_energy':4000}),
    ('port_named',0,'비수기 월 공통 전력량은 두 배로 바꿔줘. 공통 동시 최대 부하는 170kW입니다.',
     {'demand':170,'peak_energy':12000,'quiet_energy':4000}),
    ('stockpile_short',1,'3m³/회입니다. 다우기 연간 살수 횟수는 절반으로 바꿔줘.',
     {'water_amount':3,'dry_passes':120,'wet_passes':20}),
    ('stockpile_named',1,'회당 살수량은 3m³/회입니다. 다우기 연간 살수 횟수는 절반으로 바꿔줘.',
     {'water_amount':3,'dry_passes':120,'wet_passes':20}),
    ('wheelwash_short',2,'4,500원/대입니다. 개별안 대당 세륜 운영비는 두 배로 바꿔줘.',
     {'shared_unit':4500,'shared_capacity':60,'sep_unit':8000}),
    ('wheelwash_named',2,'공용안 대당 세륜 운영비는 4,500원/대입니다. 개별안 대당 세륜 운영비는 두 배로 바꿔줘.',
     {'shared_unit':4500,'shared_capacity':60,'sep_unit':8000}),
]


@pytest.mark.parametrize('_name,index,reply,expected',MIXED_CASES,ids=[case[0] for case in MIXED_CASES])
def test_correction_and_relative_edit_apply_with_the_earlier_inputs(_name,index,reply,expected,calls):
    module,setup,wording,_,_,issue=CASES[index]
    initial=setup()
    held=module.ask(wording,initial,use_llm=True,config=object())
    assert held['pending_recheck']['keys']==[issue] and not calls
    final=module.ask(reply,held,use_llm=True,config=object())
    assert calls==[expected]
    assert final['fields']==fields_after_edits(module,initial,expected)
    assert final['extraction']['ai_updates']==expected
    relative = next(edit for edit in final['extraction']['contextual_edits'] if edit['operation']=='scale')
    assert relative['quote'] in reply and relative['after']==expected[relative['key']]


def test_relative_edit_can_wait_for_the_single_required_value_across_a_saved_session(calls):
    module,setup,wording,reply,_,_=CASES[0]
    initial=setup()
    held=module.ask(wording,initial)
    held=module.ask('비수기 월 공통 전력량은 두 배로 바꿔줘.',held,use_llm=True,config=object())
    assert not calls and held['result']==initial['result'] and held['fields']==initial['fields']
    assert '동시 최대 부하' in held['clarification']['prompt']
    assert 'source_draft' in held['pending_recheck'] and held['input_disambiguation']['fields']==['demand']
    restored=snapshot(held,{},held['messages'])['state']
    final=module.ask(reply,restored,use_llm=True,config=object())
    assert calls==[dict(peak_energy=12000,quiet_energy=4000,demand=170)]
    assert module.work(final)['annual']==80_000 and not final.get('input_disambiguation')


def test_whole_month_and_relative_edit_apply_without_rounding_the_saved_partial_date(calls):
    initial=port.scenario()
    original='성수기는 9월 15일부터 이듬해 1월까지입니다. 성수기 월 공통 전력량은 12,000kWh/월입니다.'
    held=port.ask(original,initial)
    final=port.ask('9월입니다. 비수기 월 공통 전력량을 두 배로 바꿔줘.',held,use_llm=True,config=object())
    assert calls==[dict(start=9,end=1,peak_energy=12000,quiet_energy=4000)]
    assert port.work(final)['annual']==88_000
    assert port.work(final)['months']==[9,10,11,12,1]


def test_edit_to_a_staged_value_does_not_guess_between_the_two_possible_bases(calls):
    module,setup,wording,_,_,_=CASES[0]
    initial=setup()
    held=module.ask(wording,initial)
    reply=module.ask('170kW입니다. 성수기 월 공통 전력량은 두 배로 바꿔줘.',held,use_llm=True,config=object())
    assert not calls and reply['result']==initial['result'] and reply['fields']==initial['fields']
    assert '확정값과 보관한 값' in reply['clarification']['prompt']
    final=module.ask('22,000kWh/월입니다.',reply,use_llm=True,config=object())
    assert calls==[dict(peak_energy=22000,demand=170)]
    assert module.work(final)['annual']==104_000


def test_mixed_power_change_keeps_the_substitution_and_annual_output_on_the_first_record():
    module,setup,wording,_,_,_=CASES[0]
    final=module.ask(MIXED_CASES[0][2],module.ask(wording,setup()))
    app=AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\n'
                            'render(st.session_state["state"], st.session_state["regions"])')
    app.session_state['state']=final
    app.session_state['regions']=module.REGIONS
    app.run(timeout=45)
    assert not app.exception
    record=next(element.proto.body for element in app.get('html') if 'cw-calculation-record' in element.proto.body)
    assert '2,000 kWh/월 × 2 = 4,000 kWh/월' in record
    assert '4 × 12,000 + 8 × 4,000 = 80,000 kWh' in record
    assert '<dt>연간 공통 전력량</dt><dd>80,000 kWh</dd>' in record


BASIS_CASES = [
    ('port_saved',0,'170kW이고 보관한 성수기 월 공통 전력량 기준으로 두 배로 바꿔줘.',
     {'demand':170,'peak_energy':24000},'peak_energy','deferred',12000),
    ('port_fixed',0,'170kW입니다. 확정한 성수기 월 공통 전력량에서 두 배로 바꿔줘.',
     {'demand':170,'peak_energy':20000},'peak_energy','confirmed',10000),
    ('port_unique',0,'170kW이고 보관한 값 기준으로 두 배로 바꿔줘.',
     {'demand':170,'peak_energy':24000},'peak_energy','deferred',12000),
    ('port_join',0,'170kW로 정정하고 비수기 월 공통 전력량은 두 배로 바꿔줘.',
     {'demand':170,'peak_energy':12000,'quiet_energy':4000},'quiet_energy',None,2000),
    ('stockpile_saved',1,'3m³/회로 정정하고 보관한 건조기 연간 살수 횟수에서 20회/년 늘려줘.',
     {'water_amount':3,'dry_passes':140},'dry_passes','deferred',120),
    ('wheelwash_fixed',2,'4,500원/대이고 확정한 공용 세륜장 시간당 처리능력에서 두 배로 바꿔줘.',
     {'shared_unit':4500,'shared_capacity':100},'shared_capacity','confirmed',50),
]


@pytest.mark.parametrize('_name,index,reply,expected,key,basis,before',BASIS_CASES,ids=[case[0] for case in BASIS_CASES])
def test_confirmations_and_spoken_connections_preserve_the_named_basis(_name,index,reply,expected,key,basis,before,calls):
    module,setup,wording,*_=CASES[index]
    initial=setup()
    held=module.ask(wording,initial)
    final=module.ask(reply,held,use_llm=True,config=object())
    assert calls==[expected] and final['fields']==fields_after_edits(module,initial,expected)
    edit=next(item for item in final['extraction']['contextual_edits'] if item['key']==key)
    assert (edit.get('base_kind'),edit['before'],edit['after'])==(basis,before,expected[key])
    assert edit['quote'] in reply
    if basis=='deferred':
        assert edit['base_quote'] in wording


@pytest.mark.parametrize('second',[
    '보관한 성수기 월 공통 전력량에서 비수기 월 공통 전력량을 두 배로 바꿔줘.',
    '보관한 성수기 월 공통 전력량을 두 배로 하고 확정한 성수기 월 공통 전력량을 두 배로 바꿔줘.',
])
def test_mismatched_or_conflicting_bases_keep_the_preceding_record(second,calls):
    module,setup,wording,*_=CASES[0]
    initial=setup()
    held=module.ask(wording,initial)
    result=module.ask('170kW이고 '+second,held,use_llm=True,config=object())
    assert not calls and result['result']==initial['result'] and result['fields']==initial['fields']
    assert result['clarification']['prompt']
