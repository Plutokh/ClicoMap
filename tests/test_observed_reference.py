from copy import deepcopy
import pandas as pd
import pytest

from clicomap.data_access.observed_reference import annual_reference, apply_reference
from clicomap.planning.representative import default_profile, validate_profile
from clicomap.planning.parameter_audit import parameter_rows


def observations():
    return pd.DataFrame(dict(date=pd.date_range('2023-01-01','2024-12-31'),sgg_code='11110',pm25=12.,
        quality_flag='observed',is_real=True,is_interpolated=False,timezone='Asia/Seoul'))


def test_reference_excludes_bad_observations_and_incomplete_latest_year():
    frame=observations(); original=deepcopy(frame)
    frame.loc[frame.date.dt.year.eq(2024),'is_interpolated']=True
    frame.loc[0,'pm25']=0.
    context=annual_reference(frame,'11110','source-hash')
    assert context['year']==2023 and context['valid_days']==365
    assert context['mean']==pytest.approx(12*364/365)
    assert annual_reference(frame,'00000','source-hash') is None
    profile=default_profile(); updated=apply_reference(profile,context)
    assert profile['reference_pm25']==20 and 'reference_pm25_context' not in profile
    validate_profile(updated)
    updated['reference_pm25']=15.
    with pytest.raises(ValueError,match='직접 입력'):
        validate_profile(updated)
    updated['reference_pm25_context']['mode']='manual'
    validate_profile(updated)
    assert len(original)==len(frame)


def test_reference_duplicate_quality_and_missing_days_fail_closed():
    frame=observations()
    with pytest.raises(ValueError,match='고유한'):
        annual_reference(pd.concat([frame,frame.iloc[:1]]),'11110','x')
    frame['is_real']=False
    assert annual_reference(frame,'11110','x') is None
    with pytest.raises(ValueError,match='유효성'):
        annual_reference(observations().drop(columns='quality_flag'),'11110','x')
    from datetime import date
    context=annual_reference(observations(),'11110','x',as_of=date(2024,12,31))
    assert context['year']==2023


def test_audit_never_labels_linear_transfer_as_research_coefficient():
    draft=dict(region='11110',max_km=180.,decay_km=70.,spill=.35,activity=0.,factor=0.,
        assessment={'representative':default_profile()},plans={})
    rows=parameter_rows(draft)
    assert next(r for r in rows if r['parameter']=='농도 환산 배출규모')['evidence']=='임의 선형 환산·실증 미검증'
    assert next(r for r in rows if r['parameter']=='장기 건강 β')['evidence']=='국내 연구·통계 참고'
    assert next(r for r in rows if r['parameter']=='주변 전달 비율')['evidence']=='시나리오 가정·실증 미검증'


def test_new_plan_observed_reference_region_change_manual_override_and_restore(app):
    from planning_support import doc
    app.radio(key='pw_mode').set_value('long_term').run()
    first=doc(app,'long_term')['draft']['assessment']['representative']
    assert first['reference_pm25_context']['region']=='11110'
    assert first['reference_pm25']!=20.
    app.selectbox(key='pw_region').set_value('11140').run()
    profile=doc(app,'long_term')['draft']['assessment']['representative']
    assert profile['reference_pm25_context']['region']=='11140'
    app.number_input(key='pw_rep_reference_pm25').set_value(19.).run()
    app.selectbox(key='pw_region').set_value('11110').run()
    profile=doc(app,'long_term')['draft']['assessment']['representative']
    assert profile['reference_pm25']==19. and profile['reference_pm25_context']['mode']=='manual'
    app.button(key='pw_reference_restore').click().run()
    profile=doc(app,'long_term')['draft']['assessment']['representative']
    assert profile['reference_pm25_context']['mode']=='observed'
    assert profile['reference_pm25_context']['region']=='11110'
    assert profile['reference_pm25']!=19.
    assert not app.exception
