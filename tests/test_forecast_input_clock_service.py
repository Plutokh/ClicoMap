from copy import deepcopy
import json

import pandas as pd
import pytest

from clicomap.planning import forecast_input_clock as clock
from clicomap.planning import forecast_input_clock_focus as focus
from clicomap.reporting.forecast_input_clock import build,validate_result,exports
from clicomap.planning.documents import fingerprint


@pytest.mark.parametrize('text,lead',[
    ('관측자료가 하루 지연될 때',2),('전날 관측자료가 없으면?',2),('24시간 늦어요',2),
    ('이틀 전 관측까지만 사용할게',2),('전날 관측까지 사용할게',1),
    ('관측자료 지연 조건을 해제하고 기존 관측 입력 기준으로 비교해줘',1),
])
def test_calendar_cutoff_is_explicit(text,lead):
    value,stated,issue=clock.interpret(text)
    assert stated and issue is None and value['horizon']==lead


@pytest.mark.parametrize('text',['관측자료가48시간 지연','관측자료가 지연','하루 지연이지만 전날 관측까지 사용할게','관측자료 지연 조건을 해제하면 되나?'])
def test_unknown_unsupported_and_conflicting_clocks_never_become_one_step(text):
    value,stated,issue=clock.interpret(text,clock.DEFAULT)
    assert issue and not stated and value['horizon']==2


def test_negated_release_preserves_the_existing_supported_scenario():
    value,stated,issue=clock.interpret('관측자료 지연 조건을 해제하지 말아줘',clock.DEFAULT)
    assert value['horizon']==2 and not stated and issue is None


@pytest.mark.parametrize('text',['지난주 관측을 사용해줘','사흘 전 관측까지만 사용할게','하루 지연은 아니야','전날 자료가 없다는 뜻은 아니야'])
def test_additional_source_age_and_negation_are_not_silently_ignored(text):
    value,stated,issue=clock.interpret(text,clock.DEFAULT)
    assert issue and not stated and value['horizon']==2


def test_plain_no_delay_changes_to_the_supported_one_step_condition():
    value,stated,issue=clock.interpret('지연 없이 비교해줘',clock.DEFAULT)
    assert issue is None and stated and value['horizon']==1


def test_independent_focus_groups_keep_method_and_measure_during_threshold_clarification():
    value,stated,issues=focus.interpret('관측농도35인 날 비선형 회귀의 과소예측은?')
    assert value['reference']=='boosted_pm' and value['measure']=='underprediction' and 'criteria' in issues
    value,stated,issues=focus.interpret('관측농도35이상인 날이야',value)
    assert not issues and 'criteria' in stated and value['operator']=='ge' and value['reference']=='boosted_pm'


def test_unspecified_existing_model_is_not_replaced_by_default_timestral():
    _,stated,issues=focus.interpret('기존 모델로 볼게')
    assert 'reference' in issues and 'reference' not in stated


def test_real_paired_days_and_horizon_specific_results_replay():
    r=build('11680','2026-05-02','2026-05-02','하루 지연 가정에서 고농도인 날은?',input_clock=clock.DEFAULT)
    d=r['document'];assert d['version'].endswith('v3') and len(d['daily'])==8 and d['pairs']==1
    assert {row['latest_observation_date'] for row in d['daily'] if row['horizon']==2}=={'2026-04-30'}
    assert {row['latest_observation_date'] for row in d['daily'] if row['horizon']==1}=={'2026-05-01'}
    assert not d['live_forecast'] and not d['policy_causal_effect_validated']
    assert validate_result(r)==r and json.loads(exports(r)['json'])==r
    csv=pd.read_csv(__import__('io').BytesIO(exports(r)['csv']))
    assert len(csv)==8 and set(csv.horizon)=={1,2}
    bad=deepcopy(r);bad['document']['input_clock']['horizon']=1;bad['seal']=fingerprint({k:v for k,v in bad.items() if k!='seal'})
    with pytest.raises(ValueError):validate_result(bad)


def test_source_is_checked_on_every_read_even_when_size_and_mtime_are_preserved(monkeypatch):
    from pathlib import Path
    from clicomap.data_access import forecast_input_clock as source
    source.load();read=Path.read_bytes
    def altered(path):
        value=read(path)
        if path.name=='paired_forecasts.parquet' and path.parent.name=='2026-11-05' and path.parent.parent.name=='forecast_input_clock':
            return bytes([value[0]^1])+value[1:]
        return value
    monkeypatch.setattr(Path,'read_bytes',altered)
    with pytest.raises(ValueError,match='변경'):source.load()


def test_two_evaluation_years_are_not_silently_reduced_to_the_first():
    from clicomap.assistant.conversation import respond
    from scripts.research.audit_question_flows import resources
    s=respond(None,'서울 강남구2025년과2026년 관측자료가 하루 지연될 때 Timestral PM 단독 예측 오차를 비교해줘',resources(),today='2026-11-05')
    assert not s['result'] and s['forecast_context']['review_issues'].get('date')


def test_previous_pending_clock_guard_recovers_its_original_method_and_clock():
    from clicomap.assistant.conversation import new_state,respond
    from scripts.research.audit_question_flows import resources
    s=new_state();s.update(route='forecast',forecast_context=dict(topic='review',region='11680',review_window=['2025-01-01','2025-12-31'],
        focus_issue=dict(keys=['input_clock'],prompt='old pending clock')),
        messages=[dict(role='user',content='서울 강남구2025년 관측자료가 하루 지연될 때 선형 회귀의 PM2.5 예측 오차는?')])
    s=respond(s,'2026년1월부터4월까지는?',resources(),today='2026-11-05')
    assert s['result']['document']['focus']['reference']=='ridge_pm'
    assert s['result']['document']['input_clock']['horizon']==2


def test_legacy_result_does_not_silently_switch_its_original_model_on_clock_change():
    import json
    from pathlib import Path
    from clicomap.assistant.conversation import new_state,respond
    from scripts.research.audit_question_flows import resources
    result=json.loads((Path(__file__).parent/'fixtures/forecast_review_v1_2026_05_02.json').read_text(encoding='utf-8'))
    s=new_state();s.update(route='forecast',result=result,forecast_context=dict(topic='review',region='11680',review_window=['2026-05-02','2026-05-02']))
    s=respond(s,'하루 지연으로 바꿀게',resources(),today='2026-11-05')
    assert not s['result'] and 'reference' in s['forecast_context']['review_issues']


def test_packaged_evidence_is_portable_without_research_temp_inputs(tmp_path,monkeypatch):
    from pathlib import Path
    import shutil
    from clicomap.data_access import forecast_input_clock as source
    from clicomap.data_access.paths import DataPaths,REPOSITORY
    original,_,_=source.load();destination=tmp_path/'inputs/processed/forecast_input_clock';destination.mkdir(parents=True)
    for name in source.FILES:shutil.copyfile(REPOSITORY/'data/forecast_input_clock/2026-11-05'/name,destination/name)
    source._verified.cache_clear();read=Path.read_bytes
    def no_research_temp(path):
        if path.is_relative_to(REPOSITORY/'tmp/planning/observation_lag85'):raise AssertionError('Product must not depend on research temp files')
        return read(path)
    monkeypatch.setattr(Path,'read_bytes',no_research_temp)
    actual,_,_=source.load(DataPaths(tmp_path/'inputs',tmp_path/'outputs'))
    pd.testing.assert_frame_equal(actual,original)


def test_other_pollutant_request_is_not_scored_as_pm25_while_changing_method():
    from clicomap.assistant.conversation import respond
    from scripts.research.audit_question_flows import resources
    data=resources()
    s=respond(None,'서울 강남구2025년 NOx 관측자료가 하루 지연될 때 예측 오차는?',data,today='2026-11-05')
    assert not s['result'] and 'pollutant' in s['forecast_context']['review_issues']
    s=respond(s,'선형 회귀로 볼게',data,today='2026-11-05');assert not s['result']
    s=respond(s,'PM2.5로 볼게',data,today='2026-11-05')
    assert s['result']['document']['focus']['reference']=='ridge_pm' and s['result']['document']['input_clock']['horizon']==2
