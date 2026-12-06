from copy import deepcopy

import pytest
from streamlit.testing.v1 import AppTest

from clicomap.dashboard import conversation_workspace as ui
from clicomap.dashboard.conversation_history import HistoryStore,new_id
from clicomap.data_access.voc import load_voc
from clicomap.assistant.shore_intake import CONFIRM
from shore_conversation_support import QUESTION,resources


@pytest.fixture
def app(monkeypatch,tmp_path):
    r=resources();r['voc']=load_voc();owner=new_id()
    monkeypatch.setattr(ui,'_settings',lambda:(None,False))
    monkeypatch.setattr(ui,'_resources',lambda:(r,[]))
    monkeypatch.setattr(ui,'browser_profile',lambda:dict(id=owner,persistent=True))
    monkeypatch.setattr(ui,'HistoryStore',lambda *a:HistoryStore(tmp_path/'history.sqlite3'))
    return AppTest.from_string('from clicomap.dashboard.conversation_workspace import render\nrender()',default_timeout=45).run()


def send(a,text):
    a.chat_input(key='cw_message').set_value(text).run()
    assert not a.exception


def test_named_season_and_energy_basis_show_actual_values_in_current_record(app,monkeypatch):
    values,notes = ui._resources()
    regions = [{'code':'46110','name':'전라남도 목포시'}]
    monkeypatch.setattr(ui,'_resources',lambda:({**values,'regions':regions},notes))
    send(app,'전남 목포시 항만의 제빙과 하역 전력에서 디젤 장비 교체와 전력 보강을 비교해줘.')
    send(app,'시작은 11월, 끝은 다음 해 2월로 바꿔줘.')
    send(app,'성수기 월 얼음 생산량 100톤/월, 성수기 월 제빙 외 전력량 2,000kWh/월, 제빙 단일 원단위 55kWh/톤, 비수기 월 공통 전력량 2,000kWh/월.')
    result = app.session_state['cw_state']['result']
    assert any(metric['value']==46_000 for metric in result['metrics'])
    app.button(key='cw_nav_model').click().run()
    assert not app.exception
    record = next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    assert 'data-aligned' in record and '11월, 12월, 1월, 2월' in record
    assert '100 × 55 + 2,000 = 7,500 kWh/월' in record
    assert '4 × 7,500 + 8 × 2,000 = 46,000 kWh' in record


def test_vehicle_followup_shows_cross_year_season_and_daily_cost_side_by_side(app,monkeypatch):
    import pandas as pd

    values,notes = ui._resources()
    inputs = {**values,'regions':[{'code':'11680','name':'서울특별시 강남구'}],
              'capss':pd.DataFrame([dict(sgg_code='11680',year=2023,sector='도로이동오염원',nox_tpy=365.0)])}
    for key in ('capss_detail','capss_vs'):
        inputs.pop(key,None)
    monkeypatch.setattr(ui,'_resources',lambda:(inputs,notes))
    send(app,'서울 강남구에서 차량 제한을 2027년 1월 11일부터 2월 15일까지 평일에만 하면 시행일수가 며칠이에요? 제외일은 2027-01-13.')
    send(app,'그 일정으로 NOx 순감축률 20%, 초기비 700만원, 일 운영비 10만원, 일 절감액 2만원으로 계산해줘.')
    send(app,'시작은 2027-11-01, 끝은 다음 해 2월 29일, 제외일은 없애고 일 운영비는 25만원으로 바꿔줘.')
    result = app.session_state['cw_state']['result']
    assert result['document']['request']['days']==121
    app.button(key='cw_nav_model').click().run()
    assert not app.exception
    record = next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    assert 'data-aligned' in record and '실제 시행 87일' in record
    assert '365 × (45/365 + 42/366) × 20 ÷ 100' in record
    assert '700 + 87 × (25 − 2)' in record and '2,701 만원' in record


def test_start_guide_drafts_an_editable_example_and_leads_to_the_calculation(app):
    from clicomap.dashboard.policy_workbench import GUIDE_EXAMPLE, PRACTICE_QUESTION

    app.button(key='cw_run_practice').click().run()
    assert not app.exception and not app.session_state['cw_state']['messages']
    assert app.session_state['cw_example_draft']==PRACTICE_QUESTION
    send(app,GUIDE_EXAMPLE)
    assert app.session_state['cw_view']=='대화'
    assert any('공기방출량도 비교하려면' in node.value for node in app.markdown)
    send(app,'양쪽 공기배출분율 80%로 계산해줘.')
    result=app.session_state['cw_state']['result']['document']['result']
    assert result['conditional_air_voc_change_kg']==208
    send(app,'대안 사용량을 1,500L로 바꿔줘.')
    result=app.session_state['cw_state']['result']['document']['result']
    assert result['conditional_air_voc_change_kg']==160


def test_cargo_workload_shows_meter_bill_and_net_proof_in_current_record(app,monkeypatch):
    values, notes = ui._resources()
    monkeypatch.setattr(ui,'_resources',lambda:({**values,'regions':[{'code':'52130','name':'전북특별자치도 군산시'}]},notes))
    send(app,'전북 군산시입니다. 야드트랙터 22대와 컨테이너 지게차 16대가 야간 교대로 운행합니다. '
             '야간 하역 물량이 30% 줄면 전동화 효과와 전기료를 어떻게 다시 봐야 하나요?')
    send(app,'NOx 기준, 대상 지게차 연간 연료 12,000L/년, 지게차 NOx 연료 배출계수 10g/L.')
    send(app,'하역량 감소 후 대상 지게차 충전기 계량은 연 8.4MWh예요.')
    send(app,'10%입니다.')
    send(app,'전기료를 200원/kWh로 바꿔줘.')
    send(app,'소비단 전력 NOx 배출계수 1.5kg/MWh로 적용하고 순NOx를 보여줘.')
    assert app.session_state['cw_view']=='결과'
    assert [metric.value for metric in app.metric]==['8,400 kWh/년','1,680,000 원/년','95.4 kg/년']
    app.button(key='cw_nav_model').click().run()
    assert not app.exception
    model = next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    assert all(notice in model for notice in ('8,400 kWh/년 · 사용자 제공','8,400 × 200 = 1,680,000 원/년',
                                              '108 − 8,400 × 1.5 ÷ 1,000 = 95.4 kg/년','분석 화면 결과'))


def test_shipyard_wind_result_and_current_record_show_the_two_work_shares(app,monkeypatch):
    from test_shipyard_dust import FATE, OPEN, PAUSE_SHARE, REGIONS, WIND, WIND_FACTORS

    values, notes = ui._resources()
    monkeypatch.setattr(ui,'_resources',lambda:({**values,'regions':REGIONS},notes))
    for question in (OPEN,'직접 PM10을 볼게요.',FATE,WIND,PAUSE_SHARE,WIND_FACTORS):
        send(app,question)

    assert app.session_state['cw_view']=='결과'
    assert [metric.value for metric in app.metric]==['100 kg/년','550 kg/년','95 톤/년']
    app.button(key='cw_nav_model').click().run()
    assert not app.exception
    record = next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    assert 'data-aligned' in record
    assert all(value in record for value in ('100 × 20% = 20 톤/년','20 × 75% = 15 톤/년',
                                              '20 × 8 − 15 × 4 = 100 kg/년','95 톤/년','분석 화면 결과'))


def test_stockpile_wet_schedule_with_new_effect_shows_both_formulas_in_current_record(app,monkeypatch):
    values, notes = ui._resources()
    monkeypatch.setattr(ui,'_resources',lambda:({**values,'regions':[{'code':'47111','name':'경상북도 포항시 남구'}]},notes))
    send(app,'포항시 남구 항만의 고철 야적장에서 덮개와 살수를 3년간 비교해줘.')
    send(app,'덮개 초기비 500만원, 덮개 연간 운영비 200만원/년, 살수 초기비 200만원, 살수 연간 고정비 100만원/년. '
             '건조기 연간 살수 횟수 100회/년, 다우기 연간 살수 횟수 40회/년. 회당 살수량 2m³/회, 회당 차량·인력비 5만원/회. '
             '용수 단가 737원/m³, 살수량 중 배수처리 비율 25%, 배수처리 단가 490원/m³.')
    send(app,'건조기 기준 직접 PM10 300kg/년, 다우기 기준 직접 PM10 100kg/년. 덮는 부분의 기준 배출 비중 80%, '
             '덮은 부분의 PM10 저감률 90%, 건조기 살수 PM10 저감률 50%, 다우기 살수 PM10 저감률 40%.')
    send(app,'다우기에는 살수를 40회에서 24회로 줄이면요?')
    assert app.session_state['cw_state']['pending_recheck']['keys']==['reduced_effect']
    send(app,'새 일정의 다우기 PM10 저감률은 30%로 봐줘.')
    assert [metric.value for metric in app.metric]==['2,482,512 원','30 kg','24 회/년']
    app.button(key='cw_nav_model').click().run()
    assert not app.exception
    record = next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    assert 'data-aligned' in record
    assert all(value in record for value in ('3 × (40 − 24) × 51,719 = 2,482,512 원',
                                              '3 × 100 × (40% − 30%) = 30 kg','분석 화면 결과'))


def test_port_truck_load_forecast_and_diversion_share_the_first_record(app,monkeypatch):
    values, notes = ui._resources()
    monkeypatch.setattr(ui,'_resources',lambda:({**values,'regions':[{'code':'48129','name':'경상남도 창원시 진해구'}]},notes))
    send(app,'창원시 진해구의 항만 화물차는 부두 밖 도로에 줄을 섭니다. 예약제에서 대기 시간이 35분에서 18분으로 줄고 물동량은 10% 늘면 순감축이 남나요?')
    send(app,'차량 한 대당 적재량은 20% 늘어요. 기준 방문 건수 1,200건.')
    send(app,'기준은 대기시간 중 60%만 공회전하고 예약 후에는 대기 중 30%만 공회전해요. NOx 공회전 배출계수 120g/시간.')
    send(app,'다른 부두 전환 건수 100건, 전환 차량당 도착 부두 공회전 12분, 전환 차량당 추가 도로거리 4km, '
             '도로 주행 배출계수 1.5g/km, 잔류 차량당 인근 도로 추가 공회전 2분.')
    assert app.metric[0].label=='예약안 순감축' and app.metric[0].value=='32.6 kg'
    app.button(key='cw_nav_model').click().run()
    assert not app.exception
    record = next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    assert 'data-aligned' in record
    assert all(value in record for value in ('39.6 − 7 = 32.6 kg','110% ÷ 120%','물동량 10% 변화 · 방문당 적재량 20% 변화'))


def test_shore_cost_then_target_purpose_switch_exports_and_frozen_history(app):
    send(app,QUESTION.replace('연료1500원/L','연료0원/L'))
    next(b for b in app.button if b.label==CONFIRM).click().run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    assert app.tabs[0].label=='운전 에너지비'
    assert any('비 증가' in c.value for c in app.caption)
    assert app.get('plotly_chart') and len(app.get('download_button'))==3
    old=deepcopy(app.session_state['cw_state']['result'])
    send(app,'NOx도 증가하면 안 돼. 소비단 전력 NOx계수0.02kg/kWh')
    assert app.tabs[0].label=='NOx 목표 판정'
    assert any(m.label=='NOx 순대체량' for m in app.metric)
    assert any('목표 미충족' in c.value for c in app.caption)
    assert app.session_state['cw_state']['history'][-1]['result']==old
    app.button(key='cw_to_conditions').click().run()
    assert not app.exception and app.session_state['cw_view']=='조건·근거'


def test_voc_keeps_partial_status_and_independent_usage_followup(app):
    send(app,'VOC 용제 기준 사용량1000L 대안 사용량1200L 기존 함유량500g/L 대안 함유량200g/L')
    assert app.session_state['cw_view']=='대화'
    app.button(key='cw_show_result').click().run()
    assert any(m.value=='공기배출분율 필요' for m in app.metric)
    app.button(key='cw_result_details').click().run()
    details = next(node for node in app.main if node.key=='cw_result_detail_content')
    assert details.get('tab')[0].label=='물질수지'
    app.radio(key='cw_result_detail_tab').set_value('저장').run()
    assert len(app.get('download_button'))==3
    send(app,'양쪽 공기배출분율80%')
    assert app.session_state['cw_state']['result']['document']['result']['conditional_air_voc_change_kg']==208
    send(app,'대안 사용량1500L로 바꿔줘')
    assert app.session_state['cw_state']['result']['document']['result']['conditional_air_voc_change_kg']==160
    send(app,'VOC 최소200kg 감축')
    assert app.session_state['cw_view']=='대화'
    app.button(key='cw_show_result').click().run()
    assert app.button(key='cw_to_chat')
    app.button(key='cw_result_details').click().run()
    details = next(node for node in app.main if node.key=='cw_result_detail_content')
    assert details.get('tab')[0].label=='VOC 목표 판정' and any('목표 미충족' in c.value for c in app.caption)


def test_vapor_recovery_confirms_assumption_and_matches_model_record(app):
    from clicomap.planning.vapor_recovery import PROPORTIONAL

    send(app, '탱크 증기회수설비가 연간 40일만 고장 난다면 VOC 방출량이 어떻게 달라져요?')
    send(app, '연간 평가일수 365일, 정상일 회수 전 VOC 발생량 100kg/일, 정상일 전체 회수율 90%, 고장일 전체 회수율 0%.')
    send(app, '고장일에는 생산량도 평소의 절반이에요.')
    assert [metric.label for metric in app.metric]==['전 기간 정상 가정 VOC 방출량']
    next(button for button in app.button if button.label==PROPORTIONAL).click().run()
    assert not app.exception
    assert any(metric.label=='고장 포함 − 정상 가정' and metric.value=='1,600 kg/년' for metric in app.metric)
    app.button(key='cw_nav_model').click().run()
    assert not app.exception
    record = next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    assert all(value in record for value in ('생산량 비례 가정','5,250 − 3,650 = 1,600 kg/년','1,800 kg/년','-200 kg/년'))


def test_industrial_capture_result_replays_provenance_and_three_options(app):
    from clicomap.planning.industrial_capture import SAME

    send(app,'제철소에서 후드만 교체하는 경우와 집진기까지 동시에 바꾸는 경우를 비교해줘.')
    send(app,'80%는 현장 실측값이 아니라 설계값이에요.')
    next(button for button in app.button if button.label=='기준 후드 포집률').click().run()
    assert not app.exception
    send(app,'PM10, 기준 방지 전 먼지 발생량 1톤/년, 개선 후드 포집률 92%, 기존 집진기 제거율 80%, 개선 집진기 제거율 95%.')
    next(button for button in app.button if button.label==SAME).click().run()
    assert not app.exception
    assert [metric.value for metric in app.metric]==['360 kg/년','264 kg/년','126 kg/년']
    app.button(key='cw_nav_model').click().run()
    assert not app.exception
    record = next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    assert all(value in record for value in ('80% (설계값)','92% × (1 − 95%) = 126 kg/년','분석 화면 결과'))


@pytest.mark.parametrize('question,inputs,proof',[
    ('도금단지 공동 정비에서 점검표가 있는 날의 측정만 고르면 편향이 생기나요?',
     ('NOx 점검표 있는 가동 업체·일 100곳·일, 점검표 없는 가동 업체·일 300곳·일. '
      '점검표 있는 날 평균 배출량 0.6kg/곳·일, 점검표 없는 날 평균 배출량 1.2kg/곳·일.',
      '같은 업체의 같은 기간이고 날짜 중복이 없어요.'),
     ('1.05 kg/곳·일','0.6 − 1.05 = -0.45 kg/곳·일')),
    ('도금단지 공동 정비에서 소규모 업체가 지원에서 밀리지 않는 최소 보장액을 두고 싶어요.',
     ('적격 소규모 업체 수 10곳, 지원 가능 공공예산 4,500만원, 소규모 업체당 최소 보장액 500만원/곳. '
      '정비비 한도는 업체당 600만원입니다.',),
     ('10 × 5,000,000 = 50,000,000 원','9 곳')),
])
def test_maintenance_sampling_and_access_show_applied_equations(app,question,inputs,proof):
    send(app,question)
    for text in inputs:
        send(app,text)
    assert app.session_state['cw_view']=='결과'
    app.button(key='cw_nav_model').click().run()
    assert not app.exception
    record = next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    assert all(value in record for value in proof)


def test_coating_reference_choices_stay_visible_until_required_selections_are_done(app):
    from clicomap.planning.coating_references import DESTRUCTION, RELEASE

    send(app,'자동차 도장 공장에 수성도료와 폐가스 산화장치를 같이 도입하면 VOC가 얼마나 줄어요?')
    send(app,'기존 도료 연간 사용량 3000L, 기존 도료 함유량 500g/L, 기존 도료 공기배출분율 80%. '
         '전환 도료 연간 사용량 2000L, 전환 도료 함량 375g/L. 기존 방지장치 없음. 포집률 60%, 생산 중 가동률 100%.')
    send(app,'빠진 조건에 공개 참고값을 쓸 수 있나요?')
    assert app.session_state['cw_view']=='대화'
    next(button for button in app.button if button.label==RELEASE.command).click().run()
    assert not app.exception and app.session_state['cw_view']=='대화'
    next(button for button in app.button if button.label==DESTRUCTION.command).click().run()
    assert not app.exception and app.session_state['cw_view']=='결과'
    app.button(key='cw_nav_model').click().run()
    record=next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    assert all(value in record for value in ('AP-42 참고값','EPA 설계 참고값','309 kg/첫해'))


def test_exhaust_shows_pending_input_next_to_partial_analysis_and_replays_result(app):
    send(app,'계사 순농도를 30% 낮추면 배출 총량이 얼마나 바뀌나요?')
    assert app.session_state['cw_view']=='결과'
    assert sum('환기량은 기준의 몇 배인가요' in row.value for row in app.caption)==1
    next(field for field in app.number_input if field.label=='환기량(배)').set_value(1.5)
    next(button for button in app.button if button.label=='입력값 적용').click().run()
    assert not app.exception and app.session_state['cw_state']['pending_recheck']['keys']==['duration_ratio']
    send(app,'기준의 80%요')
    app.button(key='cw_nav_model').click().run()
    assert not app.exception
    record=next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    assert all(value in record for value in ('기준의 150%','0.7 × 1.5 × 0.8 × 100','기준의 84%'))


def test_industrial_load_analysis_keeps_the_next_input_and_calculation_visible(app):
    send(app,'공장 가동률이 60%에서 90%로 오르면 방지시설 효과가 유지되나요?')
    assert app.session_state['cw_view']=='결과'
    assert sum('어떤 물질의 효과' in row.value for row in app.caption)==1
    send(app,'PM10, 기준 제거율 80%입니다.')
    next(field for field in app.number_input if field.label=='변경 제거율(%)').set_value(85.)
    next(button for button in app.button if button.label=='입력값 적용').click().run()
    assert not app.exception and app.session_state['cw_state']['pending_recheck']['keys']==['same_period']
    send(app,'같은 기간입니다. 무처리 배출량은 가동률에 비례한다고 가정합니다.')
    app.button(key='cw_nav_model').click().run()
    assert not app.exception
    record=next(node.proto.body for node in app.get('html') if 'cw-calculation-record' in node.proto.body)
    assert all(value in record for value in ('80% → 85%','1.5 × (100 − 85)', '1.125배'))
