from html import unescape
import json

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports, respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist
from clicomap.planning.school_idling import FLEET_BASIS, HISTORY, MATCHED, SOURCES, WAGE_CHOICES
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for
from clicomap.reporting.school_idling import summary_columns


INTRO = '대전 서구입니다. 학교 앞 불법 주정차와 공회전을 줄이는 단속을 검토합니다. '
PLAN = INTRO+'등교시간 집중 단속과 하루 종일 계도 중 비용 대비 효과를 비교해주세요.'
ONE_TEAM = '단속 인력이 한 팀뿐입니다.'
HA = '팀당 하루 근무 가능 시간 6시간.'
HOURS = '등교 집중안 하루 배치시간 2시간, 종일 계도안 하루 배치시간 8시간, 시행일수 10일.'
COST = '공통 준비비 10만원, 팀당 시간당 비용 3만원.'
SAVED = '등교 집중안 하루 공회전 감소 90분.'
EXTEND = '팀당 하루 근무 가능 시간을 8시간으로 바꿔줘.'
SAVED_OTHER = '종일 계도안 하루 공회전 감소 120분.'
FLEET = INTRO+'전기차 비중이 35%로 늘면 내연기관 공회전 효과가 얼마나 줄어요?'
EV_BASE = '기준 전기차 비중은 10%.'
VEHICLES = '시행 전 관찰 차량 100대, 시행 후 관찰 차량 200대. 시행 전 실제 공회전 300분, 시행 후 실제 공회전 200분.'
ABSOLUTE = '하루 통행대수 200대, 내연기관 차량당 공회전 감소 2분, 내연기관 공회전 NOx 계수 6g/시간.'
OBSERVE = INTRO+'단속 건수와 실제 공회전 시간이 줄었는지 어떻게 대조하나요?'
READINGS = '시행 전 단속 건수 30건, 시행 후 단속 건수 40건. '+VEHICLES
SAFETY = INTRO+'안전 성과와 대기 효과를 같은 지표로 합치지 않고 보여주세요.'
CROSSINGS = ('시행 전 어린이 횡단 100회, 시행 후 어린이 횡단 200회, 시행 전 횡단 방해 20건, 시행 후 횡단 방해 10건. '
             +VEHICLES+' 내연기관 공회전 NOx 계수 6g/시간.')
REGIONS = [{'code':'30170','name':'대전광역시 서구'}, {'code':'30200','name':'대전광역시 유성구'}]


def ask(*texts,state=None,**options):
    for text in texts:
        state = respond(state,text,{'regions':REGIONS},today='2026-11-22',**options)
        assert state['route']=='school_idling'
    return state


def work(state):
    return validate_result(state['result'])['document']['work']


def values(state):
    return {row['key']:row['value'] for row in work(state)['rows']}


def test_one_team_limits_each_alternative_and_accepts_scoped_cost_followup():
    init = ask(PLAN,ONE_TEAM)
    assert init['fields']['crew_cap']==1 and init['pending_recheck']['keys']==['staff_hours']
    limited = ask(HA,HOURS,COST,SAVED,state=init)
    plans = work(limited)['plans']
    assert plans['rush']['fit'] and plans['rush']['effort']==20
    assert plans['rush']['unit_cost']==pytest.approx(700_000/15)
    assert plans['all_day']['fit'] is False and plans['all_day']['cost']==2_500_000
    assert 'unit_cost' not in plans['all_day']
    assert '종일 계도안 인력 제약 초과' in limited['result']['summary']
    result = limited['result']
    assert any(spec.key=='all_day_teams' and value==1 and basis.startswith('가정')
               for spec,value,basis in checklist(limited,REGIONS))
    assert method_for(result)=='school_idling'
    _,steps,outputs = summary_columns(result,build(result))
    assert '100,000 + 20 × 30,000 = 700,000 원' in [r.expression for r in steps]
    assert '46,666.67 원/대·시간' in [r.expression for r in outputs]
    assert validate_result(json.loads(exports(result)['json']))==result
    extended = ask(EXTEND,SAVED_OTHER,state=limited)
    assert work(extended)['plans']['all_day']['fit'] is True
    assert work(extended)['plans']['all_day']['unit_cost']==125000
    assert '등교 집중안의 공회전 감소시간당 비용이 더 낮습니다' in extended['result']['summary']
    edited = ask('팀당 시간당 비용만 20% 낮춰줘.',state=extended)
    assert edited['fields']=={**extended['fields'],'hourly_cost':24000}
    assert work(edited)['plans']['rush']['cost']==580000
    assert work(edited)['plans']['all_day']['cost']==2020000


def test_electric_share_needs_baseline_and_same_activity_before_calculation():
    initial = ask(FLEET)
    assert initial['fields']['new_ev']==35 and list(initial['pending_recheck']['keys'])==['base_ev']
    assert values(initial)=={}
    pending = ask(EV_BASE,state=initial)
    assert pending['pending_recheck']['keys']==['fleet_basis']
    checked = ask(FLEET_BASIS,ABSOLUTE,state=pending)
    actual = values(checked)
    assert actual['relative']==pytest.approx(100*25/90)
    assert actual['before_idle']==6 and actual['after_idle']==pytest.approx(13/3)
    assert actual['before_nox']==36 and actual['after_nox']==26
    zero_base = ask('기준 전기차 비중 100%.',state=checked)
    assert 'relative' not in values(zero_base) and '정의되지 않습니다' in zero_base['result']['summary']


def test_parked_reports_and_observed_idling_have_independent_denominators():
    pending = ask(OBSERVE,READINGS)
    assert values(pending)=={} and pending['pending_recheck']['keys']==['matched']
    confirmed = ask(MATCHED,state=pending)
    assert values(confirmed)==pytest.approx({'tickets':-10,'idle':-200})
    assert '30건 → 40건' in confirmed['result']['summary']
    assert '100 × (200 ÷ 200 − 300 ÷ 100) = -200 분/100대' in [r.expression for r in build(confirmed['result'])[1]]
    changed = ask('시행 후 실제 공회전 100분.',state=confirmed)
    assert values(changed)=={} and changed['pending_recheck']['keys']==['matched']
    assert values(ask(MATCHED,state=changed))==pytest.approx({'tickets':-10,'idle':-250})
    history = ask(HISTORY,state=confirmed)
    assert values(history)['records']==25953 and values(history)['early']==860
    assert sum(work(history)['hours'])==25953 and values(history)['fine']==25903
    assert '신고 처리 시각' in history['result']['limitations'][1]
    assert SOURCES['registry']['url'] in unescape(exports(history['result'])['html'])
    moved = ask('대전 유성구',state=confirmed)
    revised = ask(HISTORY,state=moved)  # The quoted archive name explicitly identifies its published area.
    assert revised['fields']['place']['code']=='30170'
    wrong = ask('대전 유성구 2024년 안전신문고 횡단보도 신고 처리 기록 보기',state=moved)
    assert wrong['result']==moved['result'] and '대전광역시 서구' in wrong['clarification']['prompt']


def test_safety_and_air_quality_stay_separate_and_matching_is_required():
    confirmed = ask(SAFETY,CROSSINGS,MATCHED)
    assert values(confirmed)==pytest.approx({'blocked':-15,'idle':-200,'no_change':-20})
    assert [row['unit'] for row in confirmed['result']['metrics']]==['건/100회','분/100대','g/100대']
    assert '같은 기준' in ask('관찰 시간대가 달랐어요.',state=confirmed)['clarification']['prompt']
    no_visits = ask('시행 후 관찰 차량 0대.',MATCHED,state=confirmed)
    assert values(no_visits)==pytest.approx({'blocked':-15}) and '관찰 대상이 0' in no_visits['result']['summary']


def test_partial_ai_confirmation_keeps_previous_conditions(monkeypatch):
    state = ask(PLAN,ONE_TEAM,HA,HOURS)
    calls = []

    def incomplete(prompt,payload,schema,**kwargs):
        calls.append(payload)
        return {'input_ids':[payload['source_inputs'][0]['id']]}

    monkeypatch.setattr(provider,'request_json',incomplete)
    config = provider.Connection('https://api.groq.com/openai/v1','synthetic','synthetic')
    held = ask(COST,state=state,config=config,use_llm=True)
    assert len(calls)==2 and held['extraction']['interpreter']=='llm_rejected'
    assert held['result']==state['result'] and 'fixed' not in held['fields']


def test_living_wage_fills_a_missing_person_hour_rate_with_its_year_and_scope():
    initial = ask(PLAN,ONE_TEAM,HA,HOURS)
    assert WAGE_CHOICES[2027] in initial['clarification']['choices']
    pending = ask(WAGE_CHOICES[2027],state=initial)
    assert pending['pending_recheck']['keys']==['team_size']
    estimated = ask('팀당 인원 2명.',state=pending)
    assert values(estimated)['rush_wage']==505_200
    assert values(estimated)['all_day_wage']==2_020_800
    assert 'rush_cost' not in values(estimated) and '수당·보험료·장비비' in estimated['result']['summary']
    assert work(estimated)['plans']['all_day']['fit'] is False
    assert any(spec.key=='wage_reference' and value=='2027' and '12,630원/인·시간' in basis
               for spec,value,basis in checklist(estimated,REGIONS))
    steps = summary_columns(estimated['result'],build(estimated['result']))[1]
    assert '20 × 2 × 12,630 = 505,200 원' in [item.expression for item in steps]
    assert any(item['label']=='생활임금 시급' and item['source']==SOURCES['wage']['url']
               for item in estimated['result']['inputs'])
    year_changed = ask('시행 연도를 2026년으로 변경. ',WAGE_CHOICES[2026],state=estimated)
    assert values(year_changed)['rush_wage']==482_000
    revised = ask(COST,state=year_changed)
    assert 'rush_wage' not in values(revised) and values(revised)['rush_cost']==700_000
    assert 'rush_wage' not in values(ask('생활임금 참고 취소',state=estimated))
    wrong = ask(WAGE_CHOICES[2027],state=ask('대전 유성구',state=initial))
    assert '해당 지역' in wrong['clarification']['prompt'] and wrong['fields'].get('wage_reference') is None
    unrelated = ask('대전 유성구 2027년 생활임금 적용',state=initial)
    assert '사업 지역' in unrelated['clarification']['prompt'] and unrelated['result']==initial['result']
    new_year = ask('2028년부터 시행할 거예요.',state=estimated)
    assert 'rush_wage' not in values(new_year) and new_year['fields']['plan_year']==2028
