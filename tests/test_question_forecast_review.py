from copy import deepcopy
import json

import pandas as pd
import pytest

from clicomap.assistant.forecast_review_intake import period
from clicomap.reporting.forecast_review import score,build,validate_result,exports
from clicomap.planning.documents import fingerprint


def test_interval_and_error_scores_match_independent_hand_calculation():
    part=pd.DataFrame(dict(date=pd.date_range('2026-01-01',periods=4),observed=[10.,20.,40.,50.],
        predicted=[0.,20.,45.,65.],lower=[0.,15.,35.,55.],upper=[5.,25.,50.,70.]))
    m=score(part,pd.Series(True,index=part.index))
    assert m['mae']==7.5 and m['rmse']==pytest.approx(87.5**.5)
    assert m['bias']==2.5 and m['under_rate']==.25
    assert m['coverage']==.5 and m['hits']==2 and m['width']==11.25 and m['interval_score']==61.25
    empty=score(part,pd.Series(False,index=part.index))
    assert empty['n']==0 and empty['coverage'] is None and empty['mae'] is None


@pytest.mark.parametrize('text,wanted',[
    ('2026년1월부터4월까지',('2026-01-01','2026-04-30')),
    ('2026년5월1일부터10월31일까지',('2026-05-01','2026-10-31')),
    ('2025년5~10월',('2025-05-01','2025-10-31')),
    ('2025년 전체는?',('2025-01-01','2025-12-31')),
    ('2026-05-02',('2026-05-02','2026-05-02')),
])
def test_review_calendar_is_explicit_and_not_a_policy_clock(text,wanted):
    assert period(text)==(wanted,None)


@pytest.mark.parametrize('text',['2026년2월30일','2026년10월1일부터5월1일까지','2025년5월1일부터10월까지'])
def test_invalid_calendar_does_not_keep_the_previous_window(text):
    window,error=period(text);assert window is None and error


def test_real_outside_fit_predictions_match_labels_and_exports_reject_resealed_scores():
    r=build('11680','2026-05-02','2026-05-02','당일 예측과 실제 오차는?')
    d=r['document'];assert d['pairs']==1 and len(d['daily'])==9
    assert d['lineage']['calibration_end']=='2024-12-31' and d['lineage']['outer_periods_previously_inspected']
    assert d['policy_causal_effect_validated'] is False and d['live_forecast'] is False
    assert len({x['observed'] for x in d['daily']})==1 and d['daily'][0]['observed']>35
    assert json.loads(exports(r)['json'])==r and validate_result(r)==r
    bad=deepcopy(r);bad['document']['scores'][0]['mae']=0.
    unsigned=deepcopy(bad);unsigned.pop('seal');bad['seal']=fingerprint(unsigned)
    with pytest.raises(ValueError,match='원시 관측'):validate_result(bad)
    with pytest.raises(ValueError,match='학습·선택'):build('11680','2024-12-01','2025-01-01','비교')
    with pytest.raises(ValueError,match='잘라서'):build('11680','2026-10-01','2026-11-01','비교')


def test_gradual_response_clarification_does_not_erase_evaluation_years():
    from clicomap.assistant.conversation import respond
    from clicomap.assistant.pathway_edits import PUBLIC
    from portfolio_support import resources
    text='서울 강남구2027년1월부터2년간 버스와 보일러를 첫해10억원, 둘째해20억원으로 단계적으로 지원하고6개월 동안 천천히 효과가 나타나도록 해줘'
    s=respond(None,text,resources(),today='2026-11-05')
    assert s['fields']['pathway_draft']['years']==2
    assert s['fields']['pathway_draft']['literal_issues']['response_definition']
    s=respond(s,PUBLIC,resources(),today='2026-11-05');assert not s['result']
    s=respond(s,'보일러 효과지연2개월',resources(),today='2026-11-05');assert not s['result']
    s=respond(s,'버스만 효과 지연6개월이라는 뜻이야',resources(),today='2026-11-05')
    s=respond(s,PUBLIC,resources(),today='2026-11-05')
    assert s['result'] and s['result']['document']['request']['months']==24
    ps={p['id']:p for p in s['result']['document']['request']['policies']}
    assert ps['bus']['lag_months']==6 and ps['boiler']['lag_months']==2


def test_region_followup_preserves_review_window_instead_of_switching_to_daily():
    from clicomap.assistant.conversation import respond
    from scripts.research.audit_question_flows import resources
    material=resources()
    s=respond(None,'2026년1월부터4월까지 PM2.5 예측 정확도를 비교해줘',material,today='2026-11-05')
    assert not s['result'] and s['forecast_context']['review_window']==['2026-01-01','2026-04-30']
    s=respond(s,'서울 노원구야',material,today='2026-11-05')
    assert s['result']['kind']=='forecast_review' and s['result']['document']['region']=='11350'
    s=respond(s,'그럼 서울 송파구로 바꿔줘',material,today='2026-11-05')
    assert s['result']['kind']=='forecast_review' and s['result']['document']['region']=='11710'
    assert s['result']['document']['start']=='2026-01-01'


def test_past_analysis_reconstruction_can_continue_period_review(tmp_path):
    from clicomap.assistant.conversation import respond,new_state
    from clicomap.dashboard.conversation_history import HistoryStore,new_id
    from scripts.research.audit_question_flows import resources
    r=build('11680','2026-05-01','2026-10-31','기간별 정확도 검토')
    state=new_state();state['history']=[dict(revision=1,result=r)];state['revision']=2
    store=HistoryStore(tmp_path/'history.sqlite3');owner,tid=new_id(),new_id()
    store.save(owner,tid,state,{},[dict(role='user',content='과거 분석 저장')])
    restored=store.load(owner,store.analyses(owner)[0]['id'],analysis=True)['state']
    assert restored['route']=='forecast' and restored['forecast_context']['review_window']==['2026-05-01','2026-10-31']
    next_state=respond(restored,'2025년 전체는?',resources(),today='2026-11-05')
    assert next_state['result']['kind']=='forecast_review' and next_state['result']['document']['start']=='2025-01-01'


def test_whole_city_missing_pair_count_keeps_districts_without_that_days_observation(monkeypatch):
    from clicomap.data_access.forecast_review import METHODS
    import clicomap.reporting.forecast_review as report
    rows=[]
    for model in METHODS:
        for region,day in [('11110','2025-01-01'),('11140','2025-01-02')]:
            rows.append(dict(model=model,region=region,date=pd.Timestamp(day),observed=20.,predicted=18.,lower=10.,upper=30.,
                training_p80=35.,previous=18.,center_kind='synthetic'))
    monkeypatch.setattr(report,'load',lambda:(pd.DataFrame(rows),{'basis':'합성 결측 집계 검사'}))
    d=report.build('SEOUL25','2025-01-01','2025-01-01','합성 결측 집계')['document']
    assert d['pairs']==1 and d['expected_pairs']==2 and d['missing_pairs']==1


REVIEW_OPEN = '서울 강남구입니다. 서울의 하루 앞 예측을 2025년 2월로 검토하고 있습니다. '
REVIEW_RESOURCES = dict(regions=[dict(code='11680',name='서울특별시 강남구'),dict(code='26440',name='부산광역시 강서구')])


def ask_review(previous,question,**options):
    from clicomap.assistant.conversation import respond

    return respond(previous,question,REVIEW_RESOURCES,today='2026-11-21',**options)


def test_month_replacement_and_continuous_range_have_distinct_roles():
    before=('2025-02-01','2025-02-28')
    assert period('2월에서 3월로 바꿔줘',before)==(('2025-03-01','2025-03-31'),None)
    assert period('2025년 2월에서 3월까지',before)==(('2025-02-01','2025-03-31'),None)
    assert period('2025년 12월을 봤어요. 12월에서 2026년 1월로 바꿔줘')==(('2026-01-01','2026-01-31'),None)
    assert period('1월에서 3월로 바꿔줘',before)[0] is None


def test_retrospective_review_preserves_threshold_while_changing_month_and_checks_cutoffs():
    from clicomap.reporting.calculation_record import build as columns

    first=ask_review(None,REVIEW_OPEN+'기준만 50 이상으로 바꾸고 다른 조건은 유지해주세요.')
    assert first['result']['document']['focus']['threshold']==50
    after=ask_review(first,'2월에서 3월로 바꿀 때 예보 입력 기준일이 어떻게 바뀌나요?')
    doc=after['result']['document']
    assert (doc['start'],doc['end'])==('2025-03-01','2025-03-31')
    assert doc['focus']==first['result']['document']['focus']
    assert '2025-01-31 ~ 2025-02-27 → 2025-02-28 ~ 2025-03-30' in after['messages'][-1]['content']
    assert any('2025-02-28 ~ 2025-03-30' in row.expression for row in columns(after['result'])[0])
    assert any('관측 50µg/m³ 이상' in row.expression for row in columns(after['result'])[0])
    assert '2025-01-31 ~ 2025-02-27 → 2025-02-28 ~ 2025-03-30' in after['result']['summary']
    assert any('2025-03-01 − 1일 = 2025-02-28' in row.expression for row in columns(after['result'])[1])
    validate_result(after['result'])
    empty=ask_review(after,'농도 999 이상인 날만 봐줘')
    _,equations,outputs=columns(empty['result'])
    assert any('0건' in row.expression for row in equations)
    assert any('채점 보류' in row.expression for row in outputs)


def test_replacing_threshold_preserves_date_method_and_comparison_ambiguity():
    first=ask_review(None,REVIEW_OPEN+'관측 35µg/m³ 초과일만 비교해 주세요.')
    next_state=ask_review(first,'35 초과에서 50 이상으로 변경해줘.')
    doc=next_state['result']['document']
    assert (doc['start'],doc['end'])==('2025-02-01','2025-02-28')
    assert (doc['focus']['threshold'],doc['focus']['operator'],doc['focus']['reference'])==(50,'ge','hybrid_cqr')
    ambiguous=ask_review(first,'35 초과와 50 이상을 비교해줘.')
    assert ambiguous['result'] is None and '서로 다른 농도 기준' in ambiguous['clarification']['prompt']


def test_region_edit_keeps_other_conditions_when_available_methods_change():
    start=ask_review(None,REVIEW_OPEN+'관측 35µg/m³ 초과일만 비교하고 실제 농도와 예측을 보여주세요.')
    change=ask_review(start,'지역만 부산 강서구로 바꿀게요.')
    assert change['result'] is None
    assert '2025-02-01~2025-02-28와 관측 35µg/m³ 초과' in change['clarification']['prompt']
    assert 'Timestral PM·연구 보정' in change['clarification']['choices']
    next_state=ask_review(change,'Timestral PM·연구 보정')
    doc=next_state['result']['document']
    assert doc['region']=='26440'
    assert (doc['start'],doc['end'])==('2025-02-01','2025-02-28')
    assert (doc['focus']['threshold'],doc['focus']['operator'])==(35,'gt')


def test_graph_guidance_opens_current_series_and_does_not_invent_a_prior_record():
    state=ask_review(None,REVIEW_OPEN+'앞서 보던 결과와 같은 그래프에 표시하려면 무엇을 확인해야 하나요?')
    assert state['result']['document']['focus']['view']=='series'
    assert '마지막 관측일 기준' in state['messages'][-1]['content']
    assert not state['history']


def test_independent_forecast_review_uses_archived_predictions_and_keeps_the_window():
    first = ask_review(None, '서울 강남구에서 예보의 독립 검증 결과를 보고 싶어요. '
                       '2025년 2월 검증이 학습·보정 시기와 겹치지 않는지 보여주세요.')
    result = validate_result(first['result'])
    assert result['kind'] == 'forecast_review'
    assert result['document']['start'] == '2025-02-01'
    assert '2024-12-31' in first['messages'][-1]['content']
    assert '사전학습 자료의 중복' in first['messages'][-1]['content']

    continued = ask_review(first, '검증용 값으로 다시 적합시키지 않은 결과만 볼게요.')
    assert continued['result']['document'] == result['document']
    assert '보관된 예측과 관측만 대조' in continued['messages'][-1]['content']

    changed = ask_review(continued, '2026년 2월로 평가를 바꿔도 비교 조건이 같은가요?')
    document = changed['result']['document']
    assert (document['region'], document['start'], document['end']) == ('11680','2026-02-01','2026-02-28')
    assert document['focus'] == result['document']['focus']


def test_independent_review_does_not_ask_for_a_facility_and_preserves_the_region():
    opening = ask_review(None, '서울 강남구의 예보 독립 검증에서 모형 훈련일, 관측일, 예보 생성일을 어디서 볼 수 있나요?')
    assert not opening['result']
    assert opening['forecast_context']['region'] == '11680'
    assert '비교할 기간' in opening['clarification']['prompt']
    assert '당시 예보 공개 시각은 확인되지 않았습니다' in opening['clarification']['prompt']
    after = ask_review(opening, '2025년 2월로 볼게요.')
    assert after['result']['document']['region'] == '11680'
    assert after['result']['document']['start'] == '2025-02-01'


@pytest.mark.parametrize('text', [
    '훈련 기간은 2018년~2023년, 구간 보정 종료일은 2024-12-31입니다. 서울 강남구 2025년 2월의 예보 독립 검증을 보여주세요.',
    '보정은 2024년 7월부터 2024년 12월까지였고 서울 강남구 2025년 2월은 학습에 쓰지 않은 예측의 평가 기간입니다.',
])
def test_training_and_calibration_dates_do_not_become_evaluation_inputs(text):
    assert period(text) == (('2025-02-01','2025-02-28'),None)
    state = ask_review(None, text)
    assert state['result']['document']['start'] == '2025-02-01'
    assert state['result']['document']['end'] == '2025-02-28'


def test_forecast_comparison_can_ask_for_dates_without_requiring_a_facility():
    first = ask_review(None, '부산 강서구에서 같은 날의 하루 앞 예보를 평균오차와 미탐률로 비교해 주세요.')
    assert first['route'] == 'forecast'
    assert first['forecast_context']['region'] == '26440'
    assert not first['result']
    assert '기간' in first['clarification']['prompt']


def test_prediction_accuracy_alone_is_not_an_air_forecast_request():
    from clicomap.assistant.forecast_conversation import try_respond

    assert try_respond(None, '2025년 2월 주가 예측 정확도를 알려줘.', REVIEW_RESOURCES,
                       today='2026-11-21') is None


def test_explicit_other_pollutant_requires_confirmation_before_pm25_scoring():
    state=ask_review(None,'서울 강남구에서 PM10 하루 앞 예측을 2025년 2월로 검토하고 있습니다. 오차를 보여 주세요.')
    assert state['result'] is None and '별도 검증 원장' in state['clarification']['prompt']
    assert state['forecast_context']['review_window']==['2025-02-01','2025-02-28']
    corrected=ask_review(state,'PM10 말고 PM2.5 기준으로 검토할게요')
    assert corrected['result']['document']['region']=='11680'
    assert corrected['result']['document']['end']=='2025-02-28'


def test_compare_threshold_counts_uses_same_region_days_and_non_overlapping_operators():
    from pathlib import Path
    from clicomap.reporting.calculation_record import build as columns

    question=('부산 강서구입니다. 2025년 1월부터 3월까지 지역 고농도 예측의 정확도를 검토합니다. '
              '고농도 기준을 35 초과에서 50 이상으로 바꾸면 관측 건수가 얼마나 줄어요?')
    result=ask_review(None,question)['result']
    recorded=result['document']['threshold_review']
    raw=pd.read_parquet(Path(__file__).resolve().parents[1]/'data/regional_forecast_service/2026-11-05/pm-daily.parquet')
    selected=raw.loc[raw.sgg_code.eq('26440')&raw.date.between('2025-01-01','2025-03-31')]
    observations=selected['pm25']
    base,changed=int(observations.gt(35).sum()),int(observations.ge(50).sum())
    assert (recorded['base']['count'],recorded['changed']['count'],recorded['difference'])==(base,changed,changed-base)
    assert any(f'{changed} − {base} = {changed-base:+d}건' in item.expression for item in columns(result)[1])
    validate_result(result)


def test_ai_provider_confirms_explicit_review_inputs_before_commit(monkeypatch):
    from clicomap.assistant import provider
    from clicomap.assistant.grounded_reply import applied_ai_inputs

    seen=[]
    config=provider.connection('https://api.groq.com/openai/v1','openai/gpt-oss-120b','test-key')

    def select(_,payload,__,**options):
        seen.append({row['key']:row['value'] for row in payload['source_inputs']})
        return {'input_ids':[row['id'] for row in payload['source_inputs']]}

    monkeypatch.setattr(provider,'request_json',select)
    first=ask_review(None,REVIEW_OPEN+'기준만 50 이상으로 바꾸고 다른 조건은 유지해주세요.',use_llm=True,config=config)
    assert applied_ai_inputs(first)==3 and set(seen[-1])=={'region','review_window','criteria'}
    after=ask_review(first,'2월에서 3월로 바꿔줘',use_llm=True,config=config)
    assert applied_ai_inputs(after)==1 and set(seen[-1])=={'review_window'}

    def unavailable(*args,**kwargs):
        raise provider.ProviderError('timeout')

    monkeypatch.setattr(provider,'request_json',unavailable)
    rejected=ask_review(after,'농도 40을 초과한 날만 봐줘',use_llm=True,config=config)
    assert rejected['extraction']['failure_code']=='timeout' and applied_ai_inputs(rejected)==0
    assert rejected['forecast_context']==after['forecast_context']
