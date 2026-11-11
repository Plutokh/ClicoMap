from copy import deepcopy
import json

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.data_access import cheongju_incinerator as data
from clicomap.dashboard.cheongju_incinerator_case import _figure
from clicomap.planning.documents import fingerprint
from clicomap.reporting.cheongju_incinerator_evidence import ANNUAL_TABLE, COVERAGE_TABLE, DAILY_TABLE, PAIR_TABLE, PERMIT_LIMIT
from clicomap.reporting.incinerator_reference import build
from portfolio_support import resources


QUESTION = '청주권 광역소각시설 2025년 2월 1호기와 2호기 처리량·NOx 농도를 비교해줘'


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
