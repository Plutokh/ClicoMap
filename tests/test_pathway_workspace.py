from streamlit.testing.v1 import AppTest
from clicomap.dashboard import conversation_workspace as ui
from calendar_support import resources
from clicomap.dashboard.conversation_history import HistoryStore,new_id
from municipal_support import context

QUESTION='서울 강남구 보일러 지원을 3년간 첫해 3천만원, 둘째 해 6천만원, 셋째 해 1억원으로 단계적으로 확대해줘. 설치 준비1개월, 효과 지연6개월, 상승 시간상수3개월, 수명5년으로 검토해줘.'

def app(monkeypatch):
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(resources(),[]))
    monkeypatch.setattr(ui,'_observed_context',lambda *args:context())
    return AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=60).run()

def test_staged_question_review_calculation_downloads_and_reopened_history(monkeypatch,tmp_path):
    a=app(monkeypatch);a.chat_input(key='cw_message').set_value(QUESTION).run()
    assert not a.exception
    assert a.session_state['cw_state']['route']=='pathway'
    assert '평가 개월 수가 여러' not in a.session_state['cw_state']['clarification']['prompt']
    assert a.session_state['cw_state']['fields']['pathway_draft']['annual_budgets']=={0:30000000,1:60000000,2:100000000}
    a.selectbox(key='pathway_focus_1').select('boiler').run();assert not a.exception
    a.multiselect(key='pathway_comparisons_1').select('zero_lag').run();assert not a.exception
    a.button(key='pathway_run_1').click().run()
    assert not a.exception and a.session_state['cw_view']=='결과', [e.value for e in a.error]+[e.value for e in a.warning]+[e.value for e in a.caption]
    state=a.session_state['cw_state'];result=state['result'];assert result['kind']=='pathway'
    assert result['observation_context']['available'] and result['observation_context']['policy_effect'] is False
    assert 'cw_result_pathway_trend' in {c.key for c in a.get('plotly_chart')}
    a.button(key='cw_result_details').click().run()
    assert 'pathway_observation_chart' in {c.key for c in a.get('plotly_chart')}
    assert len(result['comparison_documents'])==1
    assert result['document']['request']['budget_krw'][::12]==[30000000,60000000,100000000]
    p=result['document']['request']['policies'][0]
    assert (p['lead_months'],p['lag_months'],p['ramp_months'],p['life_months'])==(1,6,3.,60)
    a.radio(key='cw_result_detail_tab').set_value('저장').run()
    assert len(a.get('download_button'))==3
    store=HistoryStore(tmp_path/'pathway.sqlite3');owner,thread=new_id(),new_id();store.save(owner,thread,state,{},state['messages'])
    analysis=store.analyses(owner)[0];reopened=store.load(owner,analysis['id'],analysis=True)
    assert reopened['state']['result']==result
    a.button(key='cw_to_chat').click().run();assert not a.exception
    assert a.selectbox(key='pathway_focus_2').value=='boiler'

def test_industry_context_does_not_substitute_public_bus_or_boiler(monkeypatch):
    a=app(monkeypatch)
    a.chat_input(key='cw_message').set_value('산업단지 집진기 사업을 첫해 시범사업으로 시작하고 둘째 해 예산을 확대해줘').run()
    assert not a.exception and a.radio(key='pathway_basis_1').value=='직접 사업 설계'
    assert a.button(key='pathway_run_1').disabled and a.session_state['cw_state']['result'] is None


def test_industry_question_can_choose_mixed_candidates_without_fabricating_values(monkeypatch):
    from clicomap.dashboard.policy_workbench import EXAMPLES

    a=app(monkeypatch)
    question=EXAMPLES['집행 일정'][1][1]
    a.chat_input(key='cw_message').set_value(question).run()
    assert a.radio(key='pathway_basis_1').value=='직접 사업 설계'
    a.radio(key='pathway_basis_1').set_value('공개 참고와 직접 설계 함께').run()
    assert not a.exception and a.selectbox(key='pathway_focus_1').value=='boiler'
    assert a.button(key='pathway_run_1').disabled
    assert any('공공지원 지출만' in x.value for x in a.warning)
    assert a.session_state['cw_state']['fields']['pathway_draft']['annual_budgets']=={0:100000000,1:200000000}
    assert a.number_input(key='pathway_years_1').value==2
    import streamlit as st
    editor=st.data_editor
    def with_declared_row(frame,*args,**kwargs):
        if kwargs.get('key')=='pathway_custom_1':
            result=frame.copy()
            for key,value in {'사업':'산업 방지시설','적격 재고':5,'월 설치 상한':5,'대당 설치비_원':10000000,'대당 월운영비_원':0,'NOx_kg/년':120.,'효과 근거':'검토 가정','비용 근거':'지원금 가정'}.items():result.loc[0,key]=value
            return result
        return editor(frame,*args,**kwargs)
    monkeypatch.setattr(st,'data_editor',with_declared_row)
    a.run()
    assert a.selectbox(key='pathway_scope_public_1').value=='public_support'
    assert not a.exception and not a.button(key='pathway_run_1').disabled
    a.button(key='pathway_run_1').click().run()
    assert not a.exception and a.session_state['cw_view']=='결과', [e.value for e in a.error]+[e.value for e in a.warning]+[e.value for e in a.caption]
    result=a.session_state['cw_state']['result']['document']
    assert result['request']['provenance']['kind']=='mixed_public_and_declared'
    assert {p['name'] for p in result['request']['policies']}=={'가정용 LNG 콘덴싱 보일러','산업 방지시설'}
    assert sum(result['orders']['custom_1'])==5
    assert result['nominal_spend_krw']<=300000000
    a.button(key='cw_to_chat').click().run()
    assert not a.exception and a.radio(key='pathway_basis_2').value=='공개 참고와 직접 설계 함께'
    assert a.selectbox(key='pathway_scope_public_2').value=='public_support'


def test_expanded_budget_example_runs_as_declared_scenario(monkeypatch):
    from clicomap.dashboard.policy_workbench import EXAMPLES

    a=app(monkeypatch)
    a.chat_input(key='cw_message').set_value(EXAMPLES['집행 일정'][0][1]).run()
    assert not a.exception and not a.button(key='pathway_run_1').disabled
    a.button(key='pathway_run_1').click().run()
    assert not a.exception and a.session_state['cw_view']=='결과'
    d=a.session_state['cw_state']['result']['document']
    assert d['request']['budget_krw'][::12]==[100000000,200000000,300000000]
    assert d['request']['cost_scope']=='public_support'
    assert d['nominal_spend_krw']<=600000000

def test_custom_edit_preserves_monthly_conditions_existing_assets_and_rules():
    from pathway_support import request
    from clicomap.dashboard.policy_pathway_workspace import _custom_rows,_base_custom,_merge_custom
    old=request();old['provenance']['kind']='user_declared';p=old['policies'][0]
    p['participation'][5]=.3;p['capacity'][7]=1;p['existing']=[dict(quantity=2,age_months=3,activity_used=0)]
    old['rules']=[dict(at_month=11,from_month=12,indicator='uptake',operator='lt',threshold=.5,budget_multiplier=2)]
    # Keep both declared effect cases unchanged through the scalar editor.
    p['effects_annual_kg']={k:{s:v.get(s) for s in __import__('clicomap.planning.policy_pathways',fromlist=['SPECIES']).SPECIES} for k,v in p['effects_annual_kg'].items()}
    rows=_custom_rows(old);new=__import__('copy').deepcopy(old);new['policies']=_base_custom(24,rows)
    merged=_merge_custom(new,old)
    assert merged['policies'][0]['participation'][5]==.3 and merged['policies'][0]['capacity'][7]==1
    assert merged['policies'][0]['existing']==p['existing'] and merged['rules']==old['rules']
    assert merged['policies'][0]['effects_annual_kg']==p['effects_annual_kg']
