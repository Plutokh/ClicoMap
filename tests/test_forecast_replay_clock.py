import csv
import io
import json

import pytest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.forecast_clock_replay_question import QUICK_COMPARE, requests_comparison
from clicomap.planning.forecast_clock_policy_comparison import compare
from portfolio_support import resources


QUESTION = ('울산 남구 2026년 1월부터 4월까지 보관 예측으로 공통 평가 기준 PM2.5 35µg/m³ 초과일 때 대응 일정을 비교해줘. '
            '차량 운행제한과 도로 살수. 차량 운행제한은 일당 2천만원, 도로 살수는 일당 800만원. '
            '도로 살수 발동 기준 55µg/m³ 이상. 하루 지연, 예측 상한 기준, 예산 5억원, Timestral만. '
            '같은 날 여러 조치 시행. 차량 운행제한 우선. 차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. '
            '분할 지급: 2026-01-01 2억원, 2026-03-01 3억원')
COMPARE = '전날 관측까지 쓸 때랑 이틀 전까지만 쓸 때 대응 일정과 비용이 얼마나 달라?'


def ask(state,text):
    return respond(state,text,resources(),today='2026-11-09')


def test_the_question_distinguishes_comparison_and_a_new_clock_or_budget():
    assert requests_comparison(COMPARE)
    assert requests_comparison('하루 지연 전후의 대응일 차이도 보여줘')
    assert not requests_comparison('이틀 전 관측 자료로 바꿔줘')
    assert not requests_comparison(COMPARE+' 예산을 3억원으로 바꿔줘')


def test_two_clock_replay_preserves_the_policy_and_signs_both_archived_outputs(monkeypatch):
    base=ask(None,QUESTION)
    assert base['result'],base['clarification']
    result=ask(base,COMPARE)
    assert result['result'],result['clarification']
    first=base['result']['document']['policy_replay']
    replay=result['result']['document']['policy_replay']
    assert replay['daily']==first['daily']
    assert {k:v for k,v in replay['request'].items() if k!='clock_comparison'}==first['request']
    assert result['result']['document']['input_clock']==base['result']['document']['input_clock']
    review=replay['clock_review']
    assert review['primary_horizon']==2 and not review['omitted']
    assert all(group['days']==120 and group['observed']==13 for group in review['groups'])
    assert all(group['gained']-group['lost']==group['delayed']['events_served']-group['before']['events_served']
               for group in review['groups'])
    quality=review['quality']['timestral_pm']
    assert quality['1']['overall']['mae']<quality['2']['overall']['mae']
    files=exports(result['result'])
    assert '같은 시행안의 자료 지연 비교' in files['html'] and json.loads(files['json'])==result['result']
    rows=list(csv.DictReader(io.StringIO(files['csv'].decode('utf-8-sig'))))
    assert {row['자료_시점'] for row in rows}=={'1','2'} and len(rows)==2*len(first['daily'])
    assert all(row['시점_비교_포함']=='True' for row in rows)
    with pytest.raises(ValueError,match='같은 운영일'):
        compare({1:replay,2:{**replay,'request':{**replay['request'],'budget_krw':1}}})

    def forbidden(*args,**kwargs):
        raise AssertionError('Opening the paired comparison uses the signed result')
    monkeypatch.setattr('clicomap.reporting.regional_forecast.build',forbidden)
    reopened=ask(result,QUICK_COMPARE)
    assert reopened['result']==result['result']
    assert reopened['revision']==result['revision']


def test_one_clock_weather_replay_is_kept_and_availability_is_explained():
    old=QUESTION.replace('하루 지연','지연 없이').replace('Timestral만','기존 기상 선택만')
    state=ask(None,old)
    assert state['result'],state['clarification']
    inspected=ask(state,COMPARE)
    assert inspected['result']==state['result'] and inspected['forecast_context']['replay_clock']=='missing'
    assert '전날 자료 기록만' in inspected['messages'][-1]['content']


def test_the_paired_clock_view_is_opened_from_the_conversation(monkeypatch):
    from streamlit.testing.v1 import AppTest
    from clicomap.dashboard import conversation_workspace as ui
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    for text in (QUESTION,COMPARE):
        app.chat_input(key='cw_message').set_value(text).run()
        assert not app.exception
    assert app.tabs[0].label=='자료 지연 비교'
    assert any({'마지막 관측','기준일 대응','기준 밖 대응'}<=set(frame.value.columns) for frame in app.dataframe)
    assert len(app.get('download_button'))==3
