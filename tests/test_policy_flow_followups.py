from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.waste_scope_question import FACILITY, OPEN
from clicomap.dashboard.analysis_record_compare import compare_rows
from portfolio_support import resources


def test_ambiguous_incineration_preserves_city_and_accepts_both_branches():
    catalog = {**resources(), 'regions': [dict(code='43111', name='충청북도 청주시상당구'),
                                        dict(code='43112', name='충청북도 청주시서원구')]}
    question = '충북 청주시입니다. 보고서에 소각이라고 적혀 있는데 생활폐기물인지 농업 부산물인지 모르겠습니다. 두 활동을 확인하려면 어느 자료부터 봐야 하나요?'
    state = respond(None, question, catalog)
    assert state['result'] is None
    assert state['clarification']['choices'] == [FACILITY, OPEN]
    assert state['fields']['waste_region_label'] == '청주시'
    assert 'region' not in state['fields']
    chosen = respond(state, '시설 소각장이 아니라 논밭에서 태운 경우예요.', catalog)
    assert chosen['fields']['waste_scope'] == 'open_burning'
    assert '청주시' in chosen['messages'][-1]['content']
    assert '피한 노천소각량' in chosen['messages'][-1]['content']
    chosen = respond(state, FACILITY, catalog)
    assert chosen['fields']['waste_scope'] == 'facility'
    assert '시설명과 조회할 연도' in chosen['messages'][-1]['content']
    corrected = respond(state, '노천소각이 아니라 시설 소각이에요.', catalog)
    assert corrected['fields']['waste_scope'] == 'facility'
    lookup = respond(chosen, '청주시 광역소각장의 2024년 처리량과 연간 유지비를 톤당으로 보면 얼마예요?', catalog)
    assert lookup['result']['kind'] == 'incinerator_reference'


def test_yangpyeong_monthly_nox_uses_only_public_annual_value():
    state = respond(None, '양평군 소각장 2024년 질소산화물 기록을 월별로 보고, 결측이 있으면 표시해 주세요.', resources())
    result = state['result']
    validate_result(result)
    assert '월별 결측 여부는 이 파일에서 확인할 수 없습니다' in result['summary']
    assert result['metrics'][0]['unit'] == 'ppm'
    assert result['metrics'][0]['value'] == 13.16
    assert len(result['tables']['양평 질소산화물 연간 공표값']) == 1
    followup = respond(state, '2025년은요?', resources())
    assert followup['result']['adapter_request']['fields'] == dict(sites=['양평'], years=[2025], focus='monthly_nox')


def test_comparison_pairs_only_unique_rows_with_the_same_definition():
    def result(kind, *rows):
        return dict(kind=kind, metrics=[dict(label='질소산화물', value=value, unit=unit, basis=basis) for value, unit, basis in rows])

    base = result('stack_mass', (3, 'kg', '계산'))
    assert compare_rows(base, result('stack_mass', (4, 'kg', '계산')), 'metrics')[0]['변경'] == '값 변경'
    for alternative in (result('voc', (4, 'kg', '계산')), result('stack_mass', (4, 'ppm', '계산')),
                        result('stack_mass', (4, 'kg', '관측')), result('stack_mass', (4, 'kg', '계산'), (5, 'kg', '계산'))):
        rows = compare_rows(base, alternative, 'metrics')
        assert all(row['변경'] == '한쪽 기록에만 있음' for row in rows)


def test_saved_analysis_comparison_keeps_original_results_and_conversation(monkeypatch):
    from clicomap.dashboard import conversation_workspace as ui
    from clicomap.data_access.voc import load_voc

    catalog = resources()
    catalog['regions'].append(dict(code='28200', name='인천광역시 남동구'))
    catalog['voc'] = load_voc()
    monkeypatch.setattr(ui, '_settings', lambda: (None, False))
    monkeypatch.setattr(ui, '_resources', lambda: (catalog, []))
    monkeypatch.setattr(ui, 'browser_profile', lambda: None)
    app = AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()', default_timeout=30).run()

    def send(text):
        app.chat_input(key='cw_message').set_value(text).run()
        assert not app.exception

    send('인천 남동구에서 도료 1,000L를 450g/L에서 180g/L로 바꾸면 VOC가 얼마나 달라져요?')
    assert app.session_state['cw_state']['result']['kind'] == 'voc'
    send('기준 배출분율 70%, 대안 배출분율 50%로 계산해줘')
    assert app.session_state['cw_state']['result']['metrics'][2]['value'] == 225
    store = app.session_state['cw_history_store']
    owner = app.session_state['cw_history_owner']
    records = store.analyses(owner)
    assert len(records) == 2
    latest = app.session_state['cw_state']['result']['seal']
    assert store.analyses(owner, records[0]['saved'][:10]) == records
    send('작년에 본 정책안과 이번에 바꾼 정책안의 입력과 결과 차이를 한 화면에서 다시 확인하고 싶어요.')
    assert app.session_state['cw_view'] == '기록 비교'
    app.selectbox(key='cw_compare_base').select(records[1]['id']).run()
    app.selectbox(key='cw_compare_alternative').select(records[0]['id']).run()
    assert not app.exception
    assert [tab.label for tab in app.tabs] == ['입력·근거', '결과']
    assert any('225.0' in frame.value.to_string() for frame in app.dataframe)
    assert store.analyses(owner) == records
    assert app.session_state['cw_state']['result']['seal'] == latest
    send('대안 배출분율을 40%로 바꿔줘')
    assert app.session_state['cw_view'] == '대화'
    assert app.session_state['cw_state']['result']['metrics'][2]['value'] == 243
    app.button(key='cw_show_result').click().run()
    assert not app.exception and app.session_state['cw_view'] == '결과'
