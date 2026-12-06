from copy import deepcopy

import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_replay_date_question import requested_comparison
from clicomap.planning.forecast_replay_changes import event_delta, paired_changes, pairs
from portfolio_support import resources


BASE = ('울산 남구 2026년 1월부터 4월까지 보관 예측으로 공통 평가 기준 PM2.5 35µg/m³ 초과일 때 대응 일정을 비교해줘. '
        '차량 운행제한과 도로 살수. 차량 운행제한은 일당 2천만원, 도로 살수는 일당 800만원. '
        '도로 살수 발동 기준 55µg/m³ 이상. 하루 지연, 예측 상한 기준, 예산 5억원, Timestral만. '
        '같은 날 여러 조치 시행. 차량 운행제한 우선. 차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘.')
RELEASE = ' 분할 지급: 2026-01-01 1천만원, 2026-04-30 4억9000만원'
QUERY = '분할 지급 대신 처음에 전액을 받았다면 어느 날에 더 대응할 수 있었어?'
CALENDAR = '운영일 제한을 풀었으면 어떤 날에 대응이 달라져?'


def ask(state, text, **options):
    return respond(state,text,resources(),today='2026-11-09',**options)


@pytest.mark.parametrize(('text','axis'),[
    (QUERY,'payment'), (CALENDAR,'calendar'), ('PM2.5 대응은 일괄 지급이면 어떤 날이 달라져?','payment'),
    ('운영일 제한을 풀고 일괄 지급이면 날짜가 어떻게 달라져?', 'choice'),
    ('분할 지급 대신 시작일 전액으로 바꿔서 다시 계산해줘',None),
    ('1월에 4천만원 분할 지급하면 어느 날에 대응해?',None),
    ('운영일 제한을 풀고 어떤 날에 건강편익이 커져?',None),
])
def test_date_questions_are_separate_from_edits(text,axis):
    scope = requested_comparison(text)
    assert (scope['axis'] if scope else None)==axis


def test_saved_date_pairs_are_read_only_and_reconcile_scope(monkeypatch):
    initial = ask(None,BASE+RELEASE)
    assert initial['result'],initial['clarification']
    replay = initial['result']['document']['policy_replay']
    payment, = pairs(replay,'payment')
    calendar, = pairs(replay,'calendar')
    assert payment[0]['calendar_profile']==payment[1]['calendar_profile']=='specified'
    assert calendar[0]['release_profile']==calendar[1]['release_profile']=='dated'
    assert all(a['model']==b['model'] and a['rule']==b['rule'] for a,b in (payment,calendar))
    delta = paired_changes(replay,payment)
    gained,lost,_ = event_delta(delta)
    assert gained>0 and gained-lost==payment[1]['events_served']-payment[0]['events_served']
    corrupt = deepcopy(replay)
    day = next(row for row in corrupt['daily'] if row['plan_id']==payment[1]['plan_id'])
    day['observed']+=1
    with pytest.raises(ValueError,match='관측·예보'):
        paired_changes(corrupt,payment)

    def forbidden(*args, **kwargs):
        raise AssertionError('Comparison must not call the provider or rebuild the scenario')
    monkeypatch.setattr('clicomap.assistant.provider.request_json',forbidden)
    monkeypatch.setattr('clicomap.reporting.regional_forecast.build',forbidden)
    compared = ask(initial,QUERY,use_llm=True,config=object())
    assert compared['result']==initial['result'] and compared['revision']==initial['revision']
    assert f'추가 대응 {gained}일, 빠진 대응 {lost}일' in compared['messages'][-1]['content']
    assert compared['forecast_context']['replay_comparison']['axis']=='payment'
    other = ask(compared,'선형 회귀에서 일괄 지급이었다면 어느 날에 더 대응했어?')
    assert '포함된 경우가 없습니다' in other['messages'][-1]['content']
    assert other['forecast_context']['replay_comparison']['models']==['ridge_pm']
    excluded = ask(compared,'Timestral 말고 일괄 지급 때 어느 날에 더 대응했어?')
    assert excluded['forecast_context']['replay_comparison']['unsupported']
    single = ask(compared,'도로 살수만 했을 때 일괄 지급이면 어느 날에 더 대응했어?')
    assert single['forecast_context']['replay_comparison']['unsupported']
    both = ask(compared,'운영일 제한을 풀고 일괄 지급이면 어느 날에 대응이 달라져?')
    assert '먼저 볼 조건을 골라주세요' in both['messages'][-1]['content']
    assert both['forecast_context']['replay_comparison']['axis']=='choice'


def test_app_opens_the_date_comparison_with_observed_differences(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import conversation_workspace as ui

    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    app = AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    app.chat_input(key='cw_message').set_value(BASE+RELEASE).run()
    initial = app.session_state['cw_state']['result']
    app.chat_input(key='cw_message').set_value(QUERY).run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert app.session_state['cw_state']['result']==initial
    assert any(tab.label=='날짜별 차이' for tab in app.tabs)
    selected = next(frame.value for frame in app.dataframe if '시작일 전액' in frame.value.columns)
    ledger = initial['document']['policy_replay']
    expected = [row for row in paired_changes(ledger,pairs(ledger,'payment')[0]) if row['event']]
    assert selected['날짜'].tolist()==[row['date'] for row in expected]
    assert selected['관측 농도'].gt(35).all()
    assert len(app.get('download_button'))==3
