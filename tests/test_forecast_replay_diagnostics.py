import pytest

from clicomap.assistant.conversation import respond
from clicomap.assistant.forecast_replay_diagnostics import requested_filter
from portfolio_support import resources


QUESTION = ('울산 남구 2026년 1월부터 4월까지 보관 예측으로 공통 평가 기준 PM2.5 35µg/m³ 초과일 때 대응 일정을 비교해줘. '
            '차량 운행제한과 도로 살수. 차량 운행제한은 일당 2천만원, 도로 살수는 일당 800만원. '
            '도로 살수 발동 기준 55µg/m³ 이상. 하루 지연, 예측 상한 기준, 예산 5억원, Timestral만. '
            '같은 날 여러 조치 시행. 차량 운행제한 우선. 차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. '
            '분할 지급: 2026-01-01 1천만원, 2026-04-30 4억9000만원')


def ask(state, question, **kwargs):
    return respond(state, question, resources(), today='2026-11-09', **kwargs)


@pytest.mark.parametrize(('question','expected'),[
    ('왜 고농도일에 대응하지 못했나요?', 'missed'),
    ('놓친 날과 이유 보기', 'missed'),
    ('지급 전이라 놓친 날짜를 보여줘', 'release'),
    ('운영일 때문에 놓친 날만 알려줘', 'calendar'),
    ('예산 부족으로 대응하지 못한 날만 보여줘', 'budget'),
    ('경보 기준 미충족으로 놓친 날만', 'rule'),
    ('왜 대응 못했어? 예산을 3억원으로 바꿔줘', None),
    ('다른 정책의 놓친 날을 보여줘', None),
    ('2025년에 놓친 날을 보여줘', None),
])
def test_miss_intent_distinguishes_an_edit(question, expected):
    assert requested_filter(question)==expected


def test_diagnostic_uses_frozen_days_without_creating_an_analysis(monkeypatch):
    initial=ask(None,QUESTION)
    assert initial['result'],initial['clarification']
    replay=initial['result']['document']['policy_replay']
    key=replay['scenarios'][0]['plan_id']
    rows=[r for r in replay['daily'] if r['plan_id']==key and r['observed_event'] and r['reason']=='release']
    assert rows
    def forbidden(*args,**kwargs):
        raise AssertionError('A display question must not call a provider or rebuild the scenario')
    with monkeypatch.context() as guard:
        guard.setattr('clicomap.assistant.provider.request_json',forbidden)
        guard.setattr('clicomap.reporting.regional_forecast.build',forbidden)
        inspected=ask(initial,'지급 전이라 놓친 날짜를 보여줘',use_llm=True,config=object())
    assert inspected['result']==initial['result'] and inspected['history']==initial['history']
    assert inspected['question']==initial['question'] and inspected['revision']==initial['revision']
    assert inspected['forecast_context']['replay_diagnostics']=='release'
    assert f'{len(rows)}일입니다' in inspected['messages'][-1]['content']
    edited=ask(inspected,'1월 지급액을 4천만원으로 바꿔줘. 총예산 5억3천만원')
    assert edited['result'], edited['clarification']
    assert edited['result']['seal']!=initial['result']['seal']
    assert 'replay_diagnostics' not in edited['forecast_context']


def test_diagnostic_opens_daily_panel_and_filters_observed_misses(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import conversation_workspace as ui

    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    app.chat_input(key='cw_message').set_value(QUESTION).run()
    initial=app.session_state['cw_state']['result']
    app.chat_input(key='cw_message').set_value('지급 전이라 놓친 날짜를 보여줘').run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    state=app.session_state['cw_state']
    assert state['result']['seal']==initial['seal']
    assert next(p.value for p in app.selectbox if (p.key or '').startswith('policy_replay_day_filter_'))=='release'
    missed=next(frame.value for frame in app.dataframe if '놓친 이유' in frame.value.columns)
    ledger=initial['document']['policy_replay']
    group=ledger['scenarios'][0]['plan_id']
    expected=[r for r in ledger['daily'] if r['plan_id']==group and r['observed_event'] and r['reason']=='release']
    assert missed['날짜'].tolist()==[r['date'] for r in expected]
    assert missed['관측 농도'].gt(35).all()
