from streamlit.testing.v1 import AppTest


def test_review_shows_every_expiry_and_plan_derived_amount_as_a_scenario():
    from clicomap.assistant.conversation import new_state,respond
    from clicomap.assistant.pathway_conversation import calculate
    from scripts.research.audit_source_composition import initial,EXPIRE
    r,d=initial(expired=False);s=new_state();s['fields']['pathway_draft']=d;s=calculate(s,r)
    s=respond(s,EXPIRE,dict(regions=[]),today='2026-11-05',use_llm=False)
    r=s['fields']['pathway_request'];r['funds'][0]['grants_krw'][0]+=10000;r['budget_krw'][0]+=10000
    s=calculate(s,r)
    app=AppTest.from_string("import streamlit as st\nfrom clicomap.dashboard.policy_pathway_workspace import render_inputs\nrender_inputs(st.session_state['case'],{'regions':[]},lambda request:None)",default_timeout=20)
    app.session_state['case']=s;app.run()
    assert not app.exception
    rows=app.dataframe[0].value.set_index('재원')
    assert rows.loc['국비','잔액']=='2026-10 / 2026-11 소멸'
    assert rows.loc['국비','금액']=='70,000원'
    assert rows.loc['국비','금액구분']=='수정한 실행계획 계정의 합계 · 입력 시나리오'
