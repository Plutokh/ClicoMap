"""Requested preference switches must replace old fixed-weight score summaries."""
from copy import deepcopy
from fractions import Fraction
import json

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.forecast_response_weight_question import SWITCHES
from clicomap.reporting.forecast_comparison_record import select
from clicomap.reporting.forecast_switch_proof import check
from forecast_record_support import ask, project, weighted, PLAIN_OPENING, WEIGHT


def profile(key,*lines):
    return dict(key=key,label=key,rows=[dict(missed=m,ordinary=n) for m,n in lines])


@pytest.mark.parametrize('items,weight,below,above,tied,score',[
    ([profile('A',(10,4)),profile('B',(8,5)),profile('C',(9,5))],Fraction(1,2),['A'],['B'],['A','B'],9),
    ([profile('A',(1,0),(0,7)),profile('B',(2,1),(0,2))],Fraction(3),['B'],['A'],['A','B'],7),
    ([profile('A',(0,2)),profile('B',(0,2),(1,1))],Fraction(1),['A','B'],['A'],['A','B'],2),
    ([profile('A',(3,0)),profile('B',(0,1))],Fraction(1,3),['A'],['B'],['A','B'],1),
])
def test_exact_boundary_and_both_open_intervals_handle_maxima_ties_and_fractions(items,weight,below,above,tied,score):
    proof=check(items,weight,expected_below=below,expected_above=above,expected_tied=tied)
    assert proof['weight']==weight and proof['score']==score
    a,b=proof['witnesses']
    assert a['missed']*weight+a['ordinary']==b['missed']*weight+b['ordinary']==score
    assert proof['probes'][0]<weight<proof['probes'][1]


def test_intersection_of_dominated_lines_is_not_a_change_of_the_lowest_rank():
    items=[profile('A',(0,0)),profile('B',(10,1)),profile('C',(1,10))]
    with pytest.raises(ValueError,match='최저 순위'):
        check(items,1,expected_below=['B'],expected_above=['C'])


@pytest.fixture(scope='module')
def normal():
    return ask(ask(None,PLAIN_OPENING),WEIGHT)


@pytest.fixture(scope='module')
def switching(normal):
    return ask(normal,'몇 배부터 순위가 바뀌어?')


def expressions(run,column):
    return [row.expression for row in run['columns'][column]]


def test_actual_ulsan_record_shows_half_weight_nine_points_and_keeps_cash_separate(switching):
    before=deepcopy(switching)
    run=project(switching)
    assert run['method_id']=='forecast_switch'
    assert run['request']['budget_krw']==200_000_000
    assert '10w + 4 = 8w + 5' in expressions(run,1)
    assert 'w = (5 − 4) / (10 − 8) = 0.5배' in expressions(run,1)
    assert all('9점' in text for text in expressions(run,1)[:2])
    assert expressions(run,2)[0]=='0.5배'
    assert {text for text in expressions(run,2) if text.endswith('원')}=={'140,000,000원','200,000,000원'}
    assert run['metrics'][0]['value']=='0.5'
    assert switching==before


def test_analysis_panel_choice_survives_group_edits_and_has_an_explicit_no_switch_group(normal):
    run=project(normal,panel='전환점')
    assert run['method_id']=='forecast_switch' and run['scenario_selection']['panel']=='전환점'
    moved=select(normal['result']['document'],run,group=1)
    assert moved['method_id']=='forecast_switch'
    empty=select(normal['result']['document'],moved,group=2)
    assert '없음' in expressions(empty,2) and empty['scenario_controls'].keys()=={'group'}
    current=select(normal['result']['document'],empty,panel='현재 배수')
    assert current['method_id']=='forecast_weight'


def test_notice_no_switch_uses_all_actual_profiles_without_claiming_zero_pollution_effect(weighted):
    state=ask(weighted,SWITCHES)
    run=project(state)
    assert run['method_id']=='forecast_switch' and run['request']['budget_krw']==552_000_000
    assert '없음' in expressions(run,2) and run['scenario_controls']=={}
    assert any('열린 구간' in text for text in expressions(run,1))
    assert run['metrics']==[dict(label='검토 범위 내 최저 순위 전환',value='없음',unit='')]
    assert run['detail_tables']['전환점 결론의 추가 검산 지표'][0]['값']==3
    assert len(run['detail_tables']['전환점 검토의 실제 미대응·평상시 대응 계수'])==len(run['chart']['profiles'])*4


def test_tampered_boundary_is_rejected_instead_of_returning_an_old_score(switching):
    run=deepcopy(project(switching))
    run['weight_source']['report']['groups'][0]['crossings'][0]['weight']=Fraction(2,3)
    with pytest.raises(ValueError,match='전환점'):
        select(switching['result']['document'],run,point=0)


@pytest.mark.parametrize('budget,weight,score', [('6억2500만원','2',46),('6억7500만원','1',33)])
def test_actual_notice_maximum_changes_branch_and_keeps_each_witness_cash_ledger(weighted,budget,weight,score):
    state=ask(ask(weighted,'예산을 '+budget+'으로'),SWITCHES)
    run=project(state)
    assert run['method_id']=='forecast_switch' and expressions(run,2)[0]==weight+'배'
    assert all(f'= {score}점' in text and text.startswith('max(') for text in expressions(run,1)[:2])
    assert all('501' not in text for text in expressions(run,1))
    assert len(run['chart']['profiles'])==12
    assert run['stats']['spent_krw']==sum(row['spent_krw'] for row in run['service_rows'])
    assert run['metrics'][0]['value']==weight


def test_no_feasible_notice_is_not_reported_as_no_preference_switch(weighted):
    state=ask(ask(weighted,'예산을 7억5천만원으로'),SWITCHES)
    run=project(state)
    assert run['method_id']=='forecast_switch' and not run['chart']
    assert '목표를 충족한 후보가 없어' in expressions(run,2)[0]
    assert '없음' not in expressions(run,2)
    assert any('모든 후보 미충족' in text for text in expressions(run,2))
    assert any('목표 ≤ 20일' in text for text in expressions(run,1))
    assert len(run['metrics'])==1 and run['metrics'][0]['value']==0
    assert len(run['detail_tables']['전환점 결론의 추가 검산 지표'])==2


def test_current_record_renders_the_boundary_functions_and_actual_curve(switching):
    app=AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\nrender(st.session_state.saved)',default_timeout=90)
    app.session_state['saved']=switching
    app.run()
    assert not app.exception
    summary=next(item.proto.body for item in app.get('html') if 'cw-calculation-record' in item.proto.body)
    assert '10w + 4 = 8w + 5' in summary and '0.5배' in summary
    assert '21점' not in summary and '24점' not in summary
    next(button for button in app.button if button.label=='모형 설명 열기').click().run()
    assert not app.exception
    plot=next(node for node in app.get('plotly_chart') if node.key=='cw_model_current_comparison')
    spec=json.loads(plot.proto.spec)
    assert spec['layout']['shapes'][0]['x0']==.5
    assert any('def check' in node.value for node in app.code)


def test_real_workspace_panel_and_group_round_trip_preserves_the_requested_explanation(normal,monkeypatch):
    from clicomap.dashboard import conversation_workspace as workspace
    monkeypatch.setattr(workspace,'_settings',lambda:(None,False))
    app=AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=90)
    app.session_state['cw_state']=deepcopy(normal)
    app.session_state['cw_view']='결과'
    app.run()
    assert not app.exception
    panel=next(node for node in app.segmented_control if (node.key or '').startswith('response_weight_panel_'))
    panel.set_value('전환점').run()
    app.button(key='cw_nav_model').click().run()
    assert not app.exception
    group=next(node for node in app.selectbox if node.label=='계산 기록의 동일 시행 조건')
    group.set_value(1).run()
    assert not app.exception
    summary=next(item.proto.body for item in app.get('html') if 'cw-calculation-record' in item.proto.body)
    assert '0.5배' in summary and '10w + 4 = 8w + 5' in summary
    app.button(key='cw_nav_analysis').click().run()
    assert not app.exception
    restored=next(node for node in app.segmented_control if (node.key or '').startswith('response_weight_panel_'))
    assert restored.value=='전환점'
    group=next(node for node in app.selectbox if node.label=='같은 시행 조건')
    assert group.value==1
