from copy import deepcopy

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.reporting.road_cleaning_study import GROUPS, PAIRS
from portfolio_support import resources


QUESTION = '제3차 계절관리제 집중관리도로 35개 구간 도로 청소 전후 관측을 보여주세요.'


def ask(text, state=None):
    catalogue = dict(resources(), regions=[
        dict(code='11680', name='서울특별시 강남구'), dict(code='11620', name='서울특별시 관악구'),
        dict(code='30200', name='대전광역시 유성구'), dict(code='28140', name='인천광역시 동구'),
        dict(code='30110', name='대전광역시 동구'), dict(code='41610', name='경기도 광주시'),
        dict(code='29170', name='광주광역시 북구'), dict(code='26440', name='부산광역시 강서구'),
    ])
    return respond(state, text, catalogue, today='2026-11-12')


def test_full_study_reproduces_the_two_published_aggregations():
    result = ask(QUESTION)['result']
    validate_result(result)
    assert len(result['tables'][PAIRS]) == 35
    total, spray, suction, vacuum = result['tables'][GROUPS]
    assert (total['전 평균 (µg/m³)'], total['후 평균 (µg/m³)']) == (161.71, 109.14)
    assert total['구간별 감소율 평균 (%)'] == 37.05
    assert total['평균 농도 변화율 (%)'] == 32.51
    assert [row['구간 수'] for row in (spray, suction, vacuum)] == [4, 11, 20]
    assert '대조 구간' in result['summary']
    bundle = exports(result)
    assert '37.05' in bundle['html'] and 'num=225490' in bundle['html']
    altered = deepcopy(result)
    altered['tables'][PAIRS][0]['청소 후 (µg/m³)'] = 0
    with pytest.raises(ValueError, match='일치하지 않습니다'):
        validate_result(altered)


def test_user_can_change_the_region_road_date_and_vehicle():
    initial = ask('대전 유성구에서 2022년 도로청소 전후에 미세먼지가 실제로 얼마나 줄었어요?')
    assert len(initial['result']['tables'][PAIRS]) == 4
    one = ask('도안대로만 보여주세요.', initial)
    row, = one['result']['tables'][PAIRS]
    assert (row['청소 전 (µg/m³)'], row['청소 후 (µg/m³)'], row['붙임 2 행']) == (84, 30, 16)
    different = ask('인천 동구로 바꾸고 고압살수차만 봐주세요.', one)
    assert len(different['result']['tables'][PAIRS]) == 4
    assert all(row['시도'] == '인천' and row['청소차'] == '고압살수' for row in different['result']['tables'][PAIRS])
    february = ask('2월만 볼게요.', different)
    assert february['result'] is None
    assert '해당하는 측정 행이 없습니다' in february['messages'][-1]['content']


def test_unsupported_region_date_pollutant_and_new_road_query_do_not_reuse_old_data():
    first = ask(QUESTION)
    for question in ('부산 강서구를 보여주세요.', '대전 동구로 바꿔줘', '2025년만 보여줘'):
        assert ask(question, first)['result'] is None
    wrong_pm = ask('PM2.5 전후도 계산해 주세요.', first)
    assert wrong_pm['result'] is None
    assert wrong_pm['clarification']['choices'] == ['PM10으로 보여주세요']
    assert ask('PM10으로 보여주세요', wrong_pm)['result']['kind'] == 'road_cleaning_study'
    assert ask('서울 강남구 밤고개로21길 2025년 재비산 PM10 관측과 청소 완료 등록을 보여줘')['result']['kind'] == 'road_observation'


@pytest.mark.parametrize('question', [
    '경남 창원시입니다. 도로 청소 사업이 세 구역에 서로 다른 달에 시작됩니다. 정책 시작점과 관측 시계열을 같은 그림에서 보고 싶어요.',
    '부산 사상구입니다. 정책 보고서 숫자를 공개 설명회 전에 재검산합니다. 도로 청소 효과의 기준량과 입력값을 문서에 함께 내려받을 수 있나요?',
])
def test_new_program_schedule_and_unrelated_report_requests_keep_their_route(question):
    assert ask(question)['route'] != 'road_cleaning_study'
