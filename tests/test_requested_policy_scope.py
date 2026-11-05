"""Regressions from semantic review of round7, beyond a numeric-count metric."""
import pytest
from clicomap.assistant.conversation import new_state,respond
from clicomap.assistant.portfolio_parse import CONFIRM
from clicomap.assistant.policy_focus import extract,outside_menu
from fiscal_support import resources


@pytest.mark.parametrize('text',[
    '보일러 교체와 주택 단열 보강을 같이 하면 효과를 두 번 계산하게 되나요?',
    '수원시 버스정류장에 공기정화 시설을 설치하는 게 시 전체 미세먼지를 줄이는 것보다 경제적일까요?',
    '서울 강남구에서3년간 예산5천만원으로 보일러 교체와 주택 단열 보강을 같이 해줘. NOx 우선.',
    '서울 강남구에서3년간 예산5천만원으로 버스정류소 공기정화와 버스 장치를 비교해줘.',
    '서울 강남구에서3년간 산업용 LNG 보일러100대의 효과를 계산해줘.',
    '서울 강남구에서3년간 경유버스50대를 전동화하면 NOx가 얼마나 줄어?',
])
def test_other_technology_or_combined_policy_is_not_replaced_by_the_two_supported_actions(text):
    assert extract(text) is None and outside_menu(text)
    r=resources();s=new_state()
    for turn in (text,CONFIRM,'서울 강남구','3년 동안','NOx 우선','예산5천만원',CONFIRM):
        s=respond(s,turn,r,today='2026-10-29')
        assert not s['result']
    assert s['fields']['execution_scope']=='outside_supported_menu'


def test_bus_stop_is_not_a_vehicle_technology_even_without_the_air_cleaning_word():
    assert extract('버스정류장 시설을 지원해줘') is None
    assert extract('버스 승강장을 지원해줘') is None
    assert extract('경유버스 PMNOx 장치를 지원해줘')=='vehicle'


def test_explicitly_excluding_another_technology_can_keep_the_requested_boiler_scope():
    assert not outside_menu('단열은 제외하고 보일러만 검토해줘')
    assert extract('단열은 제외하고 보일러만 검토해줘')=='boiler'
    assert outside_menu('단열을 제외할까요? 보일러와 같이 비교해줘')


def test_a_past_policy_causality_question_remains_observational_across_generic_scope_changes():
    r=resources();s=new_state()
    q='작년에 미세먼지가 줄었는데 우리 구의 보일러 교체 사업 효과라고 말할 수 있나요?'
    for turn in (q,CONFIRM,'서울 강남구','3년 동안','NOx 우선','예산5천만원',CONFIRM):
        s=respond(s,turn,r,today='2026-10-29')
        assert not s['result'] and s['fields']['decision_context']=='observations'
    assert '인과효과' in s['clarification']['prompt']
