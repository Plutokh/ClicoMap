from streamlit.testing.v1 import AppTest

from clicomap.dashboard import conversation_workspace as ui
from clicomap.assistant.pathway_conversation import calculate
from clicomap.assistant.pathway_edits import edit_request
from pathway_support import request,policy
from calendar_support import resources
from municipal_support import context


def test_response_scope_board_followup_history_and_detail_keep_profiles(monkeypatch):
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'_observed_context',lambda *a:context())
    a=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=60).run()
    r=request();r['policies']=[policy(id='bus',name='버스',existing=[dict(quantity=2,age_months=0,activity_used=0.)]),policy(id='boiler',name='보일러',pool='other')]
    s=calculate(dict(messages=[],fields={},revision=0,result=None,history=[],question='합성 검토'),r,context())
    a.session_state['cw_state']=s;a.session_state['cw_view']='대화';a.run()
    a.chat_input(key='cw_message').set_value('버스 효과지연6개월').run()
    assert not a.exception and a.session_state['cw_state']['result'] is None
    a.chat_input(key='cw_message').set_value('신규 설치분만').run()
    assert not a.exception and a.session_state['cw_view']=='결과'
    out=a.session_state['cw_state']['result'];r=out['document']['request']
    a.button(key='cw_result_details').click().run()
    assert not a.exception and a.radio(key='cw_result_detail_tab').value=='결과 표'
    assert r['schema']==5 and a.session_state['pathway_result_tabs']=='효과 적용 범위'
    details=next(node for node in a.main if node.key=='cw_result_detail_content')
    assert details.tabs[0].label=='효과 적용 범위'
    assert any('신규 발주분' in str(df.value.to_dict()) for df in details.dataframe)
    a.chat_input(key='cw_message').set_value('2028년1월 예산2억원').run()
    assert not a.exception
    assert a.session_state['cw_state']['result']['document']['request']['cohort_response']==r['cohort_response']
    a.button(key='cw_to_chat').click().run()
    assert not a.exception
    current=a.session_state['cw_state']['fields']['pathway_request']
    assert current['cohort_response']==r['cohort_response']
