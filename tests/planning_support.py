"""Synthetic inputs and UI helpers shared by planning journey tests."""
from pathlib import Path
import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest
from clicomap.dashboard import planning_data as data, planning_calculation as calculation
from clicomap.planning.documents import make_document
from clicomap.planning.drafts import new_draft
from clicomap.scenarios.response_curve import RegionalResponseCurve
ROOT = Path(__file__).resolve().parents[1]


def synthetic_history_context(event_id='synthetic',region='11680',event_date='2025-01-02'):
    """Synthetic government-report context, never used as production evidence."""
    from datetime import date,timedelta
    when=date.fromisoformat(event_date);before=(when-timedelta(days=1)).isoformat();published=(when+timedelta(days=1)).isoformat()
    values=dict(industrial_mandatory_reported=43,industrial_other_reported=49,construction_mandatory_reported=1221,
        construction_other_reported=None,cleaning_vehicle_count_reported=261,cleaning_km_reported=14449)
    checks={key:dict(published_total=0,sum_nonmissing=0,missing_cells=0,sum_minus_published=0) for key in values}
    checks['industrial_other_reported']=dict(published_total=622,sum_nonmissing=624,missing_cells=0,sum_minus_published=2)
    source=dict(id='synthetic-report',url='https://example.test/synthetic-report',publication_date=published,sha256='c'*64)
    return dict(event_id=event_id,event_date=event_date,requested_region=region,region_name='합성 서울',
        scope_level='sido_context_for_sgg_question',evidence_stage='official_retrospective_activity_report_not_measured_effect',
        automatic_numeric_policy_input=False,actual_implementation_intensity=None,causal_policy_effect=None,
        prior_action=dict(date=before,application_sido_prefixes=[region[:2]]),prior_action_unavailable_note=None,
        activity_report=dict(start=before,end=event_date,publication_date=published,scope='합성 광역 보고. 구별·일별 전용 금지.',
            footnote_raw='* 합성 원문 분류. 법적 의미 추가 없음.',row=dict(application_sido_prefix=region[:2],values=values,
            vehicle_grade5_mark_reported='○',public_vehicle_rotation_mark_reported='○')),
        release=dict(reported_end=event_date+'T21:00:00+09:00',publication_date=published),
        validation=dict(table_checks=checks,date_conflict=dict(distribution_date_raw='배포란 확인 불가(합성)',publication_and_release_header_date=published),
            limitations=['합계 불일치를 보존하는 합성 검수 자료.']),limitations=['정부보고와 실제 이행강도·정책 효과를 구분하는 합성 자료.'],
        source_version=dict(catalog_sha256='d'*64,verified_sources=[source]))


def synthetic_narrative_history_context(event_id='synthetic',region='11680',event_date='2025-01-02'):
    """Synthetic narrative, intentionally distinct from quantified activity reports."""
    from datetime import date,timedelta
    before=(date.fromisoformat(event_date)-timedelta(days=1)).isoformat()
    source=dict(id='synthetic-body',url='https://example.test/synthetic-body',publication_date=before,
        sha256='c'*64,capture_kind='rendered_dom',content_review_status='body_reviewed')
    return dict(event_id=event_id,event_date=event_date,requested_region=region,region_name='합성 시도',
        context_kind='narrative',application_sido_prefix=region[:2],scope_level='sido_context_for_sgg_question',
        evidence_stage='official_narrative_implementation_and_plan_not_measured_effect',automatic_numeric_policy_input=False,
        actual_implementation_intensity=None,causal_policy_effect=None,
        prior_action=dict(date=before,application_sido_prefixes=[region[:2]],source_id=source['id'],evidence_stage='government_reported_implementation'),
        prior_action_unavailable_note=None,activity_report=None,release=None,
        narrative_report=dict(publication_date=before,source_id=source['id'],scope='합성 광역 서술형 근거이며 구별 실적 아님.',
            vehicle_restriction_on_event_day='not_operated_holiday',activities=[
                dict(date=before,status='reported_field_inspection',subject='합성 시설',location='합성 현장',description='전날 점검 보고(합성).'),
                dict(date=event_date,status='planned',subject='합성 청소',location='시 전체',description='다음날 계획(합성).')]),
        validation=dict(status='reviewed_narrative_no_quantified_activity',body_reviewed=True,attachment_content_reviewed=False,
            numeric_activity_available=False,capture_note='합성 DOM 캡처. 첨부 내용 미검수.',limitations=['독립 출처 수와 캡처 수는 다릅니다.']),
        limitations=['이행강도·감축량·비용·건강 미확보(합성).'],source_version=dict(catalog_sha256='d'*64,verified_sources=[source]))


def synthetic_question_history(region='11680',start='2025-01-01',days=4,valid_days=None,requested_targets=None):
    """Actual historical aggregation over synthetic, explicitly quality-marked rows."""
    from clicomap.planning.question_history import assess
    dates=pd.date_range(start,periods=days);valid_days=days if valid_days is None else valid_days
    obs=pd.DataFrame(dict(sgg_code=[region]*days,date=dates,pm25=[10. if i<valid_days else None for i in range(days)],
        quality_flag=['observed']*days,is_real=[True]*days,is_interpolated=[False]*days,timezone=['Asia/Seoul']*days,source_sha256=['a'*64]*days))
    data=dict(observed=obs,weather=pd.DataFrame(),predictions=pd.DataFrame(),source={'model_status':'합성 관측, 정책반응 근거 아님'})
    request=dict(question='합성 과거 관측 질문',region=region,region_name='합성 지역',start=start,days=days)
    if requested_targets is not None:request['requested_targets']=requested_targets
    return assess(data,request)


def certified_absence_context(code='11110', year=2023):
    """Synthetic reviewed coverage proof, never used by the production bundle."""
    from clicomap.scenarios.regional import POLICY_SECTORS
    return dict(regions=[], absence_evidence=[dict(region=code, year=year,
        policy_type='industrial_control', population='all_policy_sources', coverage_complete=True,
        sectors=POLICY_SECTORS['industrial_control'], count=0,
        valid_from=f'{year}-01-01', valid_to=f'{year}-12-31',
        source_url='https://example.go.kr/synthetic-test-fixture', source_sha256='0' * 64)])

@pytest.fixture
def curve():
    return RegionalResponseCurve(dict(
        schema_version='regional_response_curve_research_v1', bundle_id='test_curve',
        source_region_id='44', source_sector='Industry', pollutant_mode='source_model_sector_bundle',
        period='source_model_representative_four_months', construction_reductions=[0., .1, .2, .3],
        receptor_ids=['11', '26', '44'], receptor_names=['서울특별시', '부산광역시', '충청남도'],
        delta_ug_m3=[[0, -.04, -.085, -.13], [0, -.01, -.02, -.03], [0, -.14, -.30, -.48]],
        production_enabled=False, validation={'interpolation_targets_passed': True,
        'max_abs_error_by_receptor_ug_m3': {'11': .001, '26': .001, '44': .001}},
        coverage_fraction_by_receptor={'11': 1., '26': 1., '44': 1.}, decision_difference_ug_m3=.5,
        geography={'boundary_sha256': 'test_boundary'}, conditions=['Test-only representative four months']
    ))



@pytest.fixture
def app(monkeypatch, curve):
    # App journeys must not spend live API quota or depend on local credentials.
    from clicomap.dashboard import official_forecast, current_air
    monkeypatch.setattr(official_forecast, 'get_api_key', lambda: '')
    monkeypatch.setattr(current_air, 'get_api_key', lambda: current_air.st.session_state.get('airkorea_api_key', ''))
    geo = data.load_geography().iloc[:3].copy()
    codes = geo.sgg_code.tolist()
    capss = pd.DataFrame({'sgg_code': codes, 'sector': ['도로이동오염원'] * 3,
                         'year': [2023] * 3, 'nox_tpy': [100., 200., 300.], 'sox_tpy': [10., 20., 30.]})
    capss = pd.concat([capss, capss.assign(sector='제조업 연소')], ignore_index=True)
    # This synthetic geography has explicitly zero energy/process emissions.
    # Production inventories must supply their own observations for these rows.
    capss = pd.concat([capss, *[capss.iloc[:3].assign(sector=s, nox_tpy=0., sox_tpy=0.)
        for s in ('에너지산업 연소', '생산공정')]], ignore_index=True)
    pairs = [(a, b) for a in codes for b in codes if a != b]
    edges = pd.DataFrame(pairs, columns=['source_sgg', 'receptor_sgg']).assign(distance_km=10., bearing_deg=90., adjacent=False)
    monkeypatch.setattr(data, 'load_geography', lambda: geo)
    monkeypatch.setattr(data, 'observed_context', lambda _: pd.DataFrame())
    monkeypatch.setattr(data, 'load_curve', lambda: curve)
    monkeypatch.setattr(data, 'load_inputs', lambda: (geo, capss, edges, None))
    monkeypatch.setattr(data, 'input_revision', lambda: ())
    calculation.clear_calculation_cache()
    instance = AppTest.from_file(str(ROOT / 'clicomap' / 'app.py'), default_timeout=90)
    instance.session_state['view_mode'] = 'Scenario'
    # Existing journeys exercise the retained detailed-input mode. Goal-mode
    # journeys explicitly select the new default, including a fresh session.
    instance.session_state['planning_input_preference'] = 'detailed'
    instance.session_state['planning_active_mode'] = 'research'
    return instance.run()



def doc(app, mode='research'):
    assert not app.exception
    return app.session_state['planning_documents'][mode]



def value(app, plan='A', mode='research'):
    d = doc(app, mode)
    region = d['calculation']['input']['region']
    row = next(r for r in d['calculation']['records'] if r['region'] == region and r['plan'] == plan)
    return row['delta_pm25' if mode == 'research' else 'delta_emission_tpy']



def emissions(app):
    # Keep testing the original annual/custom editor via a loaded legacy plan.
    if 'emissions' not in app.session_state['planning_documents']:
        app.session_state['planning_documents']['emissions'] = make_document(new_draft('emissions', data.load_geography().sgg_code.iloc[0]))
        app.session_state['planning_pending_import'] = 'emissions'
        app.run()
    else:
        app.button(key='pw_open_legacy').click().run()
    assert not app.exception
    return app



def add_policy(app):
    app.slider(key='rp_reduction').set_value(20.).run()
    app.slider(key='rp_coverage').set_value(100.).run()
    app.button(key='rp_submit').click().run()
    assert not app.exception


def observations_only_history():
    """Small synthetic PM-only history for cross-source evidence contracts."""
    import pandas as pd
    dates=pd.date_range('2024-01-01','2025-01-31');n=len(dates)
    observed=pd.DataFrame(dict(sgg_code=['11680']*n,date=dates,pm25=[10.]*n,
        quality_flag=['observed']*n,is_real=[True]*n,is_interpolated=[False]*n,
        timezone=['Asia/Seoul']*n,source=['synthetic']*n,source_sha256=['a'*64]*n))
    data=dict(observed=observed,weather=pd.DataFrame(),predictions=pd.DataFrame(),source={'model_status':'합성 관측'})
    request=dict(question='합성 과거 비교',region='11680',region_name='서울 강남구',start='2025-01-15',days=15)
    return data,request
