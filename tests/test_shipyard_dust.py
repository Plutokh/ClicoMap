from copy import deepcopy

import pytest

from clicomap.assistant import provider
from clicomap.assistant.conversation import exports,respond
from clicomap.assistant.conversation_models import validate_result
from clicomap.assistant.structured_retry import checklist,to_question
from clicomap.reporting.calculation_record import build
from clicomap.reporting.model_implementation import method_for


REGIONS = [{'code':'26200','name':'부산광역시 영도구'},{'code':'31170','name':'울산광역시 동구'}]
INTRO = '부산 영도구입니다. 수리조선소에서 야외 연마작업을 실내로 옮기려고 합니다. '
OPEN = INTRO+'시설 이전비와 집진기 보강비가 들 때 어느 조건에서 실외 먼지가 줄어들까요?'
FATE = ('연간 연마재 사용량 100톤/년. EPA 연강 모래 분사 대용값 적용. 기존 실외 방출분율 50%. '
        '옥내 집진 포집률 80%, 집진기 입구 대비 제거율 95%, 미포집 먼지의 실외 유출률 25%, 실외 배기율 100%.')
COST = ('시설 이전비 4천5백만원, 집진기 보강비 1천5백만원, 옥내화 연간 추가 운영비 500만원/년. '
        '마스크 지급비 200만원은 실외 감축 비용에서 빼주세요.')
WIND = INTRO+'작업장은 그대로 두고 바람이 강한 날에만 멈추는 안도 비교해주세요.'
PAUSE = ('새로 중지할 기존 연마 작업량 20톤/년, 같은 해 재배치할 연마 작업량 15톤/년. '
         '중지 구간의 실외 배출계수 8kg/톤, 재배치 구간의 실외 배출계수 4kg/톤.')
PAUSE_SHARE = ('연간 계획 작업량 중 20%는 강풍일에 추가로 멈추고, '
               '중지한 작업의 75%는 같은 해 다시 할게요.')
WIND_FACTORS = '중지 구간의 실외 배출계수 8kg/톤, 재배치 구간의 실외 배출계수 4kg/톤.'
CATCHUP_EDIT = '중지한 물량의 60%만 다른 날에 다시 합니다.'
MEASURE = '작업 전후 분진측정 위치가 바뀌었다면 수치를 바로 비교할 수 있나요?'
PEOPLE = INTRO+'작업자 노출과 외부 주민 노출을 별도로 보여주세요.'
WORKER = ('같은 유사노출군의 같은 입경·채취방법·평균시간의 작업자 개인측정. 작업자 입경 호흡성분진. '
          '작업자 기준 농도 0.12mg/m3, 작업자 대안 농도 0.09mg/m3.')
RESIDENT = ('같은 주민 지점의 같은 입경·평균기간으로 실시한 전후 측정. 주민 입경 PM10. '
            '주민 기준 농도 31µg/m³, 주민 대안 농도 26µg/m³.')


def ask(text,state=None,**options):
    return respond(state,text,{'regions':REGIONS},today='2026-11-22',**options)


def result(state):
    return validate_result(state['result'])


def work(state,mode):
    return result(state)['document']['work'][mode]


def moved():
    return ask(COST,ask(FATE,ask('직접 PM10을 볼게요.',ask(OPEN))))


def test_colloquial_percentage_completes_the_active_outdoor_release_input(monkeypatch):
    initial = ask(FATE.replace('기존 실외 방출분율 50%. ',''),ask('PM10',ask(OPEN)))
    assert initial['pending_recheck']['origin']=='shipyard_dust'
    assert initial['pending_recheck']['keys']==['baseline_factor','baseline_share']

    def model(_prompt,payload,_schema,**_options):
        [clause] = payload['clauses']
        [field] = clause['fields']
        assert field['field']=='baseline_share' and field['waiting_for_value'] and field['unit']=='%'
        return {clause['id']:'baseline_share'}

    monkeypatch.setattr(provider,'request_json',model)
    final = ask('원래 밖으로 빠져 나가던 몫은 50%예요.',initial,use_llm=True,config=object())
    assert final['fields']=={**initial['fields'],'baseline_share':50}
    assert final['extraction']['interpreter']=='compatible_llm'
    assert final['extraction']['applied_fields']=={'baseline_share':50}
    assert work(final,'move')['cut']==pytest.approx(533)


def test_industrial_case_uses_existing_outdoor_control_and_both_indoor_escape_paths():
    start = ask(OPEN)
    assert start['route']=='shipyard_dust' and start['pending_recheck']['keys']==['species']
    mask = ask('마스크 지급비는 실외 감축 비용에서 빼주세요.',start)
    assert '작업자 보호 비용' in result(mask)['summary']
    final = moved()
    outcome = work(final,'move')
    assert [outcome[key] for key in ('before','after','cut','cost','unit_cost')]==pytest.approx(
        [650,117,533,65_000_000,65_000_000/533])
    assert outcome['filter_threshold']==pytest.approx(43.75)
    assert '43.75%를 넘으면' in result(final)['summary']
    assert [row['실외 감축 비용'] for row in result(final)['tables']['비용 항목']]==['포함','포함','포함','별도']
    inputs,equations,outputs = build(result(final))
    assert any('13 kg/톤 · EPA 모래 분사 대용' in row.expression for row in inputs)
    assert any('[(1 − 80%) × 25% + 80% × (1 − 95%) × 100%]' in row.expression for row in equations)
    assert '533 kg/년' in [row.expression for row in outputs]
    assert '65,000,000 원' in [row.expression for row in outputs]
    assert '13.2.6_abrasive_blasting.pdf' in exports(result(final))['html']
    assert method_for(result(final))=='shipyard_dust'
    damaged = deepcopy(result(final))
    damaged['metrics'][0]['value']=0
    with pytest.raises(ValueError,match='일치하지'):
        validate_result(damaged)


def test_missing_baseline_suppression_is_not_replaced_with_untreated_epa_factor():
    state = ask(FATE.replace('기존 실외 방출분율 50%. ',''),ask('PM10',ask(OPEN)))
    assert state['pending_recheck']['keys']==['baseline_factor','baseline_share']
    assert work(state,'move')['before'] is None and work(state,'move')['after']==pytest.approx(117)
    from_form = to_question(checklist(state,REGIONS),{'baseline_factor':6})
    completed = ask(from_form,state)
    assert work(completed,'move')['cut']==pytest.approx(483)
    changed = ask('PM10 말고 PM2.5로 봐주세요.',completed)
    assert work(changed,'move')['gross']==1.3 and work(changed,'move')['after'] is None
    new_scope = ask('연간 기준 연마 작업량 500시간/년.',completed)
    assert new_scope['fields']['basis']=='hour' and work(new_scope,'move')['gross'] is None


def test_wind_stop_needs_additional_work_and_subtracts_rescheduled_emissions():
    case = ask(WIND,moved())
    assert '평균풍속 8m/s 이상' in result(case)['summary']
    pending = ask(PAUSE,case)
    assert work(pending,'wind')['cut'] is None
    final = ask('기존 기준에서 하던 작업을 추가 중지. 중지안 첫해 추가비용 500만원.',pending)
    effect = work(final,'wind')
    assert [effect[key] for key in ('cut','after','unserved','unit_cost')]==[100,550,5,50000]
    assert len(result(final)['tables']['같은 기간 대안 비교'])==2
    assert '20 × 8 − 15 × 4 = 100 kg/년' in [row.expression for row in build(result(final))[1]]
    wrong = ask('같은 해 재배치할 연마 작업량 22톤/년.',final)
    assert wrong['result']==final['result'] and '이하여야' in wrong['clarification']['prompt']


def test_wind_shares_use_separate_denominators_and_preserve_previous_calculation():
    state = ask(PAUSE_SHARE,ask(WIND,moved()))
    assert state['pending_recheck']['keys']==['high_factor','low_factor']
    final = ask(WIND_FACTORS,state)
    assert [row['value'] for row in result(final)['metrics']]==[100,550,5,95]
    compare = result(final)['tables']['완료 작업량 기준 비교']
    assert [row['완료 작업량당 실외 배출(kg/톤)'] for row in compare]==pytest.approx([1.17,550/95])
    inputs,equations,outputs = build(result(final))
    assert '연간 100 톤/년 중 20%' in [row.expression for row in inputs]
    assert '중지한 20 톤/년 중 75%' in [row.expression for row in inputs]
    assert ['100 × 20% = 20 톤/년','20 × 75% = 15 톤/년','20 × 8 − 15 × 4 = 100 kg/년']==[
        row.expression for row in equations[:3]]
    assert '95 톤/년' in [row.expression for row in outputs]

    edit = ask(CATCHUP_EDIT,final)
    assert edit['fields']=={**final['fields'],'catchup_pct':60}
    assert work(edit,'wind')['cut']==112
    assert edit['history'][-1]['result']==final['result']
    weather = ask('강풍일 비율이 연간 35%입니다. 중지 구간의 실외 배출계수는 9kg/톤.',edit)
    assert weather['fields']=={**edit['fields'],'high_factor':9}
    assert '강풍일 비율로는 중지 물량을 환산할 수 없습니다' in weather['messages'][-1]['content']

    wrong = ask('중지한 작업량 중 같은 해 재배치 비율 120%.',edit)
    assert wrong['fields']==edit['fields'] and wrong['result']==edit['result']
    absolute = ask('같은 해 재배치할 연마 작업량 5톤/년.',edit)
    assert 'catchup_pct' not in absolute['fields'] and work(absolute,'wind')['cut']==140
    changed_basis = ask('연간 기준 연마 작업량 500시간/년.',absolute)
    assert work(changed_basis,'wind')['cut'] is None
    assert not changed_basis['fields'].keys() & {'suspended_pct','catchup','high_factor','low_factor'}


def test_wind_shares_ask_only_for_missing_denominator_and_use_form_inputs():
    state = ask('PM10',ask(WIND))
    shares = ask(PAUSE_SHARE,state)
    assert shares['pending_recheck']['keys']==['activity']
    assert work(shares,'wind')['cut'] is None
    filled = ask(to_question(checklist(shares,REGIONS),{'activity':100}),shares)
    assert filled['pending_recheck']['keys']==['high_factor','low_factor']
    mixed = ask('연간 기준 작업량 중 추가 중지 비율 10%. 새로 중지할 기존 연마 작업량 20톤/년.',filled)
    assert mixed['fields']==filled['fields'] and '작업량 또는 비율 중 하나' in mixed['clarification']['prompt']

    pause = ask(PAUSE_SHARE.split(',')[0]+'.',ask(WIND,moved()))
    assert pause['pending_recheck']['keys']==['catchup','catchup_pct']
    not_scoped = ask(WIND,moved())
    uncertain_year = ask(CATCHUP_EDIT,not_scoped)
    assert uncertain_year['fields']==not_scoped['fields'] and '같은 해' in uncertain_year['clarification']['prompt']
    scoped = ask(CATCHUP_EDIT,pause)
    assert scoped['fields']['catchup_pct']==60 and scoped['pending_recheck']['keys']==['high_factor','low_factor']
    filled = ask('75%요.',pause)
    assert filled['fields']['catchup_pct']==75 and filled['pending_recheck']['keys']==['high_factor','low_factor']


def test_receptor_data_requires_matching_and_does_not_cross_locations():
    unmatched = ask('작업자 기준 농도 0.12mg/m3, 작업자 대안 농도 0.09mg/m3.',ask(PEOPLE))
    assert not result(unmatched)['metrics']
    worker = ask(WORKER,unmatched)
    assert work(worker,'observed')=={'worker':30,'resident':None}
    both = ask(RESIDENT,worker)
    assert work(both,'observed')=={'worker':30,'resident':5}
    assert '120 − 90 = 30 µg/m³' in [row.expression for row in build(result(both))[1]]
    assert '31 − 26 = 5 µg/m³' in [row.expression for row in build(result(both))[1]]
    moved_site = ask(MEASURE,both)
    assert moved_site['fields']['resident_moved'] and work(moved_site,'observed')['resident'] is None
    assert work(moved_site,'observed')['worker']==30 and '같은 시각·장소' in result(moved_site)['summary']
    matched_only = ask('같은 주민 지점의 같은 입경·평균기간으로 실시한 전후 측정.',moved_site)
    assert work(matched_only,'observed')['resident'] is None
    assert matched_only['pending_recheck']['keys']==['resident_before','resident_after']
    repaired = ask(RESIDENT,matched_only)
    assert work(repaired,'observed')['resident']==5
    moved_worker = ask('작업자 측정 위치가 바뀌었습니다.',repaired)
    assert work(moved_worker,'observed')=={'worker':None,'resident':5}


def test_rejected_source_selection_preserves_previous_grounded_values(monkeypatch):
    state = ask('방지 전 연마 먼지 발생계수 12kg/톤.',moved())

    def reject(*args,**kwargs):
        raise provider.ProviderError('connection')

    monkeypatch.setattr(provider,'request_json',reject)
    denied = ask('EPA 연강 모래 분사 대용값 적용.',state,use_llm=True,config=object())
    assert denied['fields']==state['fields'] and denied['fields']['gross_factor']==12
    assert denied['result']==state['result'] and denied['extraction']['interpreter']=='llm_rejected'


def test_negated_measurement_choice_cannot_unlock_a_concentration_difference():
    pending = ask('주민 기준 농도 31µg/m³, 주민 대안 농도 26µg/m³.',ask(WORKER,ask(PEOPLE)))
    response = ask('같은 주민 지점의 같은 입경·평균기간으로 실시한 전후 측정이 아닙니다.',pending)
    assert work(response,'observed')=={'worker':30,'resident':None}
    complete = ask(RESIDENT,pending)
    same = ask('주민 측정 위치가 바뀌지 않았습니다.',complete)
    assert work(same,'observed')=={'worker':30,'resident':5}
    different = ask('같은 주민 지점의 같은 입경·평균기간으로 실시한 전후 측정이 아닙니다.',complete)
    assert work(different,'observed')=={'worker':30,'resident':None}
    assert 'resident_after' not in different['fields']
