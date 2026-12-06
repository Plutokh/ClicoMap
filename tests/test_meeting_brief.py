from copy import deepcopy

import pandas as pd
import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.interpretation import create as trace, validate as validate_trace
from clicomap.assistant.meeting_brief_question import OPEN, VIEW, selected_record
from clicomap.dashboard.conversation_history import HistoryStore, new_id
from clicomap.reporting import process_brief
from clicomap.reporting.calculation_record import build
from clicomap.reporting.worked_model import EquationValue


QUESTION = ('서울 강남구에서 차량 운행제한을 2027-01-04부터 이틀 동안 하고 '
            'NOx 순감축률 10%, 초기비 500만원, 일 운영비 200만원, 일 절감액 100만원으로 계산해줘.')
MEETING = '정책 담당자 회의에 쓸 건데 사업비·가동 변화·배출 변화가 어떤 순서로 연결됐는지 한 장으로 보여줘요.'
REGIONS = [{'code':'11680','name':'서울특별시 강남구'},{'code':'26350','name':'부산광역시 해운대구'}]


@pytest.fixture
def resources():
    from clicomap.scenarios.regional import POLICY_SECTORS
    sectors = sorted(set(POLICY_SECTORS['vehicle_restriction']) | set(POLICY_SECTORS['industrial_control']))
    return dict(regions=REGIONS,versions={'public':'snapshot'},capss=pd.DataFrame([
        dict(sgg_code='11680',year=2023,sector=sector,nox_tpy=365,pm25_tpy=3.65) for sector in sectors]))


def ask(text, resources, state=None, **options):
    return respond(state,text,resources,today='2026-11-21',**options)


def briefing(state, candidate='vehicle_restriction', displayed_species=()):
    revision,result = selected_record(state)
    validate_result(result)
    return process_brief.create(result,revision,build(result),candidate=candidate,displayed_species=displayed_species)


def values(report,column):
    return {row.label:row.expression for row in report['columns'][column]}


def test_read_only_keeps_the_original_inputs_and_presents_three_stages_even_if_resources_change(resources):
    original = ask(QUESTION,resources)
    replacement = deepcopy(resources)
    replacement['capss']['nox_tpy'] = 99999
    view = ask(MEETING,replacement,original)
    assert view['view_request']==VIEW and view['result']==original['result']
    assert view['history']==[] and view['fields']==original['fields']
    assert view['result_revision']==original['revision'] and view['revision']>original['revision']
    report = briefing(view)
    assert report['revision']==original['revision']
    assert values(report,1)['총지출']=='500 + 200 × 2 = 900 만원'
    assert values(report,1)['순현재비용']=='500 + (200 − 100) × 2 ≈ 700 만원'
    assert values(report,2)['NOx 순감축']=='0.2 t'
    rendered = process_brief.html(report)
    assert '계산 기록 #1' in rendered and '0.2 t' in rendered and 'A4 landscape' in rendered
    assert process_brief.proof_markup(report['columns']) in rendered


def test_named_history_uses_older_result_without_switching_the_active_calculation(resources):
    original = ask(QUESTION,resources)
    latest = ask('예산 800만원',resources,original)
    selected = ask('계산 기록 #1의 사업비와 가동 조건을 회의용 한 장으로 정리해줘.',resources,latest)
    assert selected_record(selected)==(original['revision'],original['result'])
    assert selected['result']==latest['result'] and selected['fields']==latest['fields']
    history = HistoryStore()
    owner,thread = new_id(),new_id()
    history.save(owner,thread,selected,{},selected['messages'])
    loaded = history.load(owner,thread)['state']
    assert selected_record(loaded)==selected_record(selected)
    assert {item['revision'] for item in history.analyses(owner)}=={original['revision'],latest['revision']}
    current = ask(OPEN,resources,selected)
    assert selected_record(current)==(latest['revision'],latest['result'])
    assert values(briefing(current),2)['총지출 예산 판정']=='한도 800만원 · 초과'


def test_unknown_or_conflicting_record_and_region_never_fall_back_to_the_current_record(resources):
    initial = ask(QUESTION,resources)
    for question,expected in (
        ('계산 기록 #9의 사업비를 한 장으로 정리해줘.','#9을 찾지 못했습니다'),
        ('계산 기록 #1와 계산 기록 #2 사업비를 한 장으로 보여줘.','기록을 하나'),
        ('부산 해운대구 분석의 사업비를 회의용 한 장으로 정리해줘.','요청하신 지역'),
        ('지난 분석을 회의용 한 장으로 정리해줘.','어느 기록'),
    ):
        held = ask(question,resources,initial)
        assert held['result']==initial['result'] and held['view_request']=='대화'
        assert 'meeting_brief' not in held and expected in held['messages'][-1]['content']
    empty = ask(MEETING,resources)
    assert empty['result'] is None and '기록 메뉴' in empty['messages'][-1]['content']


def test_explicit_budget_change_is_applied_before_opening_its_new_summary(resources):
    original = ask(QUESTION,resources)
    reviewed = ask(MEETING,resources,original)
    edited = ask('같은 조건에서 예산만 800만원으로 바꿔서 회의용 한 장으로 정리해줘.',resources,reviewed)
    assert edited['view_request']==VIEW and edited['result']!=original['result']
    assert edited['result']['document']['request']['budget_million']==8
    assert selected_record(edited)[1]==edited['result']
    assert values(briefing(edited),2)['총지출 예산 판정']=='한도 800만원 · 초과'
    assert [row['revision'] for row in edited['history']]==[original['revision']]


@pytest.mark.parametrize('wording,key,value,metric',[
    ('대안 사용량을 절반으로 줄이고 새 계산을 회의용 한 장으로 보여줘.','policy_quantity',600,60),
    ('대안 사용량만 절반으로 줄여줘. 계산 과정을 한 장으로 보여줘.','policy_quantity',600,60),
    ('대안 사용량을 800L로 바꿔서 회의용 한 장으로 정리해줘.','policy_quantity',800,80),
    ('기준 사용량은 그대로 두고 대안 사용량만 반으로 낮추고 회의용으로 새 계산 과정을 한 장으로 보여줘.',
     'policy_quantity',600,60),
])
def test_edit_and_output_request_only_passes_changed_inputs_to_provider(monkeypatch,wording,key,value,metric):
    from clicomap.assistant.conversation_state import calculation_source
    from test_dialogue_updates import VOC, ask as ask_voc

    received = []

    def approve(_instructions, payload, _schema, **_kwargs):
        received.extend(payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',approve)
    original = ask_voc(None,VOC)
    new = ask_voc(original,wording,use_llm=True,config=object())
    assert new['view_request']==VIEW and not new['clarification']
    assert new['fields']=={**original['fields'],key:value}
    assert new['messages'][-2]['content']==wording
    assert new['result']['metrics'][1]['value']==metric
    assert [(item['key'],item['value']) for item in received]==[(key,value)]
    assert received[0]['quote'] in wording and '한 장' not in received[0]['quote']
    revision,result = selected_record(new)
    assert revision==new['revision'] and result==new['result']
    frozen = calculation_source(new)
    assert len(frozen['confirmed_inputs'])==1 and frozen['confirmed_inputs'][0]['quote']==received[0]['quote']
    report = briefing(new,candidate=None)
    assert report['columns'][1] and any(f'{metric} kg' in row for row in values(report,2).values())


def test_queued_one_page_output_survives_reading_the_old_record_and_reopening(monkeypatch):
    from clicomap.assistant.grounded_reply import turn_extraction
    from clicomap.dashboard.conversation_history import snapshot
    from test_dialogue_updates import VOC, ask as ask_voc

    original = ask_voc(None,VOC)
    waiting = ask_voc(original,'사용량만 반으로 줄이고 결과를 회의용 한 장으로 보여줘.')
    assert waiting['view_request']=='대화' and waiting['result']==original['result']
    assert waiting['input_disambiguation']['fields']==['base_quantity','policy_quantity']
    old_view = ask_voc(waiting,OPEN)
    assert selected_record(old_view)[1]==original['result']
    restored = snapshot(old_view,{},old_view['messages'])['state']
    calls = []

    def approve(_instructions, payload, _schema, **_kwargs):
        calls.extend(payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',approve)
    result = ask_voc(restored,'대안 사용량이요.',use_llm=True,config=object())
    assert result['view_request']==VIEW and not result['clarification']
    assert selected_record(result)[1]==result['result'] and result['fields']['policy_quantity']==600
    assert 'pending' not in result['meeting_brief']
    assert turn_extraction(result)['interpreter']=='compatible_llm'
    row, = calls
    assert row['quote']=='사용량만 반으로 줄이고' and row['field_quote']=='대안 사용량이요.'


@pytest.mark.parametrize('wording,record_index',[
    ('대안 사용량을 800L로 바꿔서 계산 기록 #1을 회의용 한 장으로 정리해줘.',0),
    ('대안 사용량을 800L로 바꾸고 기록 #1의 결과만 한 장으로 보여줘.',0),
    ('계산 기록 #1을 회의용 한 장으로 보여주고, 대안 사용량을 800L로 바꿔줘.',0),
    ('대안 사용량을 800L로 바꾸고 변경 전 결과를 회의용으로 한 장 보여줘.',1),
])
def test_combined_edit_and_presentation_can_address_two_distinct_results(wording,record_index,monkeypatch):
    from test_dialogue_updates import VOC, ask as ask_voc

    original = ask_voc(None,VOC)
    latest = ask_voc(original,'대안 사용량을 900L로 바꿔줘.')
    candidates = []

    def approve(_instructions,payload,_schema,**_kwargs):
        candidates.extend(payload['source_inputs'])
        return {'input_ids':[item['id'] for item in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',approve)
    changed = ask_voc(latest,wording,use_llm=True,config=object())
    shown = [original,latest][record_index]
    assert changed['view_request']==VIEW and changed['messages'][-2]['content']==wording
    assert selected_record(changed)==(shown['revision'],shown['result'])
    assert changed['fields']['policy_quantity']==800 and changed['result']['metrics'][1]['value']==80
    assert [(item['key'],item['value']) for item in candidates]==[('policy_quantity',800)]
    assert '기록' not in candidates[0]['quote'] and candidates[0]['quote'] in wording
    assert values(briefing(changed,candidate=None),2)['대안 함유 VOC']==f'{(120,90)[record_index]} kg'


@pytest.mark.parametrize('cue,expected',[
    ('지난 계산을','어느 기록'),
    ('계산 기록 #99를','#99'),
    ('계산 기록 #1과 계산 기록 #2를','기록을 하나'),
])
def test_historical_output_ambiguity_does_not_change_the_valid_new_calculation(cue,expected):
    from test_dialogue_updates import VOC, ask as ask_voc

    original = ask_voc(None,VOC)
    latest = ask_voc(original,'대안 사용량을 900L로 바꿔줘.')
    newer = ask_voc(latest,f'대안 사용량을 800L로 바꾸고, {cue} 회의용 한 장으로 보여줘.')
    assert newer['result']['metrics'][1]['value']==80 and newer.get('view_request')!=VIEW
    assert expected in newer['messages'][-1]['content'] and not newer.get('meeting_brief')


def test_reference_used_to_change_input_does_not_become_the_requested_output_record():
    from test_dialogue_updates import VOC, ask as ask_voc

    original = ask_voc(None,VOC)
    latest = ask_voc(original,'대안 사용량을 900L로 바꿔줘.')
    restored = ask_voc(latest,'계산 기록 #1의 대안 사용량으로 되돌려줘. 새 계산을 회의용 한 장으로 보여줘.')
    assert restored['fields']==original['fields'] and restored['view_request']==VIEW
    assert restored['extraction']['contextual_edit']['source_revision']==original['revision']
    assert selected_record(restored)==(restored['revision'],restored['result'])


def test_historical_output_target_survives_field_clarification_and_history_restore():
    from clicomap.dashboard.conversation_history import snapshot
    from test_dialogue_updates import VOC, ask as ask_voc

    original = ask_voc(None,VOC)
    latest = ask_voc(original,'대안 사용량을 900L로 바꿔줘.')
    waiting = ask_voc(latest,'사용량만 반으로 줄이고 계산 기록 #1을 회의용 한 장으로 보여줘.')
    assert waiting['view_request']=='대화' and waiting['result']==latest['result']
    restored = snapshot(waiting,{},waiting['messages'])['state']
    edited = ask_voc(restored,'대안 사용량이요.')
    assert edited['view_request']==VIEW and edited['result']['metrics'][1]['value']==45
    assert selected_record(edited)==(original['revision'],original['result'])


def test_pending_output_does_not_apply_to_a_new_policy():
    from test_dialogue_updates import SHORE, VOC, ask as ask_shared

    waiting = ask_shared(ask_shared(None,VOC),'사용량만 반으로 줄이고 결과를 회의용 한 장으로 보여줘.')
    other = ask_shared(waiting,SHORE)
    assert other['result']!=waiting['result'] and other.get('view_request')!=VIEW
    assert not (other.get('meeting_brief') or {}).get('pending')


def test_public_data_and_missing_cost_remain_distinct_in_the_printout(resources):
    original = ask(QUESTION.split(', 초기비')[0]+'로 계산해줘.',resources)
    viewed = ask(OPEN,resources,original)
    report = briefing(viewed,displayed_species=('PM2.5',))
    assert values(report,2)['총지출 · 2026년 가격']=='자료 미확보'
    assert values(report,2)['NOx 순감축']=='0.2 t'
    assert values(report,2)['PM2.5 순감축']=='산정 보류'
    assert '공표 배출량 통계' in process_brief.html(report)


def test_readonly_provider_scope_never_supplies_model_inputs(resources,monkeypatch):
    initial = ask(QUESTION,resources)
    received = []
    def select(instructions,payload,schema,**kwargs):
        received.extend(payload['source_inputs'])
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}
    monkeypatch.setattr(provider,'request_json',select)
    view = ask('계산 기록 #1의 사업비를 회의용 한 장으로 정리해줘.',resources,initial,use_llm=True,config=object())
    assert view['view_request']==VIEW and view['result']==initial['result']
    assert {row['key'] for row in received}=={'meeting_brief_view','meeting_brief_revision'}
    changed = ask('예산 800만원',resources,view)
    frozen = trace(changed['result'],changed['extraction'])
    assert validate_trace(frozen,changed['result'])==frozen
    assert all(not row['message'].startswith('계산 기록') for row in frozen['steps'])


def test_provider_error_preserves_the_model_and_has_a_direct_view_fallback(resources,monkeypatch):
    def unavailable(*args,**kwargs):
        raise provider.ProviderError('timeout')
    monkeypatch.setattr(provider,'request_json',unavailable)
    first = ask(QUESTION,resources)
    held = ask(MEETING,resources,first,use_llm=True,config=object())
    assert held['result']==first['result'] and held['extraction']['interpreter']=='llm_rejected'
    fallback = ask(OPEN,resources,held,use_llm=True,config=object())
    assert fallback['view_request']==VIEW and selected_record(fallback)[1]==first['result']


def test_generic_brief_keeps_its_original_equations_and_escapes_rendered_text(resources):
    first = ask(QUESTION,resources)
    rows = [EquationValue('<script>','값 < 2'),EquationValue('범위','긴 ' * 200)]
    report = process_brief.create(first['result'],1,[rows,rows,rows])
    assert report['columns']==[[rows[0]]]*3
    assert '나머지 항목' in report['note']
    assert '<script>' not in process_brief.html(report) and '값 &lt; 2' in process_brief.html(report)
