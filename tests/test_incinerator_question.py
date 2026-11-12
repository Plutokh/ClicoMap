from copy import deepcopy
import json

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.data_access.yeongwol_incinerator_activity import load, reconcile_outsourcing
from clicomap.planning.documents import fingerprint
from portfolio_support import resources


YEONGWOL = '2024년 영월군 소각시설 운영비와 배출 감축 근거를 알려줘'
YANGPYEONG = '양평군 소각시설 2023~2024년 가동과 굴뚝 관측을 비교해줘'


def ask(text, state=None):
    return respond(state, text, resources(), today='2026-11-11')


def test_yeongwol_payment_uses_selected_cashflow_and_preserves_zero_throughput():
    result = ask(YEONGWOL)['result']
    assert result['kind'] == 'incinerator_reference'
    metrics = {row['label']: row['value'] for row in result['metrics']}
    assert metrics['영월 2024년 소각량'] == 0
    assert metrics['영월 소각폐기물 하반기 위탁처리 확인 지급액'] == 147_494_760
    assert metrics['영월 생활폐기물 연간 위탁처리 확인 지급액'] == 1_011_479_500
    assert '영월 교체 사업 확인 지급액' not in metrics
    assert all(row['지급월'].startswith('2024-') for row in result['tables']['영월 월별 확인 지급'])
    assert '배출구 농도·유량과 처리량' in result['summary']
    assert '전 기간 지급액은 254,700,000원' in result['summary']
    both_years = ask('영월 소각장 위탁비 2024~2025년 알려줘')['result']
    assert '2024년 소각폐기물 하반기 위탁처리 실제 지급은 147,494,760원' in both_years['summary']
    assert any(row['지급월'] == '2025-01' and row['지급액_원'] == 107_205_240 for row in both_years['tables']['영월 월별 확인 지급'])
    ledger = both_years['tables']['영월 월별 확인 지급']
    assert sum(row['지급액_원'] for row in ledger if row['계약번호'] == '202400210418') == 1_011_479_500
    assert sum(row['지급액_원'] for row in ledger if row['계약번호'] == '202400213469') == 254_700_000
    contract = deepcopy(load()['annual_outsourcing'])
    assert contract['shutdown_change_dates'] == ['2024-08-12', '2024-10-08']
    contract['amendments'][1]['total_krw'] += 1
    with pytest.raises(ValueError, match='회차와 금액'):
        reconcile_outsourcing(contract)


def test_yangpyeong_followup_changes_year_and_keeps_cost_scopes():
    first = ask(YANGPYEONG)
    assert '-25.8%' in first['result']['summary']
    assert '12,102.4톤으로 전년보다 6.1%' in first['result']['summary']
    assert len(first['result']['tables']['양평 하수처리장 월별 처분']) == 24
    changed = ask('그럼 2025년은?', first)
    assert changed['result']['adapter_request']['fields']['years'] == [2025]
    assert changed['history'][-1]['result'] == first['result']
    assert '2024년까지 확인' in changed['result']['summary']
    assert {row['label'] for row in changed['result']['metrics']} == {
        '양평 2025년 하수처리장 처분비', '양평 2025년 소각시설 운영 지출액',
    }
    assert '양평 하수처리장 월별 처분' in exports(changed['result'])['html']
    assert json.loads(exports(changed['result'])['json']) == changed['result']
    budget = ask('올해는?', changed)['result']
    assert budget['metrics'][0]['basis'] == '1차 추경 편성액'


def test_yangpyeong_settlements_preserve_cash_spending_and_carryover():
    result = ask('양평군 소각시설의 2023~2025년 운영비와 증설 사업비를 알려줘')['result']
    rows = result['tables']['양평군 소각시설 운영·증설 결산']
    assert [row['운영_실제지출_원'] for row in rows] == [2_062_987_020, 1_993_273_650, 2_027_537_260]
    assert [row['운영_지출_원_톤'] for row in rows] == [180_802, 164_701, '소각량 추가 확인']
    assert all(row['운영_예산현액_원'] == row['운영_실제지출_원'] + row['운영_집행잔액_원'] for row in rows)
    assert all(row['증설_지출_원'] == 0 and row['증설_다음연도_이월액_원'] == 322_950_000 for row in rows)
    assert '예산현액 전액' in result['summary']
    assert '1,993,273,650원' in result['summary']


def test_historical_records_do_not_override_future_or_other_policies():
    previous = ask(YANGPYEONG)
    for question in ('양평군 소각시설을 내년에 중단하면 얼마나 줄어?', '서울 전기버스와 양평군 소각시설 예산을 비교해줘'):
        result = ask(question, previous).get('result')
        assert result is None or result['kind'] != 'incinerator_reference'
    both = ask('2024년 영월·양평 소각시설 공개 실적을 비교해줘')['result']
    assert len(both['document']['case_ids']) == 2
    altered = deepcopy(both)
    altered['metrics'][0]['value'] = 1
    altered.pop('seal')
    altered['seal'] = fingerprint(altered)
    with pytest.raises(ValueError, match='일치하지 않습니다'):
        validate_result(altered)


def test_answer_opens_directly_with_detail_and_downloads(monkeypatch):
    from clicomap.dashboard import conversation_workspace as ui

    monkeypatch.setattr(ui, '_settings', lambda: (None, False))
    monkeypatch.setattr(ui, '_resources', lambda: (resources(), []))
    monkeypatch.setattr(ui, 'browser_profile', lambda: None)
    app = AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',
                              default_timeout=30).run()
    app.chat_input(key='cw_message').set_value(YANGPYEONG).run()
    assert not app.exception
    assert app.session_state['cw_view'] == '결과'
    assert [tab.label for tab in app.tabs][:2] == ['요청 연도 자료', '전체 사례와 시계열']
    assert any('12,102.4톤' in caption.value for caption in app.caption)
    assert len(app.get('download_button')) >= 3
    app.chat_input(key='cw_message').set_value('그럼 2025년은?').run()
    assert not app.exception
    assert 'cw_history_error' not in app.session_state
    store, owner = (app.session_state[key] for key in ('cw_history_store', 'cw_history_owner'))
    analysis_ids = [entry['id'] for entry in store.analyses(owner)]
    assert len(analysis_ids) == 2
    assert [store.load(owner, analysis_id, analysis=True)['state']['fields']['years'] for analysis_id in analysis_ids] == [
        [2025], [2023, 2024],
    ]
