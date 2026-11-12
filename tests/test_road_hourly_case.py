from copy import deepcopy

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.reporting.road_hourly_case import CONTRAST, HOURLY, PRIOR, PRIOR_DAILY, SENSITIVITY, TRAFFIC
from portfolio_support import resources


QUESTION = '2018년 9월 8일 관악구 남부순환로 도로청소 전후 PM10과 PM2.5 관측을 비교해줘.'


def ask(text=QUESTION, state=None):
    catalogue = dict(resources(), regions=[
        dict(code='11620',name='서울특별시 관악구'), dict(code='11590',name='서울특별시 동작구'),
        dict(code='11680',name='서울특별시 강남구'), dict(code='26350',name='부산광역시 해운대구'),
    ])
    return respond(state,text,catalogue,today='2026-11-12')


def test_matches_public_rows_and_checks_concurrent_changes():
    result = ask()['result']
    validate_result(result)
    assert result['kind'] == 'road_hourly_case'
    tables = result['tables']
    field = tables[HOURLY]
    assert [row['도로변 PM10'] for row in field] == [28,33,30,29,20,24,None,21]
    assert [row['도로변 PM2.5'] for row in field] == [13,18,11,10,None,22,26,14]
    assert [row['전후 집계'] for row in field[:4]] == ['원표 추가 시각','전','전','경계 제외']
    traffic = tables[TRAFFIC][1]
    assert (traffic['교통량 합계(대/시간)'], traffic['사당 방향(대/시간)'], traffic['서울대입구 방향(km/h)']) == (3753,2143,32.38)
    assert [row['value'] for row in result['metrics']] == [-9.83,6.17,930]
    pm10, pm25 = tables[CONTRAST]
    assert (pm10['유효한 후 시각'],pm10['측정소 변화(µg/m³)'],pm10['변화 차이(µg/m³)']) == ('10시 · 11시 · 13시',7.5,-17.33)
    assert (pm25['유효한 후 시각'],pm25['측정소 변화(µg/m³)'],pm25['변화 차이(µg/m³)']) == ('11시 · 12시 · 13시',-4.83,11.0)
    assert len(tables[SENSITIVITY]) == 36
    assert [row['완전한 비교일'] for row in tables[PRIOR]] == [7,7]
    assert len(tables[PRIOR_DAILY]) == 14
    assert '청소 효과를 따로 확인할 대조 구간은 확보되지 않았습니다' in result['summary']


def test_followups_change_only_the_requested_comparison_and_preserve_history():
    first = ask()
    station = ask('동작대로 중앙차로와 비교해줘',first)
    assert station['result']['document']['station'] == '동작대로 중앙차로 · 도로변대기'
    shift = ask('측정소 원문 시각을 +1시간으로 바꿔줘',station)
    assert shift['result']['tables'][HOURLY][1]['측정소 원문 시각'] == '08:00'
    assert shift['result']['tables'][CONTRAST][0]['측정소 시각 이동(시간)'] == 1
    early = ask('06시 관측도 포함하고 PM2.5만 봐줘',shift)
    assert early['result']['tables'][HOURLY][0]['전후 집계'] == '전'
    assert early['result']['document']['focus'] == ['PM2.5']
    assert early['result']['document']['offset'] == 1
    assert len(early['history']) == 3
    reset = ask('06시 제외하고 같은 시각으로 비교해줘',early)
    assert reset['result']['tables'][HOURLY][0]['전후 집계'] == '원표 추가 시각'
    assert reset['result']['document']['offset'] == 0


def test_clarifies_unsupported_inputs_without_returning_stale_numbers():
    first = ask()
    for text in ('부산 해운대구 도로 청소 관측으로 바꿔줘','서울 강남구 남부순환로 청소 전후 관측을 보여줘',
                 '영동대로 관측도 비교해줘','NO2도 알려줘'):
        assert ask(text,first)['result'] is None
    invalid = ask('2025년 남부순환로 도로 청소 전후 관측을 보여줘',first)
    assert invalid['result'] is None
    assert ask('PM10만 보여주세요',invalid)['result'] is None
    assert ask('2018년 9월 8일로 볼게요',invalid)['result']['kind'] == 'road_hourly_case'
    invalid_shift = ask('측정소를 +2시간으로 맞춰줘',first)
    assert invalid_shift['result'] is None
    assert ask('같은 시각으로 비교',invalid_shift)['result']['document']['offset'] == 0
    two_stations = ask('서초구 측정소와 동작구 측정소를 비교해줘',first)
    assert two_stations['result'] is None


def test_report_repeats_observed_data_and_method_and_checks_integrity():
    result = ask()['result']
    report = exports(result)
    for expected in ('09시','-17.33','codil.or.kr','airkorea.or.kr',PRIOR_DAILY):
        assert expected in report['html']
    assert SENSITIVITY in report['csv'].decode('utf-8-sig')
    altered = deepcopy(result)
    altered['tables'][CONTRAST][0]['변화 차이(µg/m³)'] = 0
    with pytest.raises(ValueError,match='일치하지 않습니다'):
        validate_result(altered)


def test_separate_road_cleaning_study_is_still_available():
    result = ask('제3차 계절관리제 집중관리도로 35개 구간 도로청소 전후를 보여줘',ask())['result']
    assert result['kind'] == 'road_cleaning_study'
