from copy import deepcopy
import json

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.data_access import cheongju_incinerator as data
from clicomap.dashboard.cheongju_incinerator_case import _figure
from clicomap.planning.documents import fingerprint
from clicomap.reporting.cheongju_incinerator_evidence import (
    ANNUAL_TABLE, COVERAGE_TABLE, DAILY_TABLE, MONTH_TABLE, PAIR_TABLE, PERMIT_LIMIT, SENSITIVITY_TABLE,
)
from clicomap.reporting.incinerator_reference import build
from portfolio_support import resources


QUESTION = '청주권 광역소각시설 2025년 2월 1호기와 2호기 처리량·NOx 농도를 비교해줘'
JAN_FEB = '충북 청주시입니다. 광역소각시설의 2025년 1월과 2월 기록을 비교합니다.'
PAIR = f'{JAN_FEB} 호기 1과 2의 먼지 농도를 같은 날로 맞춰주세요.'


def ask(text, state=None):
    return respond(state, text, resources(), today='2026-11-11')


def test_coverage_preserves_reported_zero_and_unpublished_dates_separately():
    assert len(data.load()) == 211
    observation = data.summarize(data.default_selection())
    first, second = observation['coverage']
    assert (first['recorded_days'], first['zero_throughput_days'], first['all_zero_concentration_days']) == (121, 2, 3)
    assert (second['recorded_days'], second['no_record_days']) == (90, 31)
    zero_throughput = [row['date'] for row in observation['days'] if row['status'] == data.ZERO_THROUGHPUT]
    assert zero_throughput == ['2025-02-11', '2025-02-12']
    assert observation['comparisons'][0]['days'] == 86
    chart = _figure(observation['days'], data.FURNACES, 'nox_ppm')
    assert chart.data[0].y[chart.data[0].x.index('2025-02-11')] == 0
    assert chart.data[1].y[chart.data[1].x.index('2025-02-11')] is None
    assert chart.data[2].y[0] is None
    assert chart.data[1].y[chart.data[1].x.index('2025-02-10')] is None


def test_zero_throughput_sensitivity_uses_the_same_dates_and_matches_the_record():
    from clicomap.reporting.calculation_record import build as calculate_record
    from clicomap.reporting.cheongju_incinerator_evidence import SENSITIVITY_TABLE

    state = ask('청주 광역소각시설의 2025년 3월 두 호기 처리량이 0인 날을 빼면 먼지 농도 평균이 달라져요?')
    march = state['result']
    validate_result(march)
    assert [(r['원값_포함_일수'], r['제외_후_일수'], r['평균_변화']) for r in march['tables'][SENSITIVITY_TABLE]] == [(31, 31, 0), (31, 31, 0)]
    assert '0톤으로 제외할 날짜가 없어 평균은 같습니다' in march['summary']

    feb = ask('2월로 바꿔주세요.', state)['result']
    validate_result(feb)
    first, second = feb['tables'][SENSITIVITY_TABLE]
    assert (first['원값_포함_일수'], first['제외_후_일수']) == (26, 24)
    assert first['원값_합계'] == pytest.approx(first['제외_후_합계'])
    assert first['평균_변화'] > 0 and second['원값_포함_일수'] == 26
    inputs, equations, outputs = calculate_record(feb)
    assert any('26일 → 24일' in item.expression for item in inputs)
    assert len(equations) == 4 and all(item.analysis_value.endswith('mg/m³') for item in equations)
    assert 'mg/m³' in outputs[0].expression


def test_february_uses_only_same_dates_and_exports_both_values():
    result = ask(QUESTION)['result']
    assert result['adapter_request']['fields']['daily'] == {
        'start': '2025-02-01', 'end': '2025-02-28', 'furnaces': ['1호기', '2호기'], 'measure': 'nox_ppm',
    }
    comparison = next(row for row in result['tables'][PAIR_TABLE] if row['지표'] == '질소산화물(NOx)')
    assert comparison['비교일수'] == 24
    assert comparison['호기1_평균'] == pytest.approx(27.383)
    assert comparison['호기2_평균'] == pytest.approx(6.21)
    assert len(result['tables'][DAILY_TABLE]) == 56
    assert json.loads(exports(result)['json']) == result
    assert 'https://www.data.go.kr/data/15140933/fileData.do' in exports(result)['html']
    assert len(result['tables'][ANNUAL_TABLE]) == 4
    assert '114.07억 원' not in result['summary']
    altered = deepcopy(result)
    altered['tables'][PAIR_TABLE][0]['비교일수'] += 1
    altered.pop('seal')
    altered['seal'] = fingerprint(altered)
    with pytest.raises(ValueError, match='일치하지 않습니다'):
        validate_result(altered)


def test_annual_totals_use_one_workbook_row_and_preserve_reporting_scope():
    state = ask('청주 소각시설 2023년과 2024년 연간 처리량과 유지관리비를 비교해줘')
    result = state['result']
    assert result['adapter_request']['fields']['annual'] == {'years': [2023, 2024], 'priority': True}
    assert '126,989.3톤' in result['summary'] and '114.07억 원' in result['summary']
    assert '2023년 대비 2024년 처리량은 +3.3%' in result['summary']
    assert '유지관리비는 공표값이 같습니다' in result['summary']
    assert result['tables'][ANNUAL_TABLE][1]['톤당_유지관리비_원'] == 89_826
    assert result['tables'][ANNUAL_TABLE][1]['원표_행'] == 87
    assert '호기별·일별 비용' in exports(result)['html']

    older = ask('2021년은?', state)['result']
    assert older['tables'][ANNUAL_TABLE][0]['비교_범위'] == '시설명·허가일 대조 필요'
    assert PERMIT_LIMIT in older['limitations']
    missing = ask('2025년은?', state)['result']
    assert ANNUAL_TABLE not in missing['tables']
    assert '2025년 연간 처리량·유지관리비는 연결된 원표에서 확인하지 못했습니다' in missing['summary']
    monthly = ask('2024년 12월 운영비는?', state)['result']
    assert not monthly['adapter_request']['fields']['annual']['priority']
    assert '일별 운영비' in monthly['summary'] and '114.07억 원' not in monthly['summary']
    mixed = ask('청주 소각시설 2024년 유지관리비와 NOx 농도를 알려줘')['result']
    assert mixed['adapter_request']['fields']['daily']['end'] == '2024-12-31'
    assert PAIR_TABLE not in mixed['tables']
    old_result = build(['청주'], [2025], QUESTION, daily={
        'start': '2025-02-01', 'end': '2025-02-28', 'furnaces': ['1호기', '2호기'], 'measure': 'nox_ppm',
    })
    assert 'annual' not in old_result['adapter_request']['fields']
    validate_result(old_result)


def test_followups_and_incomplete_coverage_do_not_silently_change_dates():
    first = ask(QUESTION)
    short = ask('11~12일은?', first)
    assert short['result']['adapter_request']['fields']['daily']['start'] == '2025-02-11'
    assert PAIR_TABLE not in short['result']['tables']
    rows = short['result']['tables'][DAILY_TABLE]
    assert [row['처리량_톤'] for row in rows] == [0, 0, 216.91, 210.74]
    assert '확보하지 못했습니다' in short['result']['summary']
    second = ask('3월 2호기 SOx만 보여줘', short)
    assert second['result']['adapter_request']['fields']['daily'] == {
        'start': '2025-03-01', 'end': '2025-03-31', 'furnaces': ['2호기'], 'measure': 'sox_ppm',
    }
    assert len(second['result']['tables'][DAILY_TABLE]) == 31
    assert second['history'][-1]['result'] == short['result']
    december = ask('청주 소각로 2024년 12월 두 호기 비교')['result']
    assert december['tables'][COVERAGE_TABLE][1]['공표_처리량_합계_톤'] is None
    absent = ask('청주 소각로 2025년 4월은?')['result']
    assert DAILY_TABLE not in absent['tables']
    assert absent['tables'][COVERAGE_TABLE][0]['요청일수'] == 30
    disjoint = ask('청주 소각로 2025년 1월과 3월을 비교해줘')
    assert not disjoint['result'] and '시작일과 종료일' in disjoint['messages'][-1]['content']
    continuous = ask('청주 소각로 2024년 12월~2025년 3월 전체 기록')['result']
    assert len(continuous['tables'][DAILY_TABLE]) == 242
    unknown_furnace = ask('청주 소각로 3호기를 보여줘')
    assert unknown_furnace['result'] is None and '1호기와 2호기' in unknown_furnace['messages'][-1]['content']
    unsupported = ask('청주 소각로 2025년 2월 초미세먼지 배출량과 비용을 알려줘')['result']['summary']
    assert '입경별 농도' in unsupported and '배출가스 유량' in unsupported and '실제 지출' in unsupported


def test_adjacent_months_match_each_dates_and_use_independent_annual_scope():
    from clicomap.reporting.calculation_record import build as calculate_record

    state = ask(PAIR)
    result = state['result']
    daily = state['fields']['daily']
    assert daily['furnaces']==['1호기','2호기'] and daily['measure']=='dust_mg_m3'
    assert (daily['start'],daily['end'])==('2025-01-01','2025-02-28')
    rows = result['tables'][MONTH_TABLE]
    assert [(r['월'],r['호기'],r['유효_일수'],r['평균']) for r in rows]==[
        ('2025-01','1호기',31,1.594),('2025-01','2호기',31,.357),
        ('2025-02','1호기',24,1.525),('2025-02','2호기',24,.365)]
    assert [item.expression for item in calculate_record(result)[1]]==['49.4 ÷ 31','11.08 ÷ 31','36.6 ÷ 24','8.76 ÷ 24']
    narrowed = ask('1월과 2월 비교입니다. 2호기만 남겨서 2월의 일별 값을 다시 보여주세요.',state)
    single = narrowed['fields']['daily']
    assert (single['start'],single['end'],single['furnaces'],single['measure'])==('2025-02-01','2025-02-28',['2호기'],'dust_mg_m3')
    assert len(narrowed['result']['tables'][DAILY_TABLE])==28 and single['show_daily_values']
    assert all(row['호기']=='2호기' and row['날짜'].startswith('2025-02') for row in narrowed['result']['tables'][DAILY_TABLE])
    cost = ask('2024년 연간 유지비는 이번 결과에서 별도로 보고 싶어요.',state)
    assert cost['fields']['daily']==daily and cost['fields']['annual']=={'years':[2024],'priority':True}
    assert cost['result']['tables'][ANNUAL_TABLE][0]['톤당_유지관리비_원']==89_826
    assert '11,407,000,000 ÷ 126,989.3' in [item.expression for item in calculate_record(cost['result'])[1]]
    assert '일별 탭' in cost['messages'][-1]['content']
    validate_result(cost['result'])
    replacement = ask('1월 말고 2월을 보여줘.',state)
    assert replacement['fields']['daily']['start']=='2025-02-01'
    ambiguous = ask('2월만 제외해줘.',state)
    assert ambiguous['result'] is None and '제외할 날짜' in ambiguous['clarification']['prompt']


def test_scope_review_uses_real_prior_or_requests_its_conditions():
    question = '비교 기간과 호기가 바뀐 부분을 보여주세요.'
    standalone = ask(f'{JAN_FEB} {question}')
    assert standalone['fields']['await_previous_scope'] and '이전 기간과 호기' in standalone['clarification']['prompt']
    previous = ask('이전에는 2025년 1월 1호기였어요.',standalone)
    assert previous['result']==standalone['result'] and previous['result_revision']==standalone['revision']
    assert '입력한 이전' in previous['messages'][-1]['content'] and '1호기 → 1호기·2호기' in previous['messages'][-1]['content']
    base = ask(PAIR)
    latest = ask('2월 2호기만 보여주세요.',base)
    saved = ask(question,latest)
    assert '분석 #1' in saved['messages'][-1]['content']
    assert '2025-01-01 ~ 2025-02-28 → 2025-02-01 ~ 2025-02-28' in saved['messages'][-1]['content']
    assert '1호기·2호기 → 2호기' in saved['messages'][-1]['content']
    assert ask('2025년 서울 강남구 차량 통행 규제를 평가해줘.',latest)['route']!='incinerator_reference'


def test_dust_units_followup_preserves_carbon_monoxide_and_both_substitutions():
    from clicomap.reporting.calculation_record import build as calculate_record

    base = ask('청주 소각장 2025년 2월 같은 날짜의 1호기와 2호기 먼지와 일산화탄소 농도를 보여줘.')
    preserved = ask('먼지는 PM2.5로 바꾸지 말고 원자료 단위 그대로 보여주세요.',base)
    result = preserved['result']
    assert preserved['fields']['daily']['measures']==['dust_mg_m3','co_ppm']
    assert '굴뚝 먼지는 공표된 원자료 단위 mg/m³' in result['summary']
    equations = calculate_record(result)[1]
    assert [row.label for row in equations]==['먼지','일산화탄소(CO)']
    assert all('1호기' in row.expression and '2호기' in row.expression and '÷ 24' in row.expression for row in equations)
    assert equations[0].analysis_value.endswith('mg/m³') and equations[1].analysis_value.endswith('ppm')
    validate_result(result)


def test_zero_comparison_qualifies_baseline_and_retains_the_dates():
    question = '처리량이 0인 날을 제외했는지 이전 분석과 다시 비교하고 싶어요.'
    first = ask(f'{JAN_FEB} {question}')
    assert '같은 조건의 이전 계산' in first['messages'][-1]['content']
    first_rows = first['result']['tables'][SENSITIVITY_TABLE]
    assert [(r['원값_포함_일수'],r['제외_후_일수']) for r in first_rows]==[(57,55),(57,55)]
    before = ask(PAIR)
    next_state = ask(question,before)
    assert '이전 분석의 기본 평균은 처리량 0톤 날짜를 제외' in next_state['messages'][-1]['content']
    assert next_state['fields']['daily']['measure']=='dust_mg_m3'
    assert next_state['history'][-1]['result']==before['result']


def test_groq_confirms_literal_inputs_without_replacing_an_accepted_result(monkeypatch):
    from clicomap.assistant import provider

    seen = []

    def accept(instructions,payload,schema,**kwargs):
        seen.append(payload)
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',accept)
    settings = dict(today='2026-11-21',use_llm=True,config=object())
    base = respond(None,PAIR,resources(),**settings)
    applied = base['extraction']['applied_fields']
    assert applied['daily_window']=={'start':'2025-01-01','end':'2025-02-28'}
    assert applied['furnaces']==['1호기','2호기'] and applied['measures']==['dust_mg_m3']
    assert all(row['quote'] in PAIR for row in seen[0]['source_inputs'])

    def reject(*args,**kwargs):
        raise provider.ProviderError('timeout')

    monkeypatch.setattr(provider,'request_json',reject)
    failed = respond(base,'2월 2호기만요.',resources(),**settings)
    assert failed['result']==base['result'] and failed['result_revision']==base['revision']
    assert failed['fields']==base['fields'] and failed['extraction']['interpreter']=='llm_rejected'


def test_cheongju_renders_the_selected_period_in_result_workspace(monkeypatch):
    from clicomap.dashboard import conversation_workspace as ui

    monkeypatch.setattr(ui, '_settings', lambda: (None, False))
    monkeypatch.setattr(ui, '_resources', lambda: (resources(), []))
    monkeypatch.setattr(ui, 'browser_profile', lambda: None)
    app = AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',
                              default_timeout=30).run()
    app.chat_input(key='cw_message').set_value(QUESTION).run()
    assert not app.exception
    assert app.session_state['cw_view'] == '결과'
    assert [tab.label for tab in app.tabs][:3] == ['처리량과 굴뚝 농도', '같은 날 비교', '원자료와 해석']
    app.chat_input(key='cw_message').set_value('3월은?').run()
    assert not app.exception and 'cw_history_error' not in app.session_state
    assert any('2025-03-01 ~ 2025-03-31' in caption.value for caption in app.caption)
    app.button(key='cw_nav_model').click().run()
    assert app.session_state['cw_view']=='모형 구현'
    app.button(key='cw_nav_chat').click().run()
    app.chat_input(key='cw_message').set_value('2024년 연간 유지비는 이번 결과에서 별도로 보고 싶어요.').run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert app.session_state['cw_state']['fields']['daily']['start']=='2025-03-01'
    assert '114.07억 원' in app.session_state['cw_state']['result']['summary']
