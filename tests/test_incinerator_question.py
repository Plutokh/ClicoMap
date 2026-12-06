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


def test_yeongwol_contract_value_wording_opens_the_verified_contract_table():
    state = ask('강원 영월군입니다. 여과포 수리 계약의 최초 금액과 실제 지급액을 비교합니다. '
                '계약액 변경이 있던 건의 원문을 어떤 표로 대조할 수 있나요?')
    assert state['fields']['focus']=='contracts'
    rows=state['result']['tables']['영월 교체·정비 계약금과 지급액']
    assert rows and all(row['출처'] and row['계약금_원']>=0 for row in rows)
    assert '누적 지급액' in state['messages'][-1]['content']
YANGPYEONG = '양평군 소각시설 2023~2024년 가동과 굴뚝 관측을 비교해줘'
FINANCE = ('경기 양평군입니다. 예산 보고서의 백만원과 결산서의 원이 섞여 있습니다. '
           '2024년 소각시설 유지관리비와 실제 운영 결산 지출을 모두 원으로 표시해주세요.')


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


def test_yeongwol_monthly_payment_uses_payment_date_and_keeps_contracts_distinct():
    from clicomap.reporting.calculation_record import build

    first = ask('영월군 소각장 2024년 10월과 11월 위탁 지급액을 비교해줘')
    followup = ask('실제 지급일을 기준으로 나눠주세요.', first)
    result = followup['result']
    assert result['adapter_request']['fields']['payment_months'] == ['2024-10', '2024-11']
    assert [item['value'] for item in result['metrics']] == [160_467_840, None, 52_099_430, 27_422_760]
    assert '지급일 2024-11-06' in result['summary']
    assert '연결 장부에 지급 기록 없음' in result['summary']
    _, equations, outputs = build(result)
    assert equations[0].expression == '14,018,910 + 129,302,360 + 17,146,570'
    assert equations[0].analysis_value == '160,467,840 원'
    assert any(item.expression == '장부에서 미확인' for item in outputs)
    validate_result(result)
    spanning = ask('영월군 소각장의 2024년 10월~2025년 1월 위탁 지급액을 비교해줘')['result']
    assert spanning['adapter_request']['fields']['payment_months'] == ['2024-10', '2024-11', '2024-12', '2025-01']
    assert len(build(spanning)[1]) == 2
    january = [row for row in spanning['tables']['영월 요청 월의 실제 지급일과 금액']
               if row['실제_지급일'].startswith('2025-01-') and row['계약번호'] == '202400213469']
    assert sum(row['회차_지급액_원'] for row in january) == 107_205_240
    validate_result(spanning)


def test_yangpyeong_settlements_preserve_cash_spending_and_carryover():
    result = ask('양평군 소각시설의 2023~2025년 운영비와 증설 사업비를 알려줘')['result']
    rows = result['tables']['양평군 소각시설 운영·증설 결산']
    assert [row['운영_실제지출_원'] for row in rows] == [2_062_987_020, 1_993_273_650, 2_027_537_260]
    assert [row['운영_지출_원_톤'] for row in rows] == [180_802, 164_701, '소각량 추가 확인']
    assert all(row['운영_예산현액_원'] == row['운영_실제지출_원'] + row['운영_집행잔액_원'] for row in rows)
    assert all(row['증설_지출_원'] == 0 and row['증설_다음연도_이월액_원'] == 322_950_000 for row in rows)
    assert '예산현액 전액' in result['summary']
    assert '1,993,273,650원' in result['summary']


def test_yangpyeong_stays_in_capital_settlements_after_a_short_finance_followup():
    from clicomap.reporting.calculation_record import build
    from clicomap.reporting.incinerator_reference import CAPITAL_TABLE

    initial = ask('양평군 소각시설의 2023~2025년 증설 예산현액·실제 지출·이월을 나란히 보여주세요.')
    followup = ask('감축량과 연결하지 말고 회계 기록만 볼게요.', initial)['result']
    assert followup['adapter_request']['fields']['years'] == [2023, 2024, 2025]
    rows = followup['tables'][CAPITAL_TABLE]
    assert len(rows) == 3 and all(row['실제지출_원'] == 0 and row['다음연도_이월액_원'] == 322_950_000 for row in rows)
    assert all(line.expression == '322,950,000 − 0 − 322,950,000 = 0원' for line in build(followup)[1])
    assert '감축량' not in followup['summary']
    validate_result(followup)


def test_yangpyeong_finance_carries_scope_year_and_precision_into_analysis():
    from clicomap.reporting.calculation_record import build
    from clicomap.reporting.yangpyeong_incinerator_cost import TABLE

    first = ask(FINANCE)
    row, = first['result']['tables'][TABLE]
    assert row['유지관리비_백만원'] == 2634
    assert row['유지관리비_원'] == 2_634_000_000 and row['운영_실제지출_원'] == 1_993_273_650
    assert row['소각량_톤'] == 12_102.4
    assert row['전국통계_공공소각_행'] == 66 and row['운영_결산_PDF쪽'] == 362
    assert '집계 항목이 다릅니다' in first['result']['summary']
    assert '2,634 × 1,000,000 = 2,634,000,000원' in build(first['result'])[1][0].expression
    validate_result(first['result'])
    operating = ask('시설 운영비에서 증설은 빼주세요.', first)
    assert operating['fields']['finance'] == {'scope': 'operating', 'places': 0}
    assert operating['fields']['years'] == [2024]
    assert operating['history'][-1]['result'] == first['result']
    assert '이월액은 운영 지출에 포함하지 않습니다' in operating['result']['summary']
    second = ask('소수점 둘째 자리까지 보여주세요.', operating)
    result = second['result']
    validate_result(result)
    assert '유지관리비_원' not in result['tables'][TABLE][0]
    assert result['tables'][TABLE][0]['운영_지출_원_톤'] == 164700.69
    inputs, steps, outputs = build(result)
    assert any('12,102.4톤' in item.expression and '362쪽' in item.expression for item in inputs)
    assert steps[0].expression == '1,993,273,650 ÷ 12,102.4 ≈ 164,700.69원/톤'
    assert '164,700.69원/톤' in outputs[0].expression and '164,700.69원/톤' in exports(result)['html']
    assert 'PDF 362쪽' in exports(result)['html'] and '비용 대입식' in exports(result)['html']
    pending = ask('소수점 1~3자리로 해줘.', second)
    assert pending['result'] == second['result'] and pending['result_revision'] == second['revision']
    later = ask('그럼 2025년은?', second)['result']
    assert later['tables'][TABLE][0]['운영_실제지출_원'] == 2_027_537_260
    assert later['tables'][TABLE][0]['운영_지출_원_톤'] is None
    assert '같은 해 소각량 추가 확인' in later['summary']
    corrected = ask('2025년 말고 2024년으로 바꿔 주세요.', ask('그럼 2025년은?', second))
    assert corrected['fields']['years'] == [2024]
    assert corrected['result']['tables'][TABLE][0]['운영_지출_원_톤'] == 164700.69


@pytest.mark.parametrize('question', [
    '톤당 비용의 소수점 반올림을 바꾸면 어떻게 보이나요?',
    '공표자료의 단위 변환과 실제 지출 수치의 출처를 각각 확인해주세요.',
    '집계 범위가 달라 발생하는 차이와 단위 변환을 구분해주세요.',
])
def test_yangpyeong_document_question_explains_units_before_confirming_case(question):
    initial = ask('경기 양평군입니다. 예산 보고서의 백만원과 결산서의 원이 섞여 있습니다. '+question)
    assert initial['result'] is None and initial['fields']['years'] == []
    assert '1백만원은 1,000,000원' in initial['messages'][-1]['content']
    assert initial['clarification']['prompt'] == '어느 시설과 연도의 자료인가요?'
    chosen = ask(initial['clarification']['choices'][0], initial)
    assert chosen['fields']['years'] == [2024] and chosen['result']
    validate_result(chosen['result'])


def test_yangpyeong_failed_llm_input_does_not_change_the_existing_result(monkeypatch):
    from clicomap.assistant import incinerator_question, provider

    original = ask(FINANCE)
    def reject(*args, **kwargs):
        raise provider.ProviderError('schema_mismatch')
    monkeypatch.setattr(incinerator_question, 'select', reject)
    failed = incinerator_question.try_respond(original, '소수점 2자리로 해줘.', '2026-11-21', config=True)
    assert failed['fields'] == original['fields'] and failed['result'] == original['result']
    assert failed['result_revision'] == original['revision']
    assert failed['extraction']['interpreter'] == 'llm_rejected'


def test_yangpyeong_reports_available_years_without_displacing_other_cost_ledgers():
    from clicomap.reporting.incinerator_reference import CAPITAL_TABLE
    from clicomap.reporting.yangpyeong_incinerator_cost import TABLE

    state = ask('양평군 소각시설에서 결산으로 지급한 운영비만 써서 톤당 비용을 비교할 수 있는 해가 몇 년인가요?')
    assert [row['연도'] for row in state['result']['tables'][TABLE]] == [2023, 2024]
    assert '둘 다' not in state['result']['summary']
    assert '2개입니다' in state['messages'][-1]['content']
    capital = ask('양평군 2023~2025년 소각시설의 증설 지출란이 빈칸인지 0원으로 공표됐는지 원표 쪽수도 알려주세요.')
    assert CAPITAL_TABLE in capital['result']['tables']
    separate = ask('양평군 소각시설 유지관리비·증설비·하수처리장 처분비를 2024년 결산과 맞춰 별도 표시해줘.')
    assert '양평 하수처리장 월별 처분' in separate['result']['tables']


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
