from copy import deepcopy
import json
from pathlib import Path

import pandas as pd
import pytest

from clicomap.planning.forecast_review_focus import DEFAULT,infer,mask,FocusIssue
from clicomap.planning.documents import fingerprint
from clicomap.reporting.forecast_review import build,validate_result,exports


def test_threshold_boundary_and_transition_masks_are_independent_of_model():
    part=pd.DataFrame(dict(observed=[34.,35.,36.,35.],previous=[36.,36.,35.,34.],training_p80=[35.]*4))
    assert mask(part,infer('관측농도35초과')).tolist()==[False,False,True,False]
    assert mask(part,infer('관측농도35이상')).tolist()==[False,True,True,True]
    assert mask(part,infer('관측농도35이하')).tolist()==[True,True,False,True]
    assert mask(part,infer('관측농도35미만')).tolist()==[True,False,False,False]
    assert mask(part,infer('관측농도35이상 급상승')).tolist()==[False,False,False,True]
    assert mask(part,infer('관측농도35이하 급하강')).tolist()==[True,True,False,False]
    assert mask(part,infer('과거P80이하')).tolist()==[True,True,False,True]
    assert mask(part,infer('관측농도35보다 높은 날')).tolist()==[False,False,True,False]


def test_year_only_reply_keeps_high_scope_but_explicit_all_resets_it():
    previous=infer('고농도인 날 얼마나 과소예측했어?')
    assert infer('2025년 전체는?',previous)==previous
    changed=infer('전체 관측의 평균 오차로 바꿔줘',previous)
    assert changed==DEFAULT
    assert infer('검토 기준 초기화',previous)==DEFAULT


@pytest.mark.parametrize('reply',['주말만 비교해줘','평일만 비교해줘','공휴일은 제외해줘','월요일만 보여줘'])
def test_unsupported_calendar_followup_preserves_review_context_until_explicit_correction(reply):
    from clicomap.assistant.conversation import respond
    from scripts.research.audit_question_flows import resources
    data=resources()
    s=respond(None,'서울 강남구2025년1월부터5월까지 PM2.5 예측 오차를 비교해줘',data,today='2026-11-05')
    s=respond(s,reply,data,today='2026-11-05')
    assert not s['result'] and '요일·공휴일' in s['clarification']['prompt']
    assert s['forecast_context']['region']=='11680' and s['forecast_context']['review_window']==['2025-01-01','2025-05-31']
    s=respond(s,'2026년1월부터4월까지는?',data,today='2026-11-05')
    assert not s['result'] and s['forecast_context']['focus_issue']
    s=respond(s,'전체 관측의 평균 오차로 바꿔줘',data,today='2026-11-05')
    assert s['result']['kind']=='forecast_review' and s['result']['document']['start']=='2026-01-01'


def test_graph_only_reply_keeps_the_statistic_threshold_and_reference():
    previous=infer('Timestral PM 단독의 관측35이상인 고농도일은 얼마나 과소예측했어?')
    graph=infer('그래프로 보여줘',previous)
    assert graph==dict(previous,view='series')
    assert infer('2025년 전체는?',graph)==graph
    assert infer('표로 볼게',graph)==dict(previous,view='high')
    from clicomap.planning.forecast_review_focus import interpret
    assert 'measure' not in interpret('그래프로 보여줘',previous)[1]


def test_crossing_followup_preserves_inclusive_boundary_or_asks_for_direction():
    previous=infer('관측농도35이상인 날 과소예측은?')
    assert infer('같은 농도 기준으로 급상승한 날만',previous)==dict(previous,subset='onset')
    with pytest.raises(FocusIssue,match='방향이 다릅니다'):infer('급하강한 날만',previous)
    low=infer('관측농도35이하인 날')
    assert infer('급하강한 날만',low)==dict(low,subset='onset')


@pytest.mark.parametrize('text',['농도-1이상','농도1001이상','농도35이상은 아닌 날','농도35를 넘지 않는 날',
    '표본50이상인 구만','농도35이상 또는50이상','과거P80이상인 급상승','농도35이하 급상승'])
def test_ambiguous_or_invalid_criteria_do_not_reuse_a_previous_valid_threshold(text):
    with pytest.raises(FocusIssue):infer(text,infer('고농도인 날은?'))


def test_v1_golden_still_replays_and_v2_answers_the_requested_high_event():
    old=json.loads((Path(__file__).parent/'fixtures/forecast_review_v1_2026_05_02.json').read_text(encoding='utf-8'))
    assert validate_result(old)==old and json.loads(exports(old)['json'])==old
    r=build('11680','2026-05-01','2026-10-31','고농도인 날은 얼마나 과소예측했어?')
    assert r['document']['version']=='question_forecast_review_v2'
    assert '-28.00' in r['summary'] and '100.0%' in r['summary'] and '0/1' in r['summary']
    assert '95.1%' not in r['summary'] and '한 날짜' in r['summary']
    assert r['metrics'][0]['value']==1 and r['metrics'][1]['value']==-28 and r['metrics'][2]['value']==0
    assert json.loads(exports(r)['json'])==r
    bad=deepcopy(r);bad['document']['focus']['threshold']=50.
    unsigned=deepcopy(bad);unsigned.pop('seal');bad['seal']=fingerprint(unsigned)
    with pytest.raises(ValueError):validate_result(bad)


def test_no_selected_observations_is_not_reported_as_perfect_accuracy():
    r=build('11680','2026-05-01','2026-10-31','관측농도50이상인 날 정확도는?')
    assert r['metrics'][0]['value']==0 and all(x['value'] is None for x in r['metrics'][1:])
    assert '해당 기준을 만족한 관측이 없어' in r['summary'] and '95.1%' not in r['summary']
    assert not any(x['selected'] for x in r['document']['daily'])
    assert r['document']['pairs']==184


def test_specific_method_and_coverage_summary_are_bound_to_its_scored_predictions():
    r=build('11680','2026-05-02','2026-05-02','Timestral PM 단독의 예측범위 포함률은?')
    assert r['document']['focus']['reference']=='timestral_pm'
    assert r['document']['focus']['measure']=='coverage' and 'Timestral PM 단독' in r['summary']
    raw=next(x for x in r['document']['daily'] if x['model']=='timestral_pm')
    stat=next(x for x in r['document']['focus_scores'] if x['model']=='timestral_pm')
    assert stat['width']==raw['upper']-raw['lower'] and stat['hits']==int(raw['hit'])


def test_actual_learned_center_is_distinct_from_fixed_center_learned_ranges():
    r=build('11680','2026-05-02','2026-05-02','Timestral 출력부 미세조정의 고농도 과소예측은?')
    assert r['document']['focus']['reference']=='head_native'
    assert len(r['document']['focus_scores'])==9
    source=pd.read_parquet('data/timestral_adaptation/2026-11-04/paired_forecasts.parquet')
    for alias,model in [('head_native','native_natural'),('head_native_cqr','native_natural_cqr'),('head_cqr','fixed_natural_cqr')]:
        raw=source.loc[source.region.eq('11680') & source.date.eq(pd.Timestamp('2026-05-02')) & source.model.eq(model)].iloc[0]
        actual=next(x for x in r['document']['daily'] if x['model']==alias)
        assert all(actual[k]==raw[k] for k in ('predicted','lower','upper','observed'))
    assert r['metrics'][1]['value']==pytest.approx(19.981779098510742-47.)
    assert infer('Timestral 출력부 미세조정 보정 범위')['reference']=='head_native_cqr'
    assert infer('기존 중심을 고정하고 출력부 미세조정 보정 범위')['reference']=='head_cqr'


def test_overprediction_counts_ties_separately_instead_of_using_one_minus_underprediction(monkeypatch):
    import clicomap.reporting.forecast_review as report
    from clicomap.planning.forecast_review_focus import METHODS
    rows=[]
    for model in METHODS:
        for day,prediction in zip(pd.date_range('2025-01-01',periods=3),[10.,20.,30.]):
            rows.append(dict(model=model,region='11110',date=day,observed=20.,predicted=prediction,lower=0.,upper=40.,
                training_p80=35.,previous=20.,center_kind='synthetic'))
    monkeypatch.setattr(report,'load',lambda:(pd.DataFrame(rows),{'basis':'합성 편향 집계 검사'}))
    r=report.build('SEOUL25','2025-01-01','2025-01-03','전체 관측은 얼마나 과대예측했어?')
    value=r['document']['focus_scores'][0]
    assert value['bias']==0 and value['under_rate']==pytest.approx(1/3) and value['over_rate']==pytest.approx(1/3)
    assert r['metrics'][2]['value']==pytest.approx(100/3)


def test_partial_date_uses_the_review_year_and_keeps_the_selected_criterion():
    from clicomap.assistant.conversation import respond
    from scripts.research.audit_question_flows import resources
    data=resources()
    s=respond(None,'서울 강남구2026년5월부터10월까지 고농도일의 PM2.5 과소예측은?',data,today='2026-11-05')
    original=deepcopy(s['result']['document']['focus'])
    s=respond(s,'그럼5월2일은?',data,today='2026-11-05')
    assert s['result']['document']['start']==s['result']['document']['end']=='2026-05-02'
    assert s['result']['document']['focus']==original and '-28.00' in s['result']['summary']


@pytest.mark.parametrize('text',['2025년1·3·5월','2025년1월과3월','2025-01-01과2025-04-01'])
def test_noncontiguous_dates_are_not_silently_combined_into_a_continuous_period(text):
    from clicomap.assistant.forecast_review_intake import period
    window,issue=period(text)
    assert window is None and issue


def test_review_month_normalization_does_not_damage_full_iso_dates():
    from clicomap.assistant.forecast_review_intake import period
    assert period('2025-05')==(('2025-05-01','2025-05-31'),None)
    assert period('2025-05~2025-10')==(('2025-05-01','2025-10-31'),None)
    assert period('2025-05-01~2025-10-31')==(('2025-05-01','2025-10-31'),None)


def test_saved_legacy_high_question_can_be_reanalyzed_with_the_new_summary():
    from clicomap.assistant.conversation import respond,new_state
    from scripts.research.audit_question_flows import resources
    old=json.loads((Path(__file__).parent/'fixtures/forecast_review_v1_2026_05_02.json').read_text(encoding='utf-8'))
    s=new_state();s.update(result=deepcopy(old),route='forecast',fields={},forecast_context=dict(topic='review',region='11680',review_window=['2026-05-02','2026-05-02']))
    s=respond(s,'같은 조건으로 다시 검토해줘',resources(),today='2026-11-05')
    assert s['result']['document']['version']=='question_forecast_review_v2'
    assert s['result']['document']['focus']['subset']=='absolute' and '-28.00' in s['result']['summary']
    assert s['history'][-1]['result']==old and validate_result(old)==old
    assert 'legacy_focus_source' not in s['forecast_context']
    with pytest.raises(TypeError):build('11680','2026-05-02','2026-05-02','새 질문',version='question_forecast_review_v1')


def test_invalid_first_threshold_keeps_region_and_period_and_stays_pending_on_date_only_reply():
    from clicomap.assistant.conversation import respond
    from scripts.research.audit_question_flows import resources
    data=resources()
    s=respond(None,'서울 강남구2026년5월부터10월까지 농도-1이상인 날 PM2.5 예측 오차를 알려줘',data,today='2026-11-05')
    assert not s['result'] and s['forecast_context']['region']=='11680'
    assert s['forecast_context']['review_window']==['2026-05-01','2026-10-31']
    s=respond(s,'2025년 전체는?',data,today='2026-11-05')
    assert not s['result'] and s['forecast_context']['focus_issue']
    s=respond(s,'농도50이상 기준으로 볼게',data,today='2026-11-05')
    assert s['result']['document']['start']=='2025-01-01' and s['result']['document']['focus']['threshold']==50.


def test_graph_and_unknown_model_followups_keep_the_review_state_until_explicit_correction():
    from clicomap.assistant.conversation import respond
    from scripts.research.audit_question_flows import resources
    data=resources()
    s=respond(None,'서울 종로구2025년 PM2.5 고농도일 과소예측은?',data,today='2026-11-05')
    s=respond(s,'그래프로 보여줘',data,today='2026-11-05')
    assert s['result']['document']['focus']['view']=='series' and s['result']['document']['focus']['measure']=='underprediction'
    s=respond(s,'LSTM으로 비교해줘',data,today='2026-11-05')
    assert not s['result'] and s['forecast_context']['focus_issue']['keys']==['reference']
    s=respond(s,'2026년1월부터4월까지는?',data,today='2026-11-05');assert not s['result']
    s=respond(s,'Timestral PM 단독으로 볼게',data,today='2026-11-05')
    assert s['result']['document']['focus']['reference']=='timestral_pm' and s['result']['document']['start']=='2026-01-01'


def test_whole_seoul_review_is_a_pooled_region_day_comparison_and_does_not_change_policy_resolution():
    from clicomap.assistant.conversation import respond
    from clicomap.assistant.forecast_review_intake import resolve_region
    from clicomap.assistant.region_intake import resolve
    from scripts.research.audit_question_flows import resources
    data=resources()
    assert resolve('서울 전체',data['regions'])[0] is None
    assert resolve_region('서울 전체와 강남구',data['regions'])[1]
    s=respond(None,'서울 전체2026년5월부터10월까지 PM2.5 고농도 포함률은?',data,today='2026-11-05')
    assert s['result']['document']['region']=='SEOUL25'
    assert s['result']['document']['focus_scores'][0]['n']==25 and s['result']['document']['focus_scores'][0]['dates']==1
    s=respond(s,'서울 종로구는?',data,today='2026-11-05')
    assert s['result']['document']['region']=='11110' and s['result']['document']['focus_scores'][0]['n']==1
