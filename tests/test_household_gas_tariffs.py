import json

import pytest

from calendar_support import resources
from clicomap.assistant.conversation import exports, new_state, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.portfolio_parse import CONFIRM
from clicomap.data_access.household_gas_tariffs import load_household_gas_tariffs, reference
from clicomap.dashboard.answer_presentation import calculation_inputs
from clicomap.reporting.calendar_policy import energy, selected


def test_archive_uses_opening_month_and_keeps_missing_or_unmapped_areas_empty():
    data = load_household_gas_tariffs()
    assert len(data[1]) == 66 * 27
    early = reference(data, '11680', '2023-05-15', '2026-11-12')
    late = reference(data, '11680', '2023-05-16', '2026-11-12')
    assert (early['effective_date'], late['effective_date']) == ('2023-05-01', '2023-05-16')
    assert early['krw_per_mj'] != late['krw_per_mj']
    assert reference(data, '11680', '2022-03-01', '2026-11-12') is None
    assert reference(data, '41111', '2027-01-01', '2026-11-12') is None  # 경기 다사업자 요금


def test_public_rate_is_applied_and_replayed_with_its_reference_then_user_can_override():
    data = resources()
    data['household_gas_tariffs'] = load_household_gas_tariffs()
    question = '울산 남구에서2027-01-01부터6개월간 LNG 보일러100대를 교체하면 연료비가 얼마나 줄까요?'
    state = respond(new_state(), question, data, today='2026-11-12')
    assert '2026-07-01 울산광역시' in state['clarification']['prompt']
    state = respond(state, CONFIRM, data, today='2026-11-12')
    result = state['result']
    document = result['document']
    rate = document['source_snapshot']['public_gas_rate']
    values = selected(document)['energy_by_shape']['national_monthly']
    assert rate['krw_per_mj'] == pytest.approx(22.8770)
    assert rate['locator'].endswith('주택난방용 개별난방')
    assert values['variable_cost_reduction_range_krw'] == pytest.approx([
        values['gas_reduction_m3'] * 22.8770 * 41.0, values['gas_reduction_m3'] * 22.8770 * 44.4,
    ])
    assert '2026-07-01 공표단가' in result['summary']
    assert any('2026-07-01 공표값 고정' in value for _, value in calculation_inputs(result))
    assert '울산광역시' in energy(document)[0]['비용범위']
    saved = exports(result)
    assert validate_result(json.loads(saved['json'])) == result
    assert '경동도시가스 · 울산지역 요금체계' in saved['html']

    updated = respond(state, '가스단가1200원/m³로 바꿔줘.', data, today='2026-11-12')['result']['document']
    assert 'public_gas_rate' not in updated['source_snapshot']
    assert updated['request']['gas_price_krw_m3'] == 1200
    priced = selected(updated)['energy_by_shape']['national_monthly']
    assert priced['variable_cost_reduction_krw'] == pytest.approx(priced['gas_reduction_m3'] * 1200)


def test_local_rates_require_matching_area_and_available_date_and_preserve_sealed_price_in_calculation():
    from clicomap.reporting.calculation_record import build
    from clicomap.reporting.worked_model import substitutions

    bundle = load_household_gas_tariffs()
    assert reference(bundle, '28260', '2026-07-31', '2026-11-21') is None
    assert reference(bundle, '41131', '2027-01-01', '2026-10-31') is None
    assert reference(bundle, '41830', '2027-01-01', '2026-11-21') is None  # 양평 일부 공급
    assert reference(bundle, '31140', '2026-06-30', '2026-11-21')['krw_per_mj'] == 22.818
    for code, amount in [('28260', 22.5084), ('41135', 22.6226), ('41450', 22.6226),
                         ('26110', 23.2186), ('11620', 22.5268)]:
        assert reference(bundle, code, '2027-01-01', '2026-11-21')['krw_per_mj'] == amount
    data = resources()
    data['household_gas_tariffs'] = bundle
    data['regions'].extend((dict(code='28260', name='인천광역시 서구'), dict(code='41135', name='경기도 성남시 분당구')))
    for name, price in [('인천 서구', 22.5084), ('경기 성남시 분당구', 22.6226)]:
        state = respond(new_state(), f'{name}에서2027-01-01부터6개월간 LNG 보일러100대를 교체하면 연료비가 얼마나 줄까요?',
                        data, today='2026-11-21')
        result = respond(state, CONFIRM, data, today='2026-11-21')['result']
        values = selected(result['document'])['energy_by_shape']['national_monthly']
        savings = values['variable_cost_reduction_range_krw']
        assert savings == pytest.approx([values['gas_reduction_m3'] * price * calorific for calorific in [41, 44.4]])
        for worked in (None, substitutions(result)):
            inputs, equations, outputs = build(result, worked=worked)
            assert f'{price}원/MJ' in inputs[0].expression and f'{price}원/MJ' in equations[0].expression
            assert outputs[0].expression == '~'.join(f'{round(value):,}' for value in savings)+'원'


def test_haeyang_tariffs_use_confirmed_service_areas_and_date():
    bundle = load_household_gas_tariffs()
    suncheon = reference(bundle, '46150', '2027-01-01', '2026-11-21')
    assert suncheon['effective_date'] == '2026-11-01' and '전남도시가스' in suncheon['area']
    assert reference(bundle, '46170', '2026-10-31', '2026-11-21')['effective_date'] == '2025-12-01'
    data = resources()
    data['household_gas_tariffs'] = bundle
    data['regions'].extend((dict(code='29200', name='광주광역시 광산구'), dict(code='46170', name='전라남도 나주시')))
    for name, price in [('광주 광산구', 23.2970), ('전남 나주시', 24.3031)]:
        state = respond(new_state(), f'{name}에서 2027-01-01부터6개월간 LNG 보일러100대를 교체하면 연료비가 얼마나 줄까요?',
                        data, today='2026-11-21')
        checked = respond(state, CONFIRM, data, today='2026-11-21')['result']
        doc = checked['document']
        rate = doc['source_snapshot']['public_gas_rate']
        assert rate['krw_per_mj'] == price
        assert '해양에너지' in rate['area'] and '온압보정' in rate['basis']
        values = selected(doc)['energy_by_shape']['national_monthly']
        assert values['variable_cost_reduction_range_krw'] == pytest.approx(
            [values['gas_reduction_m3'] * price * h for h in (41.0, 44.4)])
        assert rate['sources'][1]['url'] in exports(checked)['html']
        assert validate_result(checked) == checked


def test_supplier_public_rates_cover_only_their_dated_supply_areas():
    bundle = load_household_gas_tariffs()
    suppliers = {
        '43114':23.2208, '43800':23.2208, '42110':24.3314, '51750':24.3314,
        '47190':23.6062, '47840':23.6062, '47113':23.5198, '47930':23.5198,
        '45140':24.7036, '52180':24.7036, '46150':23.9772, '46780':23.9772,
        '45111':23.1180, '52113':23.1180, '45130':23.1681, '52130':23.1681,
        '47170':24.3795, '27720':24.3795,
    }
    for region, price in suppliers.items():
        record = reference(bundle, region, '2027-01-01', '2026-11-22')
        assert record['effective_date'] == '2026-11-01'
        assert record['krw_per_mj'] == price
        assert '주소별 공급' in record['basis']
        historical = reference(bundle, region, '2026-10-31', '2026-11-22')
        assert historical is None or historical['effective_date'] <= '2026-10-31'
    for region in ('36110', '43130', '45710', '42130', '47130'):
        record = reference(bundle, region, '2027-01-01', '2026-11-22')
        assert record is None or record['effective_date'] != '2026-11-01'


def test_new_supplier_rate_flows_into_analysis_and_worked_equation():
    from clicomap.reporting.calculation_record import build

    data = resources()
    data['household_gas_tariffs'] = load_household_gas_tariffs()
    data['regions'].append(dict(code='42750', name='강원특별자치도 영월군'))
    state = respond(new_state(), '영월군에서 2027-01-01부터 6개월간 LNG 보일러 100대를 교체하면 연료비가 얼마나 줄까요?',
                    data, today='2026-11-22')
    result = respond(state, CONFIRM, data, today='2026-11-22')['result']
    values = selected(result['document'])['energy_by_shape']['national_monthly']
    savings = [values['gas_reduction_m3'] * 24.3314 * heat for heat in (41.0,44.4)]
    assert values['variable_cost_reduction_range_krw'] == pytest.approx(savings)
    inputs, equations, outputs = build(result)
    assert '24.3314원/MJ' in inputs[0].expression and '24.3314원/MJ' in equations[0].expression
    assert outputs[0].expression == '~'.join(f'{round(value):,}' for value in savings)+'원'
    assert '강원도시가스 · 2026년 11월 주택난방 요금표' in exports(result)['html']
    assert validate_result(result) == result


def test_daegu_gyeongsan_yangsan_rates_match_area_dates_and_flow_to_the_result():
    from clicomap.reporting.calculation_record import build

    bundle = load_household_gas_tariffs()
    assert reference(bundle,'47290','2026-10-31','2026-11-22') is None
    assert reference(bundle,'47290','2027-01-01','2026-10-31') is None
    assert reference(bundle,'27720','2026-10-31','2026-11-22') is None
    assert reference(bundle,'27720','2026-11-22','2026-11-22')['krw_per_mj']==24.3795
    assert reference(bundle,'47850','2026-11-22','2026-11-22')['krw_per_mj']==23.6062
    assert reference(bundle,'48330','2026-06-30','2026-11-22')['effective_date']=='2025-12-01'
    assert reference(bundle,'27260','2025-12-01','2026-11-22',end='2025-12-31')['heat_supplier']=='대성에너지(주)'

    data = resources()
    data['household_gas_tariffs'] = bundle
    cases = (('27260','대구광역시 수성구',23.7742,'2026-11-01'),
             ('47290','경상북도 경산시',23.7742,'2026-11-01'),
             ('52111','전북특별자치도 전주시 완산구',23.1180,'2026-11-01'),
             ('52130','전북특별자치도 군산시',23.1681,'2026-11-01'),
             ('48330','경상남도 양산시',23.9659,'2026-07-01'))
    for code,region,price,issued in cases:
        data['regions'].append(dict(code=code,name=region))
        question = f'{region}에서 2027-01-01부터 6개월간 LNG 보일러 100대를 교체하면 연료비가 얼마나 줄까요?'
        state = respond(new_state(),question,data,today='2026-11-22')
        result = respond(state,CONFIRM,data,today='2026-11-22')['result']
        doc = result['document']
        rate = doc['source_snapshot']['public_gas_rate']
        assert rate['krw_per_mj']==price and rate['effective_date']==issued
        energy_cost = selected(doc)['energy_by_shape']['national_monthly']
        expected = [energy_cost['gas_reduction_m3']*price*heat for heat in (41.0,44.4)]
        assert energy_cost['variable_cost_reduction_range_krw']==pytest.approx(expected)
        inputs,equations,outputs = build(result)
        assert f'{price}원/MJ' in inputs[0].expression and f'{price}원/MJ' in equations[0].expression
        assert outputs[0].expression=='~'.join(f'{round(value):,}' for value in expected)+'원'
        assert rate['sources'][1]['url'] in exports(result)['html']
        assert validate_result(result)==result


def test_closed_months_use_published_supplier_heat_in_report_and_replay():
    from clicomap.reporting.calculation_record import build

    data = resources()
    data['household_gas_tariffs'] = load_household_gas_tariffs()
    question = '울산 남구에서 2026-07-01부터 3개월간 LNG 보일러 100대를 교체하면 연료비가 얼마나 줄까요?'
    state = respond(new_state(),question,data,today='2026-11-22')
    result = respond(state,CONFIRM,data,today='2026-11-22')['result']
    doc = result['document']
    rate = doc['source_snapshot']['public_gas_rate']
    assert rate['heat_supplier']=='(주)경동도시가스'
    assert rate['monthly_heat']=={'2026-07':42.343,'2026-08':42.527,'2026-09':42.513}
    plan = selected(doc)
    for shape,column in (('national_monthly','seasonal_reference_gas_m3'),
                         ('uniform_daily','uniform_reference_gas_m3')):
        series = plan['energy_by_shape'][shape]
        computed = sum(100*row[column]*(1-0.8/0.923)*heat*22.877 for row,heat in zip(
            doc['unit_response']['monthly_unit_activity'],(42.343,42.527,42.513)))
        assert series['variable_cost_reduction_krw']==pytest.approx(computed)
        assert 'variable_cost_reduction_range_krw' not in series
    inputs,equations,outputs = build(result)
    assert '42.343' in inputs[0].expression and '42.343' in equations[0].expression
    assert '22.877' in equations[0].expression
    saved = round(plan['energy_by_shape']['national_monthly']['variable_cost_reduction_krw'])
    assert outputs[0].expression==f'{saved:,}원'
    rendered = exports(result)
    assert '월별 공급열량과 연료비' in rendered['html']
    assert '월별 공급열량 적용 절감액' in rendered['csv'].decode('utf-8-sig')
    assert validate_result(json.loads(rendered['json']))==result


def test_heat_fallback_for_future_partial_and_non_unique_suppliers():
    data = load_household_gas_tariffs()
    with_partial = reference(data,'31140','2026-10-01','2026-11-22',end='2026-11-29')
    outside_archive = reference(data,'31140','2023-12-01','2026-11-22',end='2024-02-01')
    not_yet_known = reference(data,'31140','2026-07-01','2026-07-14',end='2026-07-31')
    before_record_date = reference(data,'31140','2026-10-01','2026-11-02',end='2026-10-31')
    unspecified_seoul_supplier = reference(data,'11500','2025-11-01','2026-11-22',end='2025-12-31')
    for record in (with_partial,outside_archive,not_yet_known,before_record_date,unspecified_seoul_supplier):
        assert 'monthly_heat' not in record and record['heat_mj_per_nm3']==[41.0,44.4]
