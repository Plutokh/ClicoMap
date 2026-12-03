"""Dialogue, dispatch and reference boundaries for standby power scenarios."""

from math import isclose

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist, to_question
from clicomap.planning.documents import fingerprint
from clicomap.reporting import backup_power as report
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for
from clicomap.scenarios.backup_power import dispatch, ready_for_dispatch


INTRO = '제주 제주시입니다. 공공 건물 비상 발전기 일부를 태양광과 저장 장치로 대체합니다. '
ANNUAL = INTRO+'한 해 동안 시험 운전 때 발생하던 매연이 얼마나 줄지 계산하려면 어떤 입력을 주면 되나요?'
HOURS = '비상 발전은 최대 6시간 연속 운영해야 해요.'
POWER = ('정전 중 독립운전 가능. 필수 부하 30kW, 태양광 0kW. 배터리 용량 100kWh, 최대 방전 출력 40kW, '
         '정전 시작 충전율 80%, 최저 충전율 20%, 방전 효율 90%.')
FUEL = '기준 연간 시험운전 연료 120L/년, 대안 연간 시험운전 연료 30L/년, PM10 배출계수 3g/L.'
HYBRID = '경유 병행. 경유 발전기 전기 출력 35kW, 정전 중 사용 가능한 경유 60L, 발전 전력당 경유 사용량 0.30L/kWh.'
LOGS = '비상 운전 기록과 의무 점검 운전을 분리해서 검증할 수 있나요?'
REGIONS = [{'name':'제주특별자치도 제주시','code':'50110'}]


def ask(text,state=None,**kwargs):
    return respond(state,text,{'regions':REGIONS},today='2026-11-22',**kwargs)


def test_existing_user_journeys_have_trace_and_form_for_only_missing_conditions():
    a = ask(ANNUAL)
    assert a['pending_recheck']['keys']==['test_before','test_after']
    a = ask(HOURS,a)
    assert a['fields']['hours']==6 and a['pending_recheck']['keys']==['island']
    form = to_question(checklist(a,REGIONS),{'island':'정전 중 독립운전 가능'})
    island = ask(form,a)
    assert island['pending_recheck']['keys']==['load','pv']
    hybrid = ask(INTRO+'배터리가 모자란 날 경유 발전기를 쓰면 전량 교체 가정과 차이가 얼마나 나나요?')
    assert hybrid['fields']['hybrid'] and hybrid['fields']['intent']=='outage'
    log = ask(INTRO+LOGS)
    assert len(log['result']['tables']['시험운전과 비상운전 기록 대조'])==2
    assert log['result']['tables']['제주도 공공기관 보유 현황'][0]['설치 대수']==106
    actual = log['result']['tables']['참고 · 정부대전청사 피크 제어 운전'][-1]
    assert actual['운전 기록에서 계산한 L/kWh']==pytest.approx(900/3027,abs=.000001)
    assert 'burn' not in log['fields']
    both = ask(INTRO+'감축 효과와 정전 시 가용시간을 같이 볼 수 있게 해주세요.')
    assert both['fields']['intent']=='both'
    assert ask('선박에서 정박 중 경유 발전기를 배터리로 바꾸면 PM10이 얼마나 줄까요?')['route']!='backup_power'
    for state in (a,island,hybrid,log,both):
        assert all(build(validate_result(state['result'])))
        assert method_for(state['result'])=='backup_power'


def test_same_scenario_revises_power_without_rechanging_annual_emissions():
    a = ask(ANNUAL)
    for q in (HOURS,POWER,FUEL,HYBRID):
        a = ask(q,a)
    result = validate_result(a['result'])
    work = result['document']['work']
    assert work['annual']['kg']==pytest.approx(.27)
    assert work['pure']['continuous']==pytest.approx(1.8)
    assert work['pure']['unserved']==pytest.approx(126)
    assert work['hybrid']['continuous']==6
    assert work['hybrid']['fuel']==pytest.approx(37.8)
    assert work['hybrid']['emission_kg']==pytest.approx(.1134)
    columns = build(result)
    assert any('54 ÷ 30 ≈ 1.8 h' in row.expression for row in columns[1])
    assert '0.27 kg/년' in [row.expression for row in columns[2]]
    assert '54 ÷ 30' in exports(result)['html']
    revised = ask('최대 방전 출력은 20kW입니다.',a)
    work = revised['result']['document']['work']
    assert work['pure']['continuous']==0 and work['pure']['unserved']==126
    assert work['annual']['kg']==pytest.approx(.27)
    illegal_range = ask('배터리 최대 방전 출력 12kW~18kW로 바꿔줘.',revised)
    assert illegal_range['result']==revised['result'] and illegal_range['fields']==revised['fields']
    switched = ask('정전 중 독립운전 불가.',revised)
    work = switched['result']['document']['work']
    assert work['pure']['unserved']==180 and work['hybrid']['fuel']==pytest.approx(54)
    record = ask(LOGS,switched)
    assert record['fields']['intent']=='logs' and record['history']


def test_segments_conserve_energy_charge_limit_and_partial_supply_times():
    fields = dict(island=True,capacity=20,inverter=20,initial=0,floor=0,eta=90,charge_kw=10,charge_eta=90,hours=2,
                  profile=[dict(segment=1,hours=1,load=10,pv=25),dict(segment=2,hours=1,load=15,pv=0)])
    assert not ready_for_dispatch(fields)[0]
    pure = dispatch(fields)
    assert pure['rows'][0]['charge']==10 and pure['rows'][0]['storage']==9
    assert pure['rows'][0]['curtailed']==5
    assert pure['battery']==pytest.approx(8.1)
    assert pure['continuous']==pytest.approx(1+8.1/15)
    assert pure['unserved']==pytest.approx(6.9)
    hybrid = dispatch(dict(fields,generator=20,fuel=1.5,burn=.3),hybrid=True)
    assert hybrid['continuous']==pytest.approx(1+8.1/15+5/15)
    assert hybrid['unserved']==pytest.approx(1.9)
    for case in (pure,hybrid):
        assert isclose(case['demand'],sum(case[name] for name in ('solar','battery','diesel','unserved')))
    assert ready_for_dispatch(dict(fields,hours=3))[0]==('profile',)
    assert ready_for_dispatch(dict(fields,charge_kw=0))[0]==()
    pv_only = dispatch(dict(island=True,capacity=0,hours=2,load=10,pv=12))
    assert pv_only['continuous']==2 and pv_only['solar']==20


def test_public_factors_match_engine_boundary_and_are_optional_by_species():
    state = ask(ANNUAL)
    chosen = ask('기준 연간 시험운전 연료 120L/년, 대안 연간 시험운전 연료 30L/년. '
                 'PM10·NOx·SOx, 경유 엔진 정격 축출력 300hp, 후처리 없음. AP-42 공개 계수 적용.',state)
    doc = validate_result(chosen['result'])['document']
    small = doc['work']['factors']
    assert small['PM10']['g_per_l']==pytest.approx(5.0378,abs=.0001)
    assert small['NOx']['lb_mmbtu']==4.41 and small['SOx'] is None
    assert chosen['pending_recheck']['keys']==['sox_factor','sulfur_ppm','density','kr_diesel']
    assert 'PM10 D급' in ' '.join(chosen['result']['limitations'])
    with_sox = ask('SOx 배출계수 1g/L입니다.',chosen)
    assert with_sox['fields']['pollutant']=='PM10'
    assert with_sox['fields']['co_pollutants']==['NOx','SOx']
    assert with_sox['result']['tables']['물질별 직접 배출'][-1]['시험운전 감축(kg/년)']==pytest.approx(.09)
    large = ask('정격 축출력 700hp로 바꿔줘.',with_sox)
    factors = large['result']['document']['work']['factors']
    assert (factors['PM10']['grade'],factors['NOx']['grade'])==('E','B')
    assert factors['PM10']['lb_mmbtu']==.0573
    assert 'sox_factor' not in large['fields']
    reject = ask('후처리 설치했습니다.',large)
    assert reject['result']['document']['work']['factor'] is None
    assert not any('epa.gov' in row['url'] for row in reject['result']['document']['source_snapshot']['sources'])


def test_eea_fills_pm25_and_nmvoc_from_net_heat_and_preserves_a_site_override():
    first = ask(ANNUAL)
    setup = ('기준 연간 시험운전 연료 120L/년, 대안 연간 시험운전 연료 30L/년. '
             'PM2.5·PM10·NMVOC, 경유 엔진, 후처리 없음. EMEP/EEA 공개 계수 적용.')
    missing = ask(setup,first)
    assert missing['pending_recheck']['keys']==['thermal_kw','pm25_factor']
    calculated = ask('엔진 정격 열입력 0.5MW열입니다.',missing)
    result = validate_result(calculated['result'])
    work = result['document']['work']
    assert calculated['fields']['thermal_kw']==500
    assert work['annual']['kg']==pytest.approx(.09531)
    assert work['factors']['PM10']['g_per_l']==work['factors']['PM2.5']['g_per_l']==pytest.approx(1.059)
    assert work['factors']['NMVOC']['g_per_l']==pytest.approx(1.765)
    assert '응축성 입자 포함 여부' in ' '.join(result['limitations'])
    assert '30 × 35.3 ÷ 1,000 = 1.059 g/L' in [row.expression for row in build(result)[1]]
    assert '0.09531 kg/년' in [row.expression for row in build(result)[2]]
    statuses = {field.key: status for field,_,status in checklist(calculated,REGIONS)}
    assert statuses['pm25_factor']==statuses['nmvoc_factor']=='EMEP/EEA 대용값'
    revised = ask('PM2.5 현장 배출계수 0.8g/L입니다.',calculated)
    assert revised['result']['document']['work']['annual']['kg']==pytest.approx(.072)
    assert revised['fields']['co_pollutants']==['PM10','NMVOC']
    assert revised['result']['document']['work']['factor']['reference'] is False
    out_of_scope = ask('열입력 40kW열로 바꿔줘.',calculated)
    assert out_of_scope['result']['document']['work']['annual']['kg'] is None
    assert '적용 범위' in out_of_scope['clarification']['prompt']


def test_kr_diesel_sulfur_cap_requires_selection_and_accepts_measured_fuel():
    setup = ('기준 연간 시험운전 연료 120L/년, 대안 연간 시험운전 연료 30L/년. '
             'SO₂, 경유 엔진, 배기가스 후처리 없음.')
    missing = ask(setup,ask(ANNUAL))
    assert missing['result']['document']['work']['annual']['kg'] is None
    filled = ask(to_question(checklist(missing,REGIONS),{'kr_diesel':'국내 경유 기준 상한 적용'}),missing)
    result = validate_result(filled['result'])
    factor = result['document']['work']['factor']
    assert (factor['ppm'],factor['density'])==(10,.835)
    assert factor['ppm_cap'] and factor['density_cap']
    assert result['metrics'][0]['value']==pytest.approx(.001503)
    assert '10 × 0.835 × 2 ÷ 1,000 = 0.0167 g/L' in [row.expression for row in build(result)[1]]
    assert '품질기준 상한' in exports(result)['html']
    measured = ask('경유 황함량 4mg/kg, 경유 밀도 820kg/m³.',filled)
    factor = measured['result']['document']['work']['factor']
    assert not factor['ppm_cap'] and not factor['density_cap']
    assert measured['result']['metrics'][0]['value']==pytest.approx(.0005904)
    assert '사용자 연료 입력' in measured['result']['summary']
    ambiguous = ask('대안 경유 황함량만 2ppm으로 바꿔주세요.',measured)
    # A side-specific value is not silently applied to both years.
    assert ambiguous['result']==measured['result'] and '같은 연료' in ambiguous['clarification']['prompt']
    site_only = ask('현장 배출계수만 적용할게요.',measured)
    assert site_only['pending_recheck']['keys']==['sox_factor']
    assert site_only['result']['document']['work']['annual']['kg'] is None
    direct = ask('SO2 계수 0.04g/L입니다.',site_only)
    assert direct['result']['metrics'][0]['value']==pytest.approx(.0036)


def test_existing_saved_record_keeps_its_presentation_and_replays_numeric_values():
    state = ask(FUEL,ask(ANNUAL))
    frozen = report.build(**state['result']['adapter_request'],legacy=True)
    frozen['title'] = report.ARCHIVED_TITLE
    frozen['document']['method'] = report.ARCHIVED_METHOD
    frozen['document']['source_snapshot']['sources'][0] = report.ARCHIVED_LOG
    frozen['document']['work'].pop('hourly')
    frozen.pop('seal')
    frozen['seal'] = fingerprint(frozen)
    assert validate_result(frozen) is frozen
    assert '0.27 kg/년' in exports(frozen)['html']
    frozen['metrics'][0]['value'] = 0.9
    frozen.pop('seal')
    frozen['seal'] = fingerprint(frozen)
    with pytest.raises(ValueError,match='일치하지'):
        validate_result(frozen)


def test_live_adapter_rejection_holds_the_saved_calculation(monkeypatch):
    finished = ask(FUEL,ask(ANNUAL))
    def refuse(*_args,**_kwargs):
        raise provider.ProviderError('output_format')
    monkeypatch.setattr(provider,'request_json',refuse)
    held = ask('대안 연간 시험운전 연료 25L/년으로 바꿔주세요.',finished,use_llm=True,config=object())
    assert held['extraction']['interpreter']=='llm_rejected'
    assert held['result']==finished['result'] and held['fields']==finished['fields']


def test_daily_question_uses_paired_windows_and_never_generalizes_partial_coverage():
    state = ask('제주시에서 경유 발전기를 배터리로 대체하면 하루 어느 시간에 배출이 줄어요?')
    assert state['fields']['intent']=='hourly'
    assert state['pending_recheck']['keys']==['hourly']
    text = ('시간대 10:00~11:00: 기준 경유 18L, 대안 경유 4L. '
            '시간대 11:00~12:00: 기준 경유 20L, 대안 경유 20L. PM10 배출계수 3g/L.')
    filled = ask(to_question(checklist(state,REGIONS),{'hourly':text}),state)
    result = validate_result(filled['result'])
    hourly = result['document']['work']['hourly']
    assert (hourly['minutes'],hourly['litres'])==(120,14)
    assert hourly['kg']==pytest.approx(.042)
    assert '10:00~11:00' in result['summary'] and '하루 전체 순위에는 나머지' in result['summary']
    assert '(18 − 4) × 3 ÷ 1,000 ≈ 0.042 kg' in [row.expression for row in build(result)[1]]
    overlap = ask('시간대 10:30~11:30: 기준 경유 20L, 대안 경유 8L.',filled)
    assert overlap['result']==result and '겹치지 않는' in overlap['messages'][-1]['content']
    corrected = ask('시간대 10:00~11:00: 기준 경유 18L, 대안 경유 6L.',filled)
    assert corrected['result']['metrics'][0]['value']==pytest.approx(.036)


EVENTS = ('일지 2025-02-01 09:30–10:00 시험운전: 경유 4L, 발전량 12kWh. '
          '일지 2025-04-01 09:30–10:00 시험운전: 경유 6L, 발전량 18kWh. '
          '일지 2025-06-20 14:00–15:00 실제 정전: 경유 15L, 발전량 42kWh. '
          '일지 2025-07-20 15:00–16:00 목적 미확인: 경유 2L.')


def test_purpose_logs_keep_outages_and_unknown_events_out_of_test_totals():
    started=ask(INTRO+LOGS)
    assert started['pending_recheck']['keys']==['events']
    agenda=to_question(checklist(started,REGIONS),{'events':EVENTS})
    filled=ask(agenda,started)
    result=validate_result(filled['result'])
    log=result['document']['work']['log']
    rows=log['years']['2025']
    assert {'test','outage','unknown'}==rows.keys()
    assert rows['test']['fuel']==10 and rows['test']['burn']==pytest.approx(1/3)
    assert rows['outage']['fuel']==15 and rows['unknown']['fuel']==2
    assert 'burn' not in filled['fields'] and 'test_before' not in filled['fields']
    assert rows['test']['minutes']==60 and log['selected']=='2025'
    one,eq,output=report.summary_columns(result,build(result))
    assert [x.label for x in one]==[x.label for x in eq]==[x.label for x in output]
    assert eq[0].expression=='4 + 6 = 10 L'
    assert '원본 미대조' in exports(result)['html']
    error=ask('일지 2025-02-01 09:40–10:15 실제 정전: 경유 7L.',filled)
    assert error['result']==filled['result'] and '시각이 겹칩니다' in error['clarification']['prompt']
    changed=ask('일지 2025-07-20 15:00–16:00 기타 운전.',filled)
    assert changed['result']['document']['work']['log']['years']['2025']['other']['fuel']==2


def test_partial_metered_logs_can_be_completed_and_select_a_single_year():
    state=ask('일지 2025-02-01 09:30–10:00 시험운전: 경유 미기록, 발전량 12kWh.',ask(INTRO+LOGS))
    assert state['pending_recheck']['keys']==['events']
    assert not state['result']['metrics']
    corrected=ask('일지 2025-02-01 09:30–10:00 시험운전: 경유 4L.',state)
    log=corrected['result']['document']['work']['log']
    assert log['rows'][0]['generation']==12 and log['rows'][0]['fuel']==4
    extended=ask('일지 2026-03-20 12:00–13:00 시험운전: 경유 7L.',corrected)
    assert extended['pending_recheck']['keys']==['event_year'] and not extended['result']['metrics']
    only=ask(to_question(checklist(extended,REGIONS),{'event_year':2025}),extended)
    assert only['result']['metrics'][0]['value']==4 and len(only['result']['tables']['연도별 목적·연료·발전량'])==2
    clear=ask('일지 2025-02-01 09:30–10:00 시험운전: 경유 미기록.',only)
    assert 'fuel' not in clear['fields']['events'][0] and not clear['result']['metrics']


def test_annual_uses_log_only_after_explicit_completeness_confirmation():
    state=ask(EVENTS,ask(INTRO+LOGS))
    questioned=ask('2025년 시험운전 일지 전체를 기준 연간 시험운전에 써도 되나요?',state)
    assert questioned['result']==state['result'] and '있는지 먼저 확인' in questioned['clarification']['prompt']
    linked=ask('2025년 시험운전 일지 전체를 기준 연간 시험운전에 써주세요.',state)
    assert linked['pending_recheck']['keys']==['events','test_after']
    assert '목적 미확인 기록' in linked['clarification']['prompt']
    fixed=ask('일지 2025-07-20 15:00–16:00 기타 운전.',linked)
    annual=ask('대안 연간 시험운전 연료 3L/년, PM10 배출계수 3g/L.',fixed)
    validated=validate_result(annual['result'])
    derived=validated['document']['work']['annual']
    assert derived==dict(before=10,after=3,litres=7,kg=.021)
    assert 'test_before' not in annual['fields'] and annual['fields']['baseline_log_year']=='2025'
    assert any(row['value']==10 and '사용자가 전체 기록' in row['basis'] for row in validated['inputs'])
    updated=ask('기준 연간 시험운전 연료 12L/년을 적용해 주세요.',annual)
    assert 'baseline_log_year' not in updated['fields']
    assert updated['result']['document']['work']['annual']['before']==12


def test_compare_mentions_pure_as_an_option_and_keeps_diesel_enabled():
    state=ask(ANNUAL)
    for question in (HOURS,POWER,FUEL,HYBRID):
        state=ask(question,state)
    compared=ask('정전 때 태양광과 배터리만 쓸 때와 경유 발전기도 쓰는 안을 비교해줘.',state)
    assert compared['fields']['hybrid'] is True
    work=compared['result']['document']['work']
    assert work['annual']['kg']==pytest.approx(.27) and work['hybrid']['fuel']==pytest.approx(37.8)
    first=report.summary_columns(compared['result'],build(compared['result']))
    assert [row.label for row in first[0]]==[row.label for row in first[1]]==[row.label for row in first[2]]
    assert [row.expression for row in first[2]]==['0.27 kg/년','1.8 시간','6 시간','37.8 L']
    pure=ask('경유 병행은 제외하고 정전만 볼게요.',compared)
    assert pure['fields']['hybrid'] is False and pure['result']['document']['work']['hybrid'] is None
