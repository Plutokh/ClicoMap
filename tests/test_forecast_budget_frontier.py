from copy import deepcopy
import csv
import io

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_policy_budget_question import BACK, CONFIRM_LAST, looks_like_budget_target, requested_budget
from clicomap.planning.forecast_budget_frontier import Day, Outcome, plateaus
from clicomap.planning.forecast_budget_review import review
from portfolio_support import resources


QUESTION = ('울산 남구 2026년 1월부터 4월까지 보관 예측으로 공통 평가 기준 PM2.5 35µg/m³ 초과일 때 대응 일정을 비교해줘. '
            '차량 운행제한과 도로 살수. 차량 운행제한은 일당 2천만원, 도로 살수는 일당 800만원. '
            '도로 살수 발동 기준 55µg/m³ 이상. 하루 지연, 예측 상한 기준, 예산 5억원, Timestral만. '
            '같은 날 여러 조치 시행. 차량 운행제한 우선. 차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. '
            '분할 지급: 2026-01-01 2억원, 2026-03-01 3억원')
TARGET = '현재 예산 안에서 고농도일 2일 이상 대응하고 평상시 대응 12일 이하라면 최소 예산이 얼마야?'


def ask(state, text, **options):
    return respond(state, text, resources(), today='2026-11-09', **options)


def test_finding_every_affordability_plateau_does_not_assume_response_rises_with_budget():
    days = [Day('1', False, (6,)), Day('2', True, (4,)), Day('3', True, (4,))]
    assert plateaus(days, 0, 15, [('1', 15)]) == [
        (0, 3, Outcome(0, 0, 0)), (4, 5, Outcome(1, 0, 4)), (6, 9, Outcome(0, 1, 6)),
        (10, 13, Outcome(1, 1, 10)), (14, 15, Outcome(2, 1, 14)),
    ]
    assert plateaus(days, 2, 15, [('1', 2), ('2', 13)]) == [
        (2, 3, Outcome(0, 0, 0)), (4, 7, Outcome(1, 0, 4)), (8, 15, Outcome(2, 0, 8)),
    ]
    overlapping = [Day('1', False, (6, 0)), Day('2', True, (4,))]
    assert plateaus(overlapping, 4, 6, [('1', 6)], exclusive=True) == [
        (4, 5, Outcome(1, 1, 4)), (6, 6, Outcome(0, 1, 6)),
    ]
    with pytest.raises(ValueError, match='고정된'):
        plateaus(days, 1, 15, [('1', 2), ('2', 13)])


def test_budget_question_preserves_existing_conditions_and_requires_explicit_targets():
    match = requested_budget(TARGET, {'models': ['timestral_pm'], 'rule': 'upper'})
    assert (match['target'], match['max_ordinary'], match['rule'], match['models']) == (2, 12, 'upper', ['timestral_pm'])
    all_methods = requested_budget('모든 예보에서 고농도일에 최소 5일 대응하려면 최소 총예산 알려줘', match)
    assert all_methods['all_methods'] and all_methods['models']==[] and all_methods['target']==5
    assert requested_budget(TARGET + ' 서울로도 바꿔줘', match) is None
    assert looks_like_budget_target(TARGET + ' 서울로도 바꿔줘')
    assert requested_budget('고농도일 5일 대응하면 최소 예산이 얼마야?', None) is None
    assert requested_budget(CONFIRM_LAST, None) is None
    confirmed = requested_budget(CONFIRM_LAST, match)
    assert requested_budget('그럼 평상시 대응 8일 이하로 바꿔줘', confirmed)=={**confirmed, 'max_ordinary': 8}
    assert requested_budget('고농도일 대응 최소 3일로 바꿔줘', confirmed)=={**confirmed, 'target': 3}
    assert requested_budget('기준 밖 대응 제한은 빼줘', confirmed)=={**confirmed, 'max_ordinary': None}


def test_real_staged_budget_requires_confirmation_and_uses_signed_scenario(monkeypatch):
    first = ask(None, QUESTION)
    assert first['result'], first['clarification']
    replay = first['result']['document']['policy_replay']

    def forbidden(*args, **kwargs):
        raise AssertionError('The budget search must use only the signed replay')

    monkeypatch.setattr('clicomap.reporting.regional_forecast.build', forbidden)
    monkeypatch.setattr('clicomap.assistant.provider.request_json', forbidden)
    pending = ask(first, TARGET, use_llm=True, config=object())
    assert '마지막 지급액만' in pending['messages'][-1]['content']
    result = ask(pending, CONFIRM_LAST, use_llm=True, config=object())
    assert result['result']==first['result'] and result['revision']==first['revision']
    data = review(replay, 'upper', 2, 12)
    assert data['lower']==200_000_000 and data['upper']==500_000_000 and data['observed']==13
    assert data['final_payment']=='2026-03-01' and len(data['rows'])==3
    winner = data['rows'][0]
    assert winner['first_budget'] is not None and winner['first_range_end'] >= winner['first_budget']
    assert all(cell.events >= 2 and cell.ordinary <= 12 and cell.spent <= winner['first_budget']
               for cell in winner['by_method'].values())
    assert f'{winner["first_budget"]:,}원' in result['messages'][-1]['content']
    from clicomap.dashboard.forecast_policy_budget_view import csv_report
    exported = list(csv.DictReader(io.StringIO(csv_report(data, '울산 남구').decode('utf-8-sig'))))
    assert any(row['예산 시작(원)']==str(winner['first_budget']) and row['비교 조건']=='울산 남구' for row in exported)
    assert all(row['금액을 바꾼 지급일']=='2026-03-01' for row in exported)
    refined = ask(result, '그럼 평상시 대응 8일 이하로 바꿔줘')
    assert refined['result']==first['result'] and refined['forecast_context']['replay_choice']['max_ordinary']==8
    assert refined['forecast_context']['replay_choice']['confirm_last']
    assert ask(result, BACK)['result']==first['result']

    malformed = deepcopy(replay)
    malformed['daily'][0]['observed'] += 1
    with pytest.raises(ValueError, match='관측 기록'):
        review(malformed, 'upper', 2, 12)


def test_budget_result_appears_directly_instead_of_reusing_an_unrelated_tab(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import conversation_workspace as ui

    monkeypatch.setattr(ui, '_settings', lambda: (None, False))
    monkeypatch.setattr(ui, '_resources', lambda: (resources(), []))
    app = AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()', default_timeout=90).run()
    for text in (QUESTION, TARGET):
        app.chat_input(key='cw_message').set_value(text).run()
        assert not app.exception
    assert any(item.value=='목표를 충족하는 최소 예산' for item in app.subheader)
    next(button for button in app.button if button.label=='마지막 지급액만 조정').click().run()
    assert not app.exception and any('최소 총예산' in frame.value.columns for frame in app.dataframe)
    assert [item.label for item in app.get('download_button')]==['최소 예산 결과 저장']
