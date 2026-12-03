from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import respond
from clicomap.assistant.sector_portfolio_question import CONFIRM, PUBLIC_CONFIRM, PUBLIC_SELECT
from clicomap.reporting.pathway_audit import comparable_budget
from clicomap.reporting.pathway_selection import explain_pathway
from clicomap.reporting.policy_pathways import validate_result


RESOURCES = {'regions': [{'code': '31140', 'name': '울산광역시 남구'}]}
QUESTION = ('울산 남구에서 2027년 1월부터 1년간 총 사업비 예산 1억원으로 산업 방지시설과 도로 먼지 저감을 조합해 '
            '직접 PM10 감축량을 최대화해줘.')
INDUSTRY = ('산업 방지시설은 개소당 설치비 3,000만원, 개소당 월 운영비 50만원, 최대 2개소, '
            '개소당 연간 직접 PM10 1,200kg 감축, 준비기간 2개월.')
ROAD = ('도로 먼지 저감은 구간당 설치비 1,000만원, 구간당 월 운영비 25만원, 최대 5개 구간, '
        '구간당 연간 직접 PM10 270kg 감축, 준비기간 0개월.')


def test_joint_question_collects_compatible_inputs_and_reconciles_selected_plan():
    state = respond(None, QUESTION, RESOURCES)
    assert state['result'] is None and state['route'] == 'sector_pathway_setup'
    assert all(name in state['clarification']['prompt'] for name in ('산업 방지시설', '도로 먼지 저감'))
    state = respond(state, INDUSTRY, RESOURCES)
    assert state['result'] is None and state['clarification']['choices'] == []
    state = respond(state, ROAD, RESOURCES)
    assert state['clarification']['choices'] == [CONFIRM]
    state = respond(state, CONFIRM, RESOURCES)
    result = state['result']
    assert result['kind'] == 'pathway'
    trace = explain_pathway(result['document'])
    assert trace['declared'] and trace['spend'] == 96_000_000 and trace['cash'] == 4_000_000
    assert trace['total'] == 2540
    assert [(r['quantity'], r['cost'], r['contribution_kg'], r['reason']) for r in trace['rows']] == [
        (2, 70_000_000, 2000, '총 물량 상한 도달'), (2, 26_000_000, 540, '월별 가용 예산 부족'),
    ]
    app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\n'
                              'render(st.session_state["saved_state"])', default_timeout=25)
    app.session_state['saved_state'] = state
    app.run()
    assert not app.exception
    html = next(element.proto.body for element in app.get('html') if 'cw-model-selection' in element.proto.body)
    assert all(item in html for item in ('0.96억원', '2,540.00 kg', '540.00 kg', '선택된 발주 일정', '월별 가용 예산 부족'))


def test_an_unmodeled_joint_constraint_cannot_be_silently_dropped_at_confirmation():
    state = respond(None, ' '.join((QUESTION, INDUSTRY, ROAD)), RESOURCES)
    assert state['clarification']['choices'] == [CONFIRM]
    state = respond(state, '도로 먼지 저감의 건강편익도 함께 적용해줘.', RESOURCES)
    assert state['clarification']['choices'] == []
    assert respond(state, CONFIRM, RESOURCES)['result'] is None


def test_public_sector_reference_survives_budget_change_and_keeps_unknown_cost_out():
    resources = {'regions': [{'code': '31170', 'name': '울산광역시 동구'}]}
    state = respond(None, QUESTION.replace('울산 남구', '울산 동구'), resources)
    assert state['clarification']['choices'] == [PUBLIC_SELECT]
    state = respond(state, PUBLIC_SELECT, resources)
    assert state['clarification']['choices'] == [PUBLIC_CONFIRM]
    state = respond(state, PUBLIC_CONFIRM, resources)

    baseline = explain_pathway(validate_result(state['result'])['document'])
    assert baseline['spend'] == 99_850_443 and baseline['cash'] == 149_557
    assert baseline['rows'][0]['orders'] == [('2027-01', 1)]
    assert baseline['rows'][0]['first_effect'] == '2027-03'
    assert sorted(round(kg, 2) for _, kg in baseline['applied_cases']) == [422.45, 434.00, 491.03, 502.57]
    assert [(row['id'], row['quantity']) for row in baseline['rows']] == [
        ('industry_control', 1), ('road_rental', 0), ('road_extra', 5),
    ]
    assert baseline['one_day_rental']['cost'] == 99_232_234
    assert baseline['road_operations']['contract_krw'] == 56_061_000
    assert baseline['road_operations']['annual_cleaning_km'] == 9915
    assert baseline['screened']['capex_krw'] == 288_864_000
    assert baseline['screened']['annual_pm10_kg'] == 1029.8
    assert '총예산 초과' in baseline['screened']['reason']

    state = respond(state, '첫해 예산을 9,500만원으로 바꿔줘', resources)
    revised = explain_pathway(validate_result(state['result'])['document'])
    assert revised['spend'] == 94_954_443 and revised['cash'] == 45_557
    assert revised['rows'][0]['orders'] == [('2027-03', 1)]
    assert revised['rows'][0]['first_effect'] == '2027-05'
    assert sorted(round(kg, 2) for _, kg in revised['applied_cases']) == [333.34, 337.96, 388.20, 392.82]
    assert revised['rows'][-1]['quantity'] == 2 and revised['rows'][-1]['operation'] == 655_000
    assert revised['one_day_rental']['industry_order_month'] == '2027-04'
    assert revised['reference'] == baseline['reference']

    state = respond(state, '첫해 예산을 3억원으로 바꿔줘', resources)
    higher = explain_pathway(state['result']['document'])
    assert '전체 운영비와 작업계획 확인 필요' in higher['screened']['reason']
    assert [(row['id'], row['quantity']) for row in higher['rows']] == [
        ('industry_control', 2), ('road_rental', 55), ('road_extra', 20),
    ]

    held = respond(state,'청소차는 빼줘.',resources)
    assert held['result']==state['result']
    assert len(held['clarification']['choices'])==2
    excluded=respond(held,'임차',resources)
    assert [p['id'] for p in excluded['result']['document']['request']['policies']]==['industry_control','road_extra']
    assert excluded['fields']['pathway_request']['budget_krw']==state['fields']['pathway_request']['budget_krw']


def test_namgu_keeps_unverified_road_days_out_of_the_main_plan():
    state = respond(None, QUESTION + ' 국내 공개자료로 비교해줘.', RESOURCES)
    assert state['clarification']['choices'] == [PUBLIC_CONFIRM]
    assert '319,848,750원' in state['clarification']['prompt']
    state = respond(state, PUBLIC_CONFIRM, RESOURCES)
    first = explain_pathway(validate_result(state['result'])['document'])
    assert [row['id'] for row in first['rows']] == ['industry_control']
    assert first['spend'] == 98_212_943 and first['cash'] == 1_787_057
    assert round(first['total'], 2) == 410.90
    extra = first['local_comparison']['trace']['rows'][-1]
    assert extra['quantity'] == 7 and round(extra['contribution_kg'], 2) == 5.65
    assert first['local_comparison']['package']['order_month'] == '2027-10'
    assert first['local_comparison']['package']['spend'] == 99_412_193
    assert first['screened']['capex_krw'] == 319_848_750

    state = respond(state, '첫해 예산을 9,500만원으로 바꿔줘', RESOURCES)
    revised = explain_pathway(validate_result(state['result'])['document'])
    assert revised['reference'] == first['reference']
    assert revised['spend'] == 94_299_443 and round(revised['total'], 2) == 328.72
    alternative = revised['local_comparison']
    assert alternative['trace']['rows'][-1]['quantity'] == 2
    assert alternative['one_day_rental']['industry_order_month'] == '2027-04'
    assert alternative['package']['pre_op_floor'] == 97_455_443 and not alternative['package']['fits_installation']
    audit = revised['audit']
    assert round(audit['rows'][-1]['lower'], 2) == 328.72
    assert round(audit['rows'][-1]['upper'], 2) == 383.59
    assert audit['rows'][-1]['cash'] == 700_557
    assert audit['example']['month'] == '2027-05'
    assert comparable_budget(state['result']['document'], state['history'])['gap'] == 3_212_943
    app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\n'
                              'render(st.session_state["saved_state"])', default_timeout=25)
    app.session_state['saved_state'] = state
    app.run()
    assert not app.exception
    assert '정책 전후 농도' in [tab.label for tab in app.tabs]
    html = next(element.proto.body for element in app.get('html') if 'cw-model-selection' in element.proto.body)
    assert all(value in html for value in ('94,299,443원', '319,848,750원', '운행일지·추가 배차 여력', '최소 발주 일수와 단가'))
