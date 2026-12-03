from pathlib import Path

import clicomap
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.reporting.cheongju_incinerator_evidence import PAIR_DAYS_TABLE
from clicomap.reporting.incinerator_reference import build as build_incinerator
from scripts.research.audit_novice_policy_flow import questions
from portfolio_support import resources


ROOT = Path(clicomap.__file__).resolve().parents[1]


def ask(number, step=1, state=None):
    _, turns = list(questions(ROOT/'data/evaluations/2026-11-12/novice-flow-1000.txt'))[number-1]
    return respond(state, turns[step-1], resources(), today='2026-11-12')


def test_city_and_industrial_stack_do_not_select_a_municipal_incinerator():
    state = ask(216)
    assert state['route'] != 'incinerator_reference'
    assert not state['result'] or state['result']['kind'] != 'incinerator_reference'


def test_both_requested_sites_compare_equal_cost_bases_and_zero_denominator():
    result = ask(160)['result']
    validate_result(result)
    assert result['adapter_request']['fields']['sites'] == ['영월', '양평']
    rows = result['tables']['영월·양평 동일 항목의 유지관리비 비교']
    assert rows[0]['소각량_톤'] == 0 and rows[0]['공표_유지관리비_원_톤'] is None
    assert rows[0]['공표_유지관리비_원'] == 1_400_000_000 and rows[0]['결산_운영지출_원'] is None
    assert rows[1]['공표_유지관리비_원'] == 2_634_000_000 and rows[1]['결산_운영지출_원'] == 1_993_273_650
    legacy = build_incinerator(['영월','양평'], [2024], result['adapter_request']['question'])
    validate_result(legacy)
    assert '영월·양평 동일 항목의 유지관리비 비교' not in legacy['tables']


def test_both_pollutants_are_present_at_each_date_and_original_units():
    original = ask(221)
    result = original['result']
    validate_result(result)
    selection = result['adapter_request']['fields']['daily']
    assert selection['measures'] == ['dust_mg_m3', 'co_ppm']
    assert 'mg/m³' in result['summary'] and '일산화탄소(CO)' in result['summary'] and 'ppm' in result['summary']
    days = result['tables'][PAIR_DAYS_TABLE]
    assert len(days) == 28 and days[0]['날짜'] == '2025-02-01' and days[-1]['날짜'] == '2025-02-28'
    assert {'1호기 먼지 (mg/m³)', '2호기 먼지 (mg/m³)', '1호기 일산화탄소(CO) (ppm)', '2호기 일산화탄소(CO) (ppm)'} <= days[0].keys()
    assert PAIR_DAYS_TABLE in exports(result)['html']
    narrowed = ask(221, 2, original)['result']
    assert narrowed['adapter_request']['fields']['daily']['measure'] == 'dust_mg_m3'
    assert narrowed['adapter_request']['fields']['daily']['measures'] == ['dust_mg_m3', 'co_ppm']
    assert '공표된 원자료 단위 mg/m³' in narrowed['summary']
    assert 'PM2.5' not in narrowed['summary']


def test_target_date_followup_does_not_turn_negated_issue_date_into_next_day():
    original = ask(589)
    changed = ask(589, 2, original)
    assert changed['result']['document'] == original['result']['document']
    assert changed['result']['document']['target_date'] == '2026-03-05'
    revision = respond(original, '기준일은 3월 5일이고 대상일이 아닙니다.', resources(), today='2026-11-12')
    assert revision['result']['document']['target_date'] == '2026-03-06'


def test_explicit_day_span_with_prior_year_and_month_stays_a_paired_review():
    original = ask(581)
    assert original['result']['kind'] == 'forecast_review'
    assert original['forecast_context']['review_window'] == ['2025-02-01', '2025-02-28']
    changed = ask(581, 2, original)
    assert changed['result']['kind'] == 'forecast_review'
    assert changed['forecast_context']['review_window'] == ['2025-02-01', '2025-02-28']
    assert '보간하지' in changed['messages'][-1]['content']
