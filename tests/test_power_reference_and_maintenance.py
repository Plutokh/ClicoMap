import json

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for


REGIONS = [{'name':'인천광역시 옹진군','code':'28720'}, {'name':'충청남도 태안군','code':'44825'},
           {'name':'경기도 평택시','code':'41220'}, {'name':'전북특별자치도 군산시','code':'52130'}]
WEST = '태안화력 1호기 2025년 6월의 굴뚝 배출 실적에서 NOx를 발전량당으로 알려줘.'
PLAN = '인천 옹진군 영흥발전소 2027년 예방정비에서 두 대안의 NOx를 월별로 비교해줘.'
EVENTS = ('대안 A 1호기 2027-03-30부터 4일 정지, 정상 배출 100kg/일, 재가동 2일, 재가동 추가 배출 15kg/일. '
          '대안 B 1호기 2027-12-01부터 4일 정지, 정상 배출 120kg/일, 재가동 2일, 재가동 추가 배출 30kg/일.')


def ask(q,old=None,**options):
    return respond(old,q,{'regions':REGIONS},today='2026-11-22',**options)


def metrics(state):
    return {row['label']:row['value'] for row in state['result']['metrics']}


def test_western_generation_matches_the_same_unit_and_missing_emissions_are_preserved():
    state = ask(WEST)
    result = state['result']
    assert metrics(state)['2025년 6월 NOx 배출 원단위']==pytest.approx(36300*1000/274159)
    assert build(result)[1][0].expression=='36,300 × 1,000 ÷ 274,159 ≈ 132.404918 kg/GWh'
    assert method_for(result)=='western_stack_history'
    assert validate_result(json.loads(exports(result)['json']))==result
    blank = ask('6호기로 바꿔줘.',state)
    assert metrics(blank)=={'2025년 6월 발전량':15284}
    assert 'NOx 0/1행' in build(blank['result'])[0][1].expression
    whole = ask('전체 호기로 다시 봐줘.',blank)
    assert metrics(whole)=={'2025년 6월 발전량':2167253,'2025년 6월 NOx 공표분':250600}
    assert 'NOx 9/11행' in build(whole['result'])[0][1].expression
    assert not any(r['NOx_kg']==0 for r in whole['result']['tables']['공표 호기·월 원장'] if r['호기'] in ('5호기','6호기'))


def test_western_aggregation_requires_coverage_for_comparisons_and_assumed_reductions():
    full = ask('태안화력 1호기 2024년 6월과 2025년 6월 굴뚝 배출 실적의 NOx를 비교해줘.')
    assert metrics(full)['NOx 실적 차이']==25100
    missing = ask('6호기로 바꿔줘.',full)
    assert 'NOx 실적 차이' not in metrics(missing)
    scope = ask('태안화력 2025년 굴뚝 배출 실적 기준으로 NOx 감축률 10%를 적용해줘.')
    assert not any('시나리오' in label for label in metrics(scope))
    assert 'NOx 52/132행' in scope['result']['summary']
    plant = ask('평택발전본부 2025년 6월 굴뚝 배출 실적을 알려줘.')
    assert plant['pending_recheck']['keys']==['history_unit']
    choice = to_question(checklist(plant,REGIONS),{'history_unit':'복합 2CC'})
    assert metrics(ask(choice,plant))=={'2025년 6월 발전량':383310,'2025년 6월 NOx':18100}


@pytest.mark.parametrize('question,expected_formula,extra_result',[
    ('삼척빛드림본부 2024년과 2025년 굴뚝 배출 실적에서 총먼지·NOx·SOx를 발전량당으로 비교해줘.',
     '45,785 ÷ 3,988', 'SOx 실적 차이'),
    ('태안화력 3호기 2025년 5월과 2025년 6월 굴뚝 배출 실적에서 총먼지·NOx·SOx를 발전량당으로 비교해줘.',
     '46,300 × 1,000 ÷ 288,715', '2025년 6월 발전량'),
])
def test_published_rate_summary_pairs_each_value_with_its_formula_and_keeps_full_ledger(question,expected_formula,extra_result):
    state = ask(question)
    result = state['result']
    assert {row.label for row in build(result)[2]}=={row['label'] for row in result['metrics']}
    saved = json.dumps(result,ensure_ascii=False,sort_keys=True)
    app = AppTest.from_string('import streamlit as st\nfrom clicomap.dashboard.model_implementation import render\n'
                              'render(st.session_state["draft"], archived=st.session_state["archived"])', default_timeout=30)
    app.session_state['draft'] = state
    app.session_state['archived'] = False
    app.run()
    assert not app.exception
    preview = next(item.proto.body for item in app.get('html') if 'cw-calculation-record' in item.proto.body)
    assert 'data-aligned' in preview and expected_formula in preview
    for species in ('총먼지','NOx','SOx'):
        assert preview.count(f'{species} 배출 원단위')==3
    if '삼척' in question:
        assert '2025년 · 배출 질량에 사유 미확인 0 1행 포함' in preview
        assert '2025년 · 산정 보류' in preview and preview.count('산정 보류')==1
    assert extra_result not in preview
    next(button for button in app.button if button.label=='모형 설명 열기').click().run()
    assert not app.exception
    assert any('cw-calculation-record' in item.proto.body and extra_result in item.proto.body
               for item in app.get('html'))
    app.session_state['archived'] = True
    app.run()
    assert not app.exception and app.selectbox[0].value=='열어 본 과거 계산 기록'
    assert json.dumps(app.session_state['draft']['result'],ensure_ascii=False,sort_keys=True)==saved


def test_maintenance_splits_month_boundary_and_updates_the_exact_unit():
    state = ask(EVENTS,ask(PLAN))
    assert list(metrics(state).values())==[370,420,50]
    month = state['result']['tables']['월별 굴뚝 배출 변화']
    assert [(r['월'],r['정지_회피_kg'],r['재가동_추가_kg']) for r in month]==[
        ('2027-03',200,0),('2027-04',200,30),('2027-12',480,60)]
    assert method_for(state['result'])=='power_maintenance'
    assert '4 × 100 − 2 × 15 = 370 kg' in build(state['result'])[1][-1].expression
    revised = ask('대안 B 1호기 재가동 추가 배출 45kg/일로 바꿔줘.',state)
    assert list(metrics(revised).values())==[370,390,20]
    assert validate_result(json.loads(exports(revised['result'])['json']))==revised['result']
    conflict = ask('대안 A 1호기 2027-04-01부터 2일 정지, 정상 배출 75kg/일, 재가동 0일.',revised)
    assert '날짜가 겹칩니다' in conflict['clarification']['prompt']
    assert conflict['result']==revised['result']
    changed = ask('SOx로 바꿔줘.',revised)
    assert not metrics(changed) and '정상 배출' in changed['clarification']['prompt']


def test_maintenance_historical_rows_confirm_coverage_without_actual_startup_mass():
    original = ask(PLAN)
    partial = ask('대안 A 1호기 2027-03-30부터 4일 정지.',original)
    assert not metrics(partial)
    assert '정상 배출' in partial['clarification']['prompt'] and '정지 시작일' not in partial['clarification']['prompt']
    known = ask('실제 정비 일지는 없고 발전량만 있습니다.',original)
    assert not metrics(known) and '발전량만으로' in known['clarification']['prompt']
    reference = ask('이미 공개된 발전량과 굴뚝 시간별 자료가 정비일을 실제로 뒷받침하나요?',known)
    assert list(metrics(reference).values())==[744,100,31]
    assert all(row['unit']!='kg' for row in reference['result']['metrics'])
    assert '2027년 일정은 해당 연도의 자료' in reference['result']['summary']
    assert '744 ÷ 744 × 100 = 100 %' in build(reference['result'])[1][1].expression


def test_switching_between_maintenance_and_public_history_keeps_only_the_new_scope():
    maintenance = ask(EVENTS,ask(PLAN))
    site = ask(WEST.replace('태안화력 1호기','태안 1호기'),maintenance)
    assert site['fields']['facility']=='taean' and 'maintenance_events' not in site['fields']
    assert len(metrics(site))==3
    maintenance_again = ask('영흥발전소 정비를 평가해줘.',site)
    assert maintenance_again['fields']['intent']=='power_maintenance' and 'history_unit' not in maintenance_again['fields']
    assert maintenance_again['pending_recheck']['keys']==['maintenance_event']


def test_observations_and_generation_only_requests_keep_the_requested_measure():
    ambient = ask('인천 옹진군에서 영흥발전소 정비기간 관측과 다른 날 농도를 비교해 보려고 해요.')
    assert not metrics(ambient)
    assert '관측소 이름' in ambient['clarification']['prompt']
    assert '굴뚝' not in build(ambient['result'])[1][0].expression
    scope = ask('발전량만 보여줘.',ask(WEST))
    assert metrics(scope)=={'2025년 6월 발전량':274159}
    assert 'NOx' not in scope['result']['summary'] and '274,159MWh' in scope['result']['summary']
    after = ask('NOx를 발전량당으로 나눠줘.',scope)
    assert metrics(after)['2025년 6월 NOx 배출 원단위']==pytest.approx(36300*1000/274159)
