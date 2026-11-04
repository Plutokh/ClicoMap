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
    d=r['document'];assert d['pairs']==1 and len(d['daily'])==7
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
