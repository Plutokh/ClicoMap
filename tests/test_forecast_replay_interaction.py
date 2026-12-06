import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_replay_date_question import COMBINED_REQUEST, interaction_scope
from clicomap.planning.forecast_replay_changes import budget_loss_note, combined_against, event_delta, paired_changes
from portfolio_support import resources


BASE = ('울산 남구 2026년 1월부터 4월까지 보관 예측으로 공통 평가 기준 PM2.5 35µg/m³ 초과일 때 대응 일정을 비교해줘. '
        '차량 운행제한과 도로 살수. 차량 운행제한은 일당 2천만원, 도로 살수는 일당 800만원. '
        '도로 살수 발동 기준 55µg/m³ 이상. 하루 지연, 예측 상한 기준, 예산 5억원, Timestral만. '
        '같은 날 여러 조치 시행. 차량 운행제한 우선. 차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. '
        '분할 지급: 2026-01-01 1천만원, 2026-04-30 4억9000만원')
WHY = '전액 지급만 했을 때보다 두 조건을 함께 바꾸면 왜 대응이 줄어?'


def ask(state,text):
    return respond(state,text,resources(),today='2026-11-09')


@pytest.mark.parametrize(('text','reference'),[
    (WHY,'payment'),
    ('운영일 제한 해제만 한 안과 두 조건 동시 변경안의 차이는?', 'calendar'),
    ('원래 조건과 두 조건 변경안은 왜 달라?', 'specified'),
    ('두 조건을 바꿨을 때 왜 더 적게 대응했어?', 'choice'),
    ('두 조건을 바꾸고 예산을 3억원으로 바꿔줘', None),
    ('예보 방법 차이도 함께 보여줘', None),
])
def test_why_question_preserves_the_reference(text,reference):
    scope=interaction_scope(text,{'axis':'combined'})
    assert (scope['reference'] if scope else None)==reference


def test_contrast_reads_same_date_and_explains_only_the_recorded_budget_reason(monkeypatch):
    completed=ask(ask(None,BASE),COMBINED_REQUEST)
    assert completed['result'],completed['clarification']
    ledger=completed['result']['document']['policy_replay']
    payment,combined=combined_against(ledger,'payment')[0]
    calendar,same_combined=combined_against(ledger,'calendar')[0]
    assert payment['plan_id']=='upfront_joint' and calendar['plan_id']=='open_joint' and combined==same_combined
    assert payment['release_profile']==combined['release_profile']=='upfront'
    assert calendar['calendar_profile']==combined['calendar_profile']=='open'
    dates=paired_changes(ledger,(payment,combined))
    gained,lost,_=event_delta(dates)
    assert (payment['events_served'],combined['events_served'],gained,lost)==(7,2,1,6)
    note=budget_loss_note(dates)
    assert '예산 부족으로 빠진 기준일 6일' in note and '2026-03-25' in note and '→ 0원' in note

    def forbidden(*args,**kwargs):
        raise AssertionError('An explanation does not rerun the simulation')
    monkeypatch.setattr('clicomap.reporting.regional_forecast.build',forbidden)
    state=ask(completed,WHY)
    assert state['result']==completed['result'] and state['revision']==completed['revision']
    assert state['forecast_context']['replay_comparison']['reference']=='payment'
    assert note in state['messages'][-1]['content']
    unclear=ask(completed,'두 조건을 바꿨을 때 왜 더 적게 대응했어?')
    assert '어느 기준과 비교할까요' in unclear['messages'][-1]['content']


def test_interaction_question_opens_the_correct_existing_pair(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import conversation_workspace as ui
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    for text in (BASE,COMBINED_REQUEST,WHY):
        app.chat_input(key='cw_message').set_value(text).run()
        assert not app.exception
    chooser=next(e for e in app.selectbox if (e.key or '').startswith('replay_delta_base_'))
    assert chooser.value=='payment'
    assert any('예산 부족으로 빠진 기준일 6일' in e.value for e in app.caption)
    assert any({'전액 지급만','두 조건 변경안'}<=set(e.value.columns) for e in app.dataframe)
    chooser.select('calendar').run()
    assert not app.exception and any({'운영일 제한 해제만','두 조건 변경안'}<=set(e.value.columns) for e in app.dataframe)
