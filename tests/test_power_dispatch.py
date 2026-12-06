import json

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for


REGIONS = [{'code':'44180','name':'충청남도 보령시'}, {'code':'44825','name':'충청남도 태안군'}]
OPENING = '보령시에서 겨울마다 석탄발전 출력을 낮추면 질소산화물과 황산화물이 어느 달에 가장 많이 줄어요?'
MONTHS = '매년 12월과 2월만이고 1월은 제외해 주세요.'
SITE = '보령발전본부 3호기입니다.'
DECEMBER = '12월 NOx 기준 120kg, 대안 90kg, SOx 기준 0.06톤, 대안 20kg.'
FEBRUARY = '2월 NOx 기준 100kg, 대안 60kg, SOx 기준 55kg, 대안 25kg.'
SAME = '같은 호기·월의 굴뚝 배출량입니다.'


def ask(text, state=None, **options):
    return respond(state,text,{'regions':REGIONS},today='2026-12-02',**options)


def ready():
    return ask(SAME,ask(FEBRUARY,ask(DECEMBER,ask(SITE,ask(MONTHS,ask(OPENING))))))


def test_month_only_followup_keeps_scope_and_defers_ranking_until_complete():
    first = ask(OPENING)
    assert first['route']=='coal_emissions'
    assert first['result']['document']['dispatch_months']==[12,1,2]
    assert not first['result']['metrics']
    assert 'ppm' in first['result']['document']['source_snapshot']['sources'][0]['locator']
    state = ask(MONTHS,first)
    assert state['fields']['region']=='충청남도 보령시'
    assert state['fields']['dispatch_species']==['NOx','SOx']
    assert state['result']['document']['dispatch_months']==[12,2]
    assert set(state['pending_recheck']['keys'])=={'dispatch_site','dispatch_unit'}
    state = ask(DECEMBER,ask(SAME,ask(SITE,state)))
    assert {row['value'] for row in state['result']['metrics']}=={30,40}
    assert not state['result']['document']['dispatch_rankings']
    assert set(state['pending_recheck']['keys'])=={f'dispatch_2_{p}_{side}' for p in ('NOx','SOx') for side in ('before','after')}


def test_same_pair_physical_inputs_show_the_same_values_in_calculation_record():
    state = ready()
    result = state['result']
    assert not state.get('pending_recheck')
    assert result['document']['dispatch_rankings']=={'NOx':{'months':[2],'avoided_kg':40},'SOx':{'months':[12],'avoided_kg':40}}
    assert method_for(result)=='power_dispatch'
    applied,equations,outputs = build(result)
    assert any('기준 60 kg · 감발 적용 20 kg' in row.expression for row in applied)
    assert any(row.expression=='60 − 20 = 40 kg' for row in equations)
    assert any(row.label=='12월 SOx 순감축' and row.expression=='40 kg' for row in outputs)
    assert validate_result(json.loads(exports(result)['json']))==result


def test_followup_can_correct_one_cell_or_change_month_without_reentering_values():
    state = ready()
    changed = ask('2월 NOx 대안 70kg으로 정정할게요.',state)
    assert changed['fields']['dispatch_2_NOx_before']==100
    assert changed['fields']['dispatch_2_SOx_after']==25
    assert changed['result']['document']['dispatch_rankings']['NOx']=={'months':[12,2],'avoided_kg':30}
    narrowed = ask('2월은 빼 주세요.',changed)
    assert narrowed['result']['document']['dispatch_months']==[12]
    assert not narrowed.get('pending_recheck')
    new_unit = ask('대상 4호기로 바꿔주세요.',narrowed)
    assert new_unit['fields']['dispatch_unit']=='4호기'
    assert not new_unit['result']['metrics'] and 'dispatch_12_NOx_before' in new_unit['pending_recheck']['keys']


def test_structured_retry_and_grounding_confirm_only_the_new_fields(monkeypatch):
    def select_all(_prompt,payload,_schema,**_options):
        assert all(row['quote'] in payload['question'] for row in payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',select_all)
    state = ask(SITE,ask(MONTHS,ask(OPENING)),use_llm=True,config={})
    fields = checklist(state,REGIONS)
    text = to_question(fields,{'dispatch_12_NOx_before':120,'dispatch_12_NOx_after':90})
    changed = ask(text,state,use_llm=True,config={})
    assert changed['extraction']['applied_fields']=={'dispatch_12_NOx_before':120,'dispatch_12_NOx_after':90}
    assert not changed['result']['metrics']


def test_unsupported_pollutant_and_concentration_do_not_fill_mass_cells():
    state = ask(SITE,ask(MONTHS,ask(OPENING)))
    measured = ask('12월 NOx 기준 30ppm, 감발 적용 20ppm입니다.',state)
    assert measured['fields']==state['fields'] and not measured['result']['metrics']
    assert '운전·유량' in measured['clarification']['prompt']
    partial = ask('12월 SOx 기준 14kg, PM10 대안 5kg입니다.',state)
    assert partial['fields']['dispatch_12_SOx_before']==14
    assert 'dispatch_12_SOx_after' not in partial['fields']


def test_first_question_can_supply_months_and_masses_together():
    state = ask('보령시 보령발전본부 3호기 석탄발전 출력을 줄일 때 NOx와 SOx를 12월과 2월만 비교해 주세요. '
                +DECEMBER+' '+FEBRUARY+' '+SAME)
    assert state['result'], (state['route'],state['messages'][-1])
    assert state['result']['document']['dispatch_months']==[12,2]
    assert state['result']['document']['dispatch_rankings']['NOx']['months']==[2]


def test_unrelated_month_and_out_of_scope_pair_do_not_change_saved_data():
    state = ready()
    unrelated = ask('3월 여행 일정 추천해줘.',state)
    assert unrelated['result']==state['result']
    different = ask('입력한 호기가 서로 다릅니다.',state)
    assert len(different['result']['metrics'])==0
    assert different['pending_recheck']['keys']==['dispatch_basis']


def test_replacing_one_month_keeps_the_others_and_requests_only_new_month_mass():
    state = ask('2월을 3월로 바꿔주세요.',ready())
    doc = state['result']['document']
    assert doc['dispatch_months']==[12,3]
    assert not doc['dispatch_rankings']
    assert {row['month'] for row in doc['dispatch_rows']}=={12}
    assert set(state['pending_recheck']['keys'])=={f'dispatch_3_{p}_{side}' for p in ('NOx','SOx') for side in ('before','after')}


def test_national_replacement_generation_uses_a_wider_boundary():
    state = ask('충남 태안군입니다. 겨울에 석탄발전 호기 한 대의 낮 시간 출력을 줄이려 합니다. '
                '감소분을 다른 지역 LNG 발전으로 전량 메우면 전국 NOx와 SOx는 어떻게 달라져요?')
    assert state['fields'].get('intent')=='power_replacement'
    assert '석탄발전에서 줄인 양' in state['messages'][-1]['content']
    assert 'dispatch_proof' not in state['result']['document']
