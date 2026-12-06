"""Purpose priorities survive real Streamlit conversation and result transitions."""
import pytest
from streamlit.testing.v1 import AppTest
from clicomap.dashboard import conversation_workspace as ui
from clicomap.assistant.portfolio_parse import CONFIRM
from clicomap.reporting.policy_portfolio import number
from portfolio_support import resources
from municipal_support import context


@pytest.mark.parametrize('followup,purpose,first_tab',[
    ('','budget','실행 대안'),
    ('감축량만 정확히 보여줘','effects','공동 물질'),
    ('이전 관측과 근거를 보여줘','evidence','근거·가정'),
    ('왜 이 정책이 더 나아?','comparison','실행 대안'),
    ('NOx 최소100kg을 가장 적은 공공지원금으로 달성해줘','target','목표 달성'),
])
def test_first_panel_and_downloads_follow_question_purpose(monkeypatch,followup,purpose,first_tab):
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'_observed_context',lambda *args:context())
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90).run()
    app.chat_input(key='cw_message').set_value('서울 강남구에서3년 예산1억원으로 어떤 정책이 NOx를 가장 많이 줄일까? 버스최대3대 보일러최대60대').run()
    next(b for b in app.button if b.label==CONFIRM).click().run()
    if followup:app.chat_input(key='cw_message').set_value(followup).run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    state=app.session_state['cw_state'];assert state['fields']['view_purpose']==purpose
    assert app.get('plotly_chart') and not app.dataframe
    app.button(key='cw_result_details').click().run()
    app.radio(key='cw_result_detail_tab').set_value('저장').run()
    assert {b.key for b in app.get('download_button') if not b.key.startswith('cw_past_')}=={'cw_html','cw_csv','cw_json'}
    app.radio(key='cw_result_detail_tab').set_value('결과 표').run()
    details = next(node for node in app.main if node.key=='cw_result_detail_content')
    tabs = details.get('tab')
    assert tabs[0].label==first_tab
    assert {'과거 관측','근거·가정','공동 물질','계산 조건','비용·효과 그래프'}<={t.label for t in tabs}
    doc=state['result']['document']
    best=next(row for row in doc['candidates'] if row['id']==doc['best_ids'][0])
    estimate_column='NOx 순감축 추정 하한 (t)'
    estimates=next(d.value for d in app.dataframe if estimate_column in d.value.columns)
    assert estimates.columns[1]==estimate_column
    low=number(best['minimum_reductions']['NOx'])
    high=number(best['maximum_reductions']['NOx'])
    assert estimates.loc[estimates['표시']=='우선 검토안',estimate_column].tolist()==[low]
    summary=next(node.proto.body for node in app.get('html') if 'class="cw-portfolio-outcome"' in node.proto.body)
    assert 'NOx 순감축 추정 범위' in summary and f'{low} ~ {high} t' in summary
    assert '추천 대수 / 후보 상한' in summary
    bus,boiler=best['quantities']
    assert f'경유버스 저감장치 <strong>{bus}대 / 3대' in summary
    assert f'LNG 보일러 <strong>{boiler}대 / 60대' in summary
    if purpose=='target':
        request=doc['request']
        assert request['mode']=='min_cost' and request['minimum_tonnes']['NOx']==.1
        assert any('적용 기준' in d.value.columns and any(d.value['적용 기준'].eq('0.1')) for d in app.dataframe)


def test_compact_fixed_plan_keeps_policy_contributions_in_calculation_details(monkeypatch):
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'_observed_context',lambda *args:context())
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=60).run()
    app.chat_input(key='cw_message').set_value('서울 강남구에서 3년 동안 버스3대와 보일러60대를 설치할 때 각각의 효과를 알려줘').run()
    next(b for b in app.button if b.label==CONFIRM).click().run()
    assert not app.exception and app.tabs[0].label=='공동 물질'
    assert all('class="cw-portfolio-outcome"' not in node.proto.body for node in app.get('html'))
    doc=app.session_state['cw_state']['result']['document']
    assert doc['candidates'][0]['quantities']==[3,60] and not doc['best_ids']
    contribution=next(t.value for t in app.dataframe if '지정대수' in t.value.columns)
    assert len(contribution)==18 and set(contribution['지정대수'])=={'3','60'}


def test_uptake_comparison_and_model_record_show_the_same_plan_difference(monkeypatch):
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'_observed_context',lambda *args:context())
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=60).run()
    field=app.chat_input(key='cw_message')
    field.set_value('서울 강남구에서 3년 동안 보일러 100대를 지원하려고 했는데 신청이 40가구밖에 안 되면 결과가 얼마나 달라지나요?').run()
    app.chat_input(key='cw_message').set_value('지원 적격 보일러 정확히 40대의 효과로 검토').run()
    next(button for button in app.button if button.label==CONFIRM).click().run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    frame=next(table.value for table in app.dataframe if '당초 계획' in table.value.columns)
    cost=frame.loc[frame['항목']=='공공지원 예약액'].iloc[0]
    assert (cost['당초 계획'],cost['확인 실행'],cost['변화'])==('60,000,000','24,000,000','-36,000,000')
    pm=frame.loc[frame['항목']=='PM2.5 직접 순감축','변화'].iloc[0]
    next(button for button in app.button if button.label=='모형 구현').click().run()
    panel=next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    assert all(token in panel for token in ('실제 적용값','숫자를 대입한 식','분석 화면 결과','40 − 100','600,000','-36,000,000'))
    assert '0.81' in panel and '0.243' in panel and f'변화 {pm} kg' in panel
