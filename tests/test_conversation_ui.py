import pytest
from streamlit.testing.v1 import AppTest
from streamlit.proto.RootContainer_pb2 import RootContainer
from clicomap.dashboard import conversation_workspace as ui


@pytest.fixture
def app(monkeypatch):
    # Source-backed public record avoids synthetic UI-only arithmetic.
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    return AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=45).run()


def submit(a,text):return a.chat_input(key='cw_message').set_value(text).run()


def test_welcome_chat_auto_results_conditions_and_downloads(app):
    assert not app.exception and len(app.chat_input)==1
    assert any('미세먼지 정책 검토' in m.value for m in app.markdown)
    # The stable composer is pinned with CSS. A bottom-root chat widget would
    # enable Streamlit's page-wide auto-scroll even on calculation pages.
    assert RootContainer.BOTTOM not in app._tree.children
    assert app.chat_input[0] in list(app.main)
    submit(app,'나라호 2023년 공개 기록의 전력당 보고 요금은?')
    assert not app.exception and app.session_state['cw_view']=='결과'
    result=app.session_state['cw_state']['result'];assert result['kind']=='shore'
    assert len(app.get('download_button'))==3
    app.button(key='cw_to_conditions').click().run()
    assert not app.exception and app.session_state['cw_view']=='조건·근거'
    assert any('이번 계산' in h.value for h in app.subheader)


def test_invalid_followup_removes_current_download_and_shows_reconfirmation(app):
    submit(app,'나라호 2023년 육상전력 기록을 알려줘')
    submit(app,'나라호 2030년으로 바꿔줘')
    assert not app.exception and app.session_state['cw_view']=='대화'
    assert app.session_state['cw_state']['result'] is None
    # Prior frozen download is labelled history, never presented as the current result.
    assert all(item.key.startswith('cw_past_') for item in app.get('download_button'))
    assert app.session_state['cw_state']['clarification']


def test_unrelated_chat_keeps_the_result_and_can_reopen_its_model_record(app):
    from clicomap.assistant.conversation_state import result_revision

    submit(app,'나라호 2023년 공개 기록의 전력당 보고 요금은?')
    calculated=app.session_state['cw_state']
    submit(app,'투자 수익 300%라는데 주식 종목 추천해줘')
    held=app.session_state['cw_state']
    assert app.session_state['cw_view']=='대화' and held['result']==calculated['result']
    assert result_revision(held)==result_revision(calculated)
    app.button(key='cw_nav_model').click().run()
    assert not app.exception and app.session_state['cw_view']=='모형 구현'
    next(button for button in app.button if button.label=='모형 설명 열기').click().run()
    assert not app.exception
    assert any('나라호' in text.value for text in app.get('text'))
    assert all('300%' not in text.value for text in app.get('text'))


def test_practice_result_and_its_calculation_share_the_same_record(app):
    from clicomap.dashboard.policy_workbench import PRACTICE_FOLLOWUP,PRACTICE_QUESTION

    app.button(key='cw_run_practice').click().run()
    assert app.session_state['cw_view']=='대화'
    assert not app.session_state['cw_state']['messages']
    assert app.session_state['cw_example_draft']==PRACTICE_QUESTION
    assert any('질문 보내기' in node.proto.body for node in app.get('html'))

    submit(app,PRACTICE_QUESTION)
    assert not app.exception and app.session_state['cw_view']=='대화'
    thread=app.session_state['cw_thread_id']
    first = app.session_state['cw_state']['result']
    assert first['document']['result']['conditional_air_voc_change_kg']==208
    assert any('추가 질문하기' in node.proto.body for node in app.get('html'))
    first_answer = next(node.value for node in app.markdown if '| 항목 | 기존 | 신규 |' in node.value)
    assert '| **재료 사용량** | 1,000L | 1,200L |' in first_answer
    assert '| **VOC 함유량** | 500g/L | 200g/L |' in first_answer
    assert '기존 400 kg → 신규 192 kg' in first_answer

    app.button(key='cw_guide_followup_question').click().run()
    assert app.session_state['cw_example_draft']==PRACTICE_FOLLOWUP
    assert app.session_state['cw_state']['result']['seal']==first['seal']
    assert len(app.session_state['cw_state']['messages'])==2
    submit(app,PRACTICE_FOLLOWUP)
    assert not app.exception and app.session_state['cw_view']=='대화'
    assert app.session_state['cw_thread_id']==thread
    state=app.session_state['cw_state']
    assert [message['content'] for message in state['messages'] if message['role']=='user']==[PRACTICE_QUESTION,PRACTICE_FOLLOWUP]
    result=state['result']
    assert result['document']['result']['conditional_air_voc_change_kg']==160
    assert any('첫 답변 208 kg에서 새 답변 160 kg' in node.proto.body for node in app.get('html'))
    changes=next(node.proto.body for node in app.get('html') if 'class="cw-voc-followup"' in node.proto.body)
    assert all(value in changes for value in ('바뀐 조건','신규 용제 사용량','1,200 L → 1,500 L',
                                               '그대로 적용한 조건','기존 1,000 L','기존 500 g/L · 신규 200 g/L',
                                               '기존 80 % · 신규 80 %'))
    answer = next(node.value for node in app.markdown if '| **재료 사용량** | 1,000L | 1,500L |' in node.value)
    assert '| 항목 | 기존 | 신규 |' in answer
    assert '기존 400 kg → 신규 240 kg' in answer

    app.button(key='cw_show_result').click().run()
    assert app.session_state['cw_view']=='결과'
    assert any('결과 읽기' in node.proto.body for node in app.get('html'))
    current = next(tab for tab in app.tabs if tab.label=='현재 분석')
    reference = next(tab for tab in app.tabs if tab.label=='서울 사례 추세')
    assert {chart.key for chart in current.get('plotly_chart')}=={'cw_voc_overview'}
    assert {chart.key for chart in reference.get('plotly_chart')}=={'cw_result_rotation_trend'}
    assert not app.table and not app.get('download_button')
    assert any('cw-result-changes' in node.proto.body and '1,200 L → 1,500 L' in node.proto.body
               for node in app.get('html'))
    app.button(key='cw_result_details').click().run()
    balance = app.table[0].value
    assert list(balance.columns) == ['기존', '신규', '기존−신규']
    assert balance.loc['공기로 나간 VOC 추정량 (kg)'].tolist() == ['400', '240', '160']

    app.button(key='cw_visual_calculation').click().run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert app.radio(key='cw_result_detail_tab').value=='계산 과정'
    assert app.session_state['cw_state']['result']['seal']==result['seal']
    worked = next(node.proto.body for node in app.get('html') if 'cw-worked-values' in node.proto.body)
    assert '기존 400 kg − 신규 240 kg ≈ 160 kg' in worked
    assert app.button(key='cw_guide_end_calculation').label=='가이드 마치기'
    app.button(key='cw_guide_end_calculation').click().run()

    app.radio(key='cw_result_detail_tab').set_value('조건·출처').run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    applied = app.table[0].value
    assert list(applied.columns) == ['기존', '신규']
    assert applied.loc['재료 사용량'].tolist() == ['1,000L', '1,500L']
    assert app.button(key='cw_docked_panel_close').label=='패널 닫기'
    assert not any('cw-worked-values' in node.proto.body for node in app.get('html'))
    app.button(key='cw_docked_panel_close').click().run()
    assert not app.table and app.get('plotly_chart')

    app.button(key='cw_nav_analysis').click().run()
    app.button(key='cw_to_chat').click().run()
    submit(app,'대안 사용량을 1,600L로 바꿔줘.')
    assert not app.exception and app.session_state['cw_view']=='대화'
    assert app.session_state['cw_state']['result']['document']['result']['conditional_air_voc_change_kg']==144
    assert any('1,500 L → 1,600 L' in node.proto.body for node in app.get('html'))


def test_free_text_solvent_comparison_stays_in_chat_until_result_is_opened(app):
    submit(app, '부산에서 자전거 금속 프레임을 도장하는 작업장입니다. 구매 회의에서 용제를 바꾸면 공기 중으로 나가는 VOC가 '
           '얼마나 줄어드는지 설명해야 해요. 지금 용제는 640 L를 쓰고 VOC는 420 g/L, 공기로 배출되는 비율은 70%입니다. '
           '검토 중인 용제는 760 L를 쓰고 VOC는 190 g/L, 공기 배출 비율은 50%예요. '
           '바꾸기 전후의 공기 배출량과 얼마나 줄어드는지 kg과 %로 알려 주시고, 적용한 수치도 같이 보여 주세요.')
    assert not app.exception and app.session_state['cw_view']=='대화'
    assert 'cw_guide_active' not in app.session_state
    first = app.session_state['cw_state']['result']
    assert any('| **재료 사용량** | 640L | 760L |' in node.value for node in app.markdown)
    assert not app.table

    submit(app, '아까 말씀드린 수치에서 새 용제 사용량만 760 L에서 820 L로 정정할게요. '
           '나머지 조건은 그대로 두고 공기 중 VOC 배출량이 얼마나 줄어드는지 다시 계산해 주세요.')
    assert not app.exception and app.session_state['cw_view']=='대화'
    current = app.session_state['cw_state']['result']
    old, new = (result['document']['request']['segments'][0] for result in (first, current))
    assert new == {**old, 'policy_quantity': 820}
    assert any('| **재료 사용량** | 640L | 820L |' in node.value for node in app.markdown)
    assert any('760 L → 820 L' in node.proto.body for node in app.get('html'))

    app.button(key='cw_show_result').click().run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert app.session_state['cw_state']['result']['seal']==current['seal']
    assert not app.table and app.get('plotly_chart')
    app.button(key='cw_result_details').click().run()
    assert app.table[0].value.loc['공기로 나간 VOC 추정량 (kg)'].tolist()==['188.16','77.9','110.26']


@pytest.mark.parametrize(('entry', 'kind'), [
    ('road', 'road_cleaning_study'),
    ('forecast', 'forecast_review'),
    ('settlement', 'incinerator_reference'),
    ('facility', 'incinerator_reference'),
])
def test_named_public_examples_open_the_promised_result_without_an_edit_step(app, entry, kind):
    app.button(key='cw_public_'+entry).click().run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    result=app.session_state['cw_state']['result']
    assert result['kind']==kind and 'cw_example_draft' not in app.session_state
    if entry=='forecast':
        assert next(metric.value for metric in app.metric if metric.label=='예측 범위에 든 관측')=='3건 중 3건'
    if entry=='road':
        assert app.metric[0].value=='131 → 63.75 µg/m³'
        assert app.get('plotly_chart') and not app.table
        app.button(key='cw_result_details').click().run()
        app.radio(key='cw_result_detail_tab').set_value('계산 과정').run()
        body = ' '.join(item.value for item in app.markdown)
        assert '51.82%' in body and '51.34%' in body


def test_new_conversation_clears_context_and_preserves_session_credentials(app):
    app.session_state['llm_api_key']='synthetic-session-only'
    submit(app,'나라호 2023년 공개 기록 보기')
    app.button(key='cw_new').click().run()
    assert not app.exception and app.session_state['cw_state']['messages']==[]
    assert app.session_state['llm_api_key']=='synthetic-session-only'
    assert not app.get('download_button')


def test_public_app_entry_is_conversation_not_an_empty_planning_form():
    a=AppTest.from_string('from clicomap.app import main\nmain()',default_timeout=90).run()
    assert not a.exception and a.session_state['view_mode']=='Assistant'
    assert not any(r.key=='view_mode' for r in a.radio)
    assert len(a.chat_input)==1 and not any(getattr(x,'key',None)=='pw_mode' for x in a.radio)
    a.session_state['view_mode']='Historical'
    a.run()
    assert a.session_state['view_mode']=='Assistant' and len(a.chat_input)==1


def test_composer_stays_registered_and_submission_is_consumed_once_across_model_navigation(app, monkeypatch):
    calls = []
    send = ui._send
    def observed(text, *args):
        calls.append(text)
        return send(text, *args)
    monkeypatch.setattr(ui, '_send', observed)
    submit(app, '나라호 2023년 공개 기록의 전력당 보고 요금은?')
    assert not app.exception
    widget_id = app.chat_input(key='cw_message').id
    for text in ('나라호 2023년 공개 기록 보기', '나라호 2023년 전력당 보고 요금은?'):
        focus_generation = app.session_state['cw_focus_generation']
        app.button(key='cw_nav_model').click().run()
        assert not app.exception
        assert app.session_state['cw_focus_generation'] == focus_generation + 1
        assert app.chat_input(key='cw_message').id == widget_id
        assert app.chat_input(key='cw_message').proto.disabled
        app.button(key='cw_nav_chat').click().run()
        assert not app.exception and not app.chat_input(key='cw_message').proto.disabled
        submit(app, text)
        assert not app.exception
        assert calls.count(text) == 1
        assert app.session_state['cw_state']['messages'][-2]['content'] == text
    assert len(calls) == 3
