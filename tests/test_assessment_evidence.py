import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.regional_iam_conversation import validate_result
from clicomap.reporting.calculation_record import build as build_record


@pytest.fixture
def resources():
    return {'regions': [
        {'code': '44210', 'name': '충청남도 서산시'},
        {'code': '48240', 'name': '경상남도 진주시'},
        {'code': '11320', 'name': '서울특별시 도봉구'},
        {'code': '46130', 'name': '전라남도 여수시'},
        {'code': '41281', 'name': '경기도 고양시 덕양구'},
        {'code': '41285', 'name': '경기도 고양시 일산동구'},
        {'code': '29200', 'name': '광주광역시 광산구'},
        {'code': '27170', 'name': '대구광역시 서구'},
        {'code': '43770', 'name': '충청북도 음성군'},
        {'code': '46230', 'name': '전라남도 광양시'},
        {'code': '30230', 'name': '대전광역시 대덕구'},
        {'code': '44270', 'name': '충청남도 당진시'},
        {'code': '45800', 'name': '전북특별자치도 부안군'},
        {'code': '28260', 'name': '인천광역시 서구'},
    ]}


def test_observations_and_health_claims_are_distinct(resources):
    result = respond(None, '여수시에서 농도 개선은 관측됐지만 병원 방문 감소는 검증되지 않았어요. 어디까지 성과인가요?',
                     resources)['result']
    validate_result(result)
    assert '관측 성과로 보고' in result['summary']
    assert '방문 건수' in result['summary']
    _, equations, _ = build_record(result)
    assert equations[0].label == '관측 농도 변화'
    assert result['document']['scope_pending'] and not result['metrics']


def test_activity_log_distinguishes_missing_days_from_verified_zero_work(resources):
    opening = respond(None, '인천 서구입니다. 청소차 운행표에서 날짜는 있지만 작업 여부가 비어 있습니다. '
                     '이 날을 운행 0일로 계산할 수 있는지 확인해주세요.', resources)
    assert opening['explanation']['card'] == 'activity_log_gaps'
    assert '빈 칸은 결측' in opening['messages'][-1]['content'] and opening['result'] is None
    missing = respond(opening, '출장 기록이 없는 날만 결측입니다.', resources)
    assert missing['fields']['region'] == '28260' and not missing['result']
    assert '말씀하신 기준대로' in missing['messages'][-1]['content']

    evidence = respond(missing, '계약서, GPS, 기사 근무일지의 증거 역할이 각각 뭐예요?', resources)
    assert evidence['explanation']['card'] == 'activity_log_sources'
    assert all(term in evidence['messages'][-1]['content'] for term in ('예정 회차', '도로 경로', '실제 청소 작업'))
    costs = respond(None, '인천 서구입니다. 청소차 운행표에서 날짜는 있지만 작업 여부가 비어 있습니다. '
                    '장비 정비일을 확인해서 공란 일부를 제외하면 연간 비용이 달라지나요?', resources)
    assert all(term in costs['messages'][-1]['content'] for term in ('운행 변동비', '계약 고정비'))
    assert costs['explanation']['card'] == 'activity_log_gaps' and not costs['result']


@pytest.mark.parametrize('coverage', ['농도는 한 측정소 값만 있습니다.', '측정소 한 곳 자료밖에 없어요.'])
def test_opposing_air_trends_keep_the_users_measurement_coverage(resources, coverage):
    state = respond(None, '대전 대덕구입니다. 산단 공장의 굴뚝 배출은 줄었지만 주변 측정소 농도는 올랐습니다. '
                    '두 결과가 동시에 나올 수 있는 이유를 자료로 확인하고 싶어요.', resources)
    review = state['fields']['iam_request']['evidence_review']
    assert review['trend_directions'] == '배출 감소 · 주변 농도 상승'
    revised = respond(state, coverage, resources)
    result = validate_result(revised['result'])
    assert result['document']['scope_pending'] and not result['metrics']
    assert any(row['value'] == '측정소 1곳' and row['source'] in coverage for row in result['inputs'])
    assert '혼합층' in result['summary'] and '대조 관측' in result['summary']
    aligned = respond(revised, '풍향, 외부 유입과 공장 처리량을 어떤 시점으로 맞추나요?', resources)
    assert '같은 시간대와 평균 구간' in aligned['result']['summary']
    assert aligned['fields']['iam_request']['evidence_review']['monitor_coverage'] == '측정소 1곳'


@pytest.mark.parametrize('opening', [
    '인천 서구입니다. 산업 VOC와 차량 NOx가 같이 감소하는 계획을 검토합니다. 두 조치가 오존과 초미세먼지에 서로 다른 영향을 줄 수 있나요?',
    '인천 서구에서 질소산화물과 휘발성 유기화합물을 함께 줄이면 PM2.5와 O3의 반응이 달라질까요?',
])
def test_joint_chemistry_retains_both_outcomes_while_changing_the_ozone_window(resources, opening):
    state = respond(None, opening, resources)
    review = state['fields']['iam_request']['evidence_review']
    assert review['pollutants'] == ['오존','PM2.5'] and review['region'].endswith('서구')
    updated = respond(state, '오존은 한여름 오후를 우선 확인해주세요.', resources)
    result = validate_result(updated['result'])
    changed = updated['fields']['iam_request']['evidence_review']
    assert changed['pollutants'] == review['pollutants'] and changed['ozone_window'] == '한여름 오후'
    assert result['document']['scope_pending'] and not result['metrics']
    assert '한여름 오후' in result['summary'] and '같은 시간대의 관측' in result['summary']


@pytest.mark.parametrize(('question','wind_group'), [
    ('전북 부안군입니다. 해안의 강풍과 장거리 이동 때문에 특정 날 농도가 높습니다. 풍속이 낮은 날끼리 비교하면 지역 배출 영향을 더 잘 볼 수 있나요?',
     '풍속이 낮은 날'),
    ('부안군에서는 해풍이 부는 날에 지역 내 배출과 외부 유입을 어떻게 구분할까요?', '해풍이 부는 날'),
])
def test_wind_attribution_keeps_comparison_and_observation_roles(question,wind_group,resources,monkeypatch):
    def select_all(_instructions, payload, _schema, **_options):
        return {'input_ids': [row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider, 'request_json', select_all)
    options = dict(use_llm=True, config=object())
    first = respond(None, question, resources, **options)
    assert first['extraction']['applied_fields']['review_wind_group'] == wind_group
    assert first['result']['document']['scope_pending'] and not first['result']['metrics']
    assert '혼합층 높이' in first['messages'][-1]['content']

    second = respond(first, '관측을 보간하지 말아주세요.', resources, **options)
    review = second['fields']['iam_request']['evidence_review']
    assert review['purpose'] == 'wind_attribution' and review['wind_group'] == wind_group
    assert review['region'].endswith('부안군') and review['observation_basis'] == '실제 유효 관측만 사용'
    assert second['extraction']['applied_fields'] == {'review_observation_basis': '실제 유효 관측만 사용'}
    result = validate_result(second['result'])
    assert '실제 동시 관측' in result['summary']
    assert '하풍 PM2.5 관측 − 상풍 PM2.5 관측' in build_record(result)[1][0].expression
    assert '산정' in exports(result)['html']


def test_a_site_and_calendar_range_are_confirmed_once_by_the_model(monkeypatch, resources):
    checked = []

    def select_all(_instructions, payload, _schema, **_options):
        rows = payload['source_inputs']
        checked.extend(row['key'] for row in rows)
        return {'input_ids': [row['id'] for row in rows]}

    monkeypatch.setattr(provider, 'request_json', select_all)
    options = dict(use_llm=True, config=object())
    initial = respond(None, '서산시에서 굴뚝 배출이 줄어든 날과 측정소 농도가 낮은 날이 같은지 확인해줘.',
                      resources, **options)
    assert '어느 사업장' in initial['clarification']['prompt']
    second = respond(initial, '사업장 이름은 대산공장입니다.', resources, **options)
    assert second['fields']['iam_request']['evidence_review']['facility'] == '대산공장'
    assert '비교할 연도' in second['clarification']['prompt']
    ready = respond(second, '2025년 1월 7일부터 1월 17일까지요.', resources, **options)
    review = ready['fields']['iam_request']['evidence_review']
    assert review['period'] == ['2025년 1월 7일부터 1월 17일까지']
    assert review['facility'] == '대산공장' and review['region'].endswith('서산시')
    assert ready['clarification'] is None
    assert {'review_purpose', 'review_region', 'review_facility', 'review_period'} <= set(checked)
    assert ready['extraction']['ai_updates']['review_period'] == review['period']
    validate_result(ready['result'])

    moved = respond(ready, '지역은 전라남도 여수시로 바꿔줘요.',resources, **options)
    revised = moved['fields']['iam_request']['evidence_review']
    assert revised['region']=='전라남도 여수시' and revised['period']==review['period']
    assert 'facility' not in revised and '어느 사업장' in moved['clarification']['prompt']


def test_groups_are_preserved_when_refining_exposure_activity(resources):
    state = respond(None, '서울 도봉구에서 학교와 노인시설 두 집단의 건강 영향을 비교하려면 무엇이 필요할까요?',resources)
    first = state['result']
    refined = respond(state, '학생은 통학 이동 중 노출도 따로 보고 싶어요.',resources)
    review = refined['fields']['iam_request']['evidence_review']
    assert review['population'] == ['학생','노인시설 이용자']
    assert review['activity'] == '통학 이동'
    assert first['seal'] != refined['result']['seal']
    assert first['seal'] in {row['result']['seal'] for row in refined['history']}
    given, equations, _ = build_record(refined['result'])
    assert '체류 시간' in equations[0].expression
    assert any(item.label=='시간대별 노출 범위' and '통학 이동' in item.expression for item in given)
    report=exports(refined['result'])
    assert 'EPA 건강영향 평가 입력' in report['html']
    assert '통학 이동' in report['html']
    assert '같은 기간의 개인 활동' in report['csv'].decode('utf-8-sig')


def test_funding_denominator_changes_formula_without_discarding_counts(resources):
    state = respond(None, '경남 진주시의 농촌 최소 보조율을 지키면서 도시 고농도 노출도 줄일 수 있나요?',resources)
    counts = respond(state, '지역별 세대 수는 실제 집계치를 쓰고 싶어요.',resources)
    assert state['clarification']['prompt'].endswith(counts['clarification']['prompt'])
    selected = respond(counts, '전체 지원금 중 농촌 배정 비중이에요.',resources)
    assert selected['clarification'] is None
    review = selected['fields']['iam_request']['evidence_review']
    assert review['funding_basis'] == 'total_allocation' and '실제' in review['counts']
    _, equations, _ = build_record(selected['result'])
    assert '전체 지원금' in equations[0].expression
    assert not selected['result']['metrics']


def test_health_input_list_preserves_exposure_assumption_when_endpoint_changes(resources):
    state = respond(None,'경기 고양시입니다. 대기질 사업의 장기 건강편익을 의회에 설명하려 합니다. '
                    '지역 PM2.5가 연평균 1µg/m³ 감소할 때 필요한 인구·질병 자료는 무엇인가요?',resources)
    request = state['fields']['iam_request']['evidence_review']
    assert request['purpose']=='health_inputs'
    assert request['region']=='경기도 고양시'
    assert '1µg/m³ 감소' in request['exposure_change']
    refined = respond(state,'심혈관 결과만 별도 표로 보고 싶어요.',resources)
    review = refined['fields']['iam_request']['evidence_review']
    assert review['endpoint']==['심혈관'] and review['exposure_change']==request['exposure_change']
    result = refined['result']
    assert any(row['단계']=='심혈관' for row in result['tables']['이번 질문에 필요한 연결'])
    assert not result['metrics']
    assert '심혈관' in exports(result)['html']


def test_external_background_question_uses_four_matched_scenarios(resources):
    state = respond(None,'광주 광산구입니다. 지역 배출을 줄여도 바깥에서 유입되는 먼지가 남는다고 가정합니다. '
                    '지역 외 배경농도가 높은 경우에 같은 정책의 농도 효과가 달라져요?',resources)
    result = state['result']
    assert result['document']['context']['evidence_review']['purpose']=='background_sensitivity'
    assert '2차 생성' in result['summary'] and '절대 감소량과 개선율' in result['summary']
    assert result['document']['scope_pending']
    _, equations, _ = build_record(result)
    assert '높은 배경' in equations[0].expression and '낮은 배경' in equations[0].expression


@pytest.mark.parametrize(('question','purpose','terms','equation'),[
    ('대구 서구에서 초등학교 주변과 공업지역에 같은 돈을 쓰면 누가 더 큰 건강 편익을 얻나요?',
     'population_comparison',('초등학교 주변','공업지역','같은 예산'),'시간가중 노출'),
    ('충북 음성군입니다. 양돈 농가에서 저단백 사료와 저장조 덮개 지원을 함께 검토합니다. 저장조에서 잰 농도만으로 사료 효과까지 판별할 수 있나요?',
     'manure_attribution',('환기량','배출 질량','사료와 덮개'),'배기조의 질량 배출량'),
    ('전남 광양시입니다. 배출원 부근 PM2.5와 주변 읍·면의 측정값이 서로 다릅니다. 농도 예측이 정책 효과로 인정될 조건을 설명해주세요.',
     'concentration_attribution',('보정에 쓰지 않은','대조 지역','시행 시점'),'지역별 정책 농도 차이'),
])
def test_attribution_keeps_the_comparison_endpoint(question,purpose,terms,equation,resources):
    state=respond(None,question,resources)
    result=state['result']
    review=result['document']['context']['evidence_review']
    assert review['purpose']==purpose and review.get('region')
    assert result['document']['scope_pending'] and not result['metrics']
    assert all(term in result['summary'] for term in terms)
    assert build_record(result)[1][0].label==equation
    validate_result(result)
    report=exports(result)
    assert result['title'] in report['html'] and terms[0] in report['html']
    assert '필요자료' in report['csv'].decode('utf-8-sig')


def test_payment_date_stays_a_payment_filter_when_contract_scope_is_active(resources):
    start = respond(None,'대전 대덕구입니다. 산단 대기 개선 사업의 초기 계약과 변경 계약이 있습니다. '
                    '총계약금과 이번 해 집행액을 구분한 표를 만들고 싶어요.',resources)
    assert start['result']['document']['scope_pending']
    second = respond(start,'확정 집행일은 2025년 9월 이후입니다.',resources)
    review = second['fields']['iam_request']['evidence_review']
    assert review['purpose']=='contract_expenditure' and review['region']=='대전광역시 대덕구'
    assert '2025년 9월 이후' in review['payment_boundary']
    assert 'start' not in second['fields'] and not second['clarification']
    assert not second['result']['metrics'] and len(second['result']['tables']['이번 질문에 필요한 연결'])==3
    given,equations,_ = build_record(second['result'])
    assert any(row.label=='실제 지급일·집행 범위' for row in given)
    assert 'Σ(요청 기간에 실제 지급한 금액)' in equations[0].expression


@pytest.mark.parametrize(('text','expected'),[
    ('지급 완료일은 2025년 10월 21일부터 2025년 12월 31일까지입니다.','2025년 10월 21일부터 2025년 12월 31일까지'),
    ('2025-12-31이 실제 지급일이에요.','2025-12-31이 실제 지급일'),
])
def test_contract_terms_keep_completed_payment_dates_separate(text,expected,resources):
    first = respond(None,'서울 도봉구 공공건물 단열사업에서 변경 후 계약금액과 실제 지출 내역을 따로 보고 싶어요.',resources)
    second = respond(first,text,resources)
    review=second['fields']['iam_request']['evidence_review']
    assert review['purpose']=='contract_expenditure' and review['region']=='서울특별시 도봉구'
    assert expected in review['payment_boundary']
    assert 'period' not in review and 'start' not in second['fields']


def test_multiple_source_pollutants_open_spatial_review_without_an_optimization_goal(resources):
    question=('충남 당진시입니다. 석탄 발전에서 SOx를 줄이고 제철소에서 NOx를 줄이려 합니다. '
              '배출 지역과 농도 영향이 나타나는 지역을 따로 보여주세요.')
    state=respond(None,question,resources)
    selected=state['fields']['iam_request']['evidence_review']
    assert selected['purpose']=='spatial_attribution' and selected['region']=='충청남도 당진시'
    assert 'portfolio_goal' not in state['fields'] and state['result'] is None
    assert '배출구별 가동·배출량' in state['messages'][-1]['content'] and '어느 사업장' in state['clarification']['prompt']


def test_joint_air_review_keeps_two_pollutants_when_prioritizing_seasonal_ozone(resources):
    first=respond(None,'인천 서구입니다. 산업 VOC와 차량 NOx가 같이 감소하는 계획을 검토합니다. '
                       '두 조치가 오존과 초미세먼지에 서로 다른 영향을 줄 수 있나요?',resources)
    revised=respond(first,'오존은 한여름 오후를 우선 확인해주세요.',resources)
    result=revised['result']
    review=result['document']['context']['evidence_review']
    assert review['pollutants']==['오존','PM2.5'] and review['ozone_window']=='한여름 오후'
    assert '조치별 단독' in str(result['tables'])
    assert not revised['clarification'] and not result['metrics']
    validate_result(result)


def test_industrial_voc_reactivity_routes_to_chemical_evidence(resources):
    state=respond(None,'인천 서구입니다. 산업 VOC와 차량 NOx가 같이 감소하는 계획을 검토합니다. '
                       'VOCs 총량과 화학 성분별 반응성을 구분할 자료가 뭐예요?',resources)
    result=state['result']
    review=state['fields']['iam_request']['evidence_review']
    assert review['region']=='인천광역시 서구' and review['chemistry_view']=='VOC 총량·성분별 반응성'
    assert '성분별 질량분율' in result['summary']
    assert '대체 근거 후보' in result['summary']
    assert not result['metrics'] and state['clarification'] is None
    validate_result(result)


def test_policy_chemistry_breakdown_takes_precedence_over_baseline_forecast(resources):
    forecast=respond(None,'인천 서구 내일 PM2.5 농도를 예보해줘.',resources)
    assert forecast['route']=='forecast'
    result=respond(forecast,'인천 서구입니다. 산업 VOC와 차량 NOx가 같이 감소하는 계획을 검토합니다. '
                            '각 대안의 전구물질, 기상, 예상 농도 변화를 따로 표시해주세요.',resources)['result']
    table=result['tables']['정책 대안별 비교 항목']
    assert [row['대안'] for row in table]==['미시행','정책별 단독 시행','정책 동시 시행']
    assert set(table[0])=={'대안','전구물질','기상','농도변화'}
    assert not result['metrics'] and result['document']['scope_pending']
    validate_result(result)
