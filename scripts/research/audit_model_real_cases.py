"""Offline real-case diagnostics of existing models; never fit policy coefficients.

Namjeju uses an explicit plant-only adapter, not a fabricated regional CAPSS row.
Observed generation is an ex-post conditioning input, not a forecast. Other
studies are screened for scope; matching their reported outcome is not a test.
"""
from __future__ import annotations

import calendar
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from clicomap.scenarios.regional import PolicyScenario, POLLUTANTS
from clicomap.scenarios.assessment import ReferencePathway, simulate_paired, simulate_period
from clicomap.scenarios.response_curve import RegionalResponseCurve

OUT = ROOT/'data/model_case_audit/2026-09-24'
CASE = ROOT/'data/plant_replay/namjeju_bio_2014'
CATALOG = ROOT/'data/policy_evidence/2026-09-24/catalog.json'
CURVE = ROOT/'clicomap/data/processed/lassocmaq_pilot_v2'
FORECAST = ROOT/'clicomap/data/models/continuous_anchor_blend_v1'
SPECIES_RATES = {'NOx':16., 'SOx':70.}  # Operator claim, not independently validated efficiency.
LOCAL_KEY = 'isolated_source_cohort'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save_json(name, value):
    (OUT/name).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',
                          encoding='utf-8',newline='\n')


def save_csv(name, rows):
    pd.DataFrame(rows).to_csv(OUT/name,index=False,encoding='utf-8-sig',lineterminator='\n')


def empty_edges():
    return pd.DataFrame({k:pd.Series(dtype=t) for k,t in dict(source_sgg=str,receptor_sgg=str,
        distance_km=float,bearing_deg=float,adjacent=bool).items()})


def inventory(tonnes, year, pollutant):
    if pollutant not in POLLUTANTS or not np.isfinite(tonnes) or tonnes < 0:
        raise ValueError('Unsupported species or invalid mass; total dust is never PM2.5')
    # LOCAL_KEY is the isolated source cohort, not a regional inventory. The
    # manufacturing/process sectors are structurally outside this cohort.
    return pd.DataFrame([dict(sgg_code=LOCAL_KEY,year=year,sector=s,
                             **{POLLUTANTS[pollutant]:tonnes if s == '에너지산업 연소' else 0.})
                         for s in ('에너지산업 연소', '제조업 연소', '생산공정')])


def policy(pollutant, rate, share, start='2014-07-01', *, end=None, temporary=False):
    return PolicyScenario('industrial_control',(LOCAL_KEY,),start,end or start,rate,
        eligible_fraction=share,pollutants=(pollutant,),effect_mode='temporary' if temporary else 'persistent',
        assumption_note='Historical mass-only diagnostic; source cohort is not regional CAPSS.')


def annual_call(tonnes, baseline, year, pollutant, measures=(), generation_ratio=1.):
    if year <= baseline or generation_ratio <= 0:
        raise ValueError('Ordered years and positive activity ratio required')
    growth=100*(generation_ratio**(1/(year-baseline))-1)
    result=simulate_paired(inventory(tonnes,baseline,pollutant),empty_edges(),[LOCAL_KEY],
        measures,f'{year}-12-31',baseline,pollutant,pathway=ReferencePathway(activity_growth_pct=growth))
    row=result.iloc[0]
    if pd.notna(row.delta_pm25) or bool(row.policy_effect_validated):
        raise AssertionError('Uncalibrated concentration must remain missing')
    return float(row.scenario_emission_tpy),float(row.reference_emission_tpy)


def namjeju_annual(panel):
    rows=[]
    for baseline in [2012,2013]:
        for species,claim in SPECIES_RATES.items():
            pre=panel.loc[(panel.year==baseline)&(panel.pollutant==species)].iloc[0]
            post=panel.loc[(panel.year==2015)&(panel.pollutant==species)].iloc[0]
            e0,e1=pre.reported_emissions_kg/1000,post.reported_emissions_kg/1000
            for activity in ['frozen_activity','observed_generation_conditioned']:
                ratio=1. if activity=='frozen_activity' else post.generation_mwh/pre.generation_mwh
                for share in [0.,.25,.5,.75,1.]:
                    measures=[] if share==0 else [policy(species,claim,share)]
                    estimate,reference=annual_call(e0,baseline,2015,species,measures,ratio)
                    independent=e0*ratio*(1-claim/100*share)
                    np.testing.assert_allclose(estimate,independent,rtol=1e-12)
                    rows.append(dict(case_id='KR-NAMJEJU-BIO-2014',baseline_year=baseline,post_year=2015,
                        pollutant=species,activity_mode=activity,operator_claim_pct=claim,
                        assumed_emission_share=share,reference_t=reference,model_t=estimate,observed_t=e1,
                        residual_t=estimate-e1,residual_pct_of_observed=100*(estimate/e1-1),
                        policy_delta_t=estimate-reference,observed_change_from_base_t=e1-e0,
                        study_role='conditional_sensitivity_not_forecast_accuracy',
                        share_status='assumed_not_measured_capacity_share_not_emission_share',
                        causal_effect_validated=False,approved_for_model=False))
    return rows


def implied_shares(panel):
    rows=[]
    for baseline in [2012,2013]:
        for species,claim in SPECIES_RATES.items():
            a=panel.loc[(panel.year==baseline)&(panel.pollutant==species)].iloc[0]
            b=panel.loc[(panel.year==2015)&(panel.pollutant==species)].iloc[0]
            intensity_change=1-(b.reported_emissions_kg/b.generation_mwh)/(a.reported_emissions_kg/a.generation_mwh)
            rows.append(dict(baseline_year=baseline,pollutant=species,
                fitted_effective_share=intensity_change/(claim/100),
                role='outcome_fitted_diagnostic_never_validation',approved_for_model=False))
    return rows


def namjeju_monthly(panel):
    long=pd.read_csv(CASE/'emissions_unit_month.csv')
    observed=long.groupby(['month','pollutant']).reported_kg.sum()/1000
    results=[]
    for species,claim in SPECIES_RATES.items():
        pre=panel.loc[(panel.year==2013)&(panel.pollutant==species)].iloc[0]
        for year,dates in [(2014,['2014-06-27','2014-07-01','2014-07-10']),
                           (2015,['2014-07-01'])]:
            # Date alternatives are milestones, NOT candidate operating dates established by evidence.
            post=panel.loc[(panel.year==year)&(panel.pollutant==species)].iloc[0]
            ratio=post.generation_mwh/pre.generation_mwh
            growth=100*(ratio**(1/(year-2013))-1)
            for date in dates:
                daily,_=simulate_period(inventory(pre.reported_emissions_kg/1000,2013,species),
                    empty_edges(),[LOCAL_KEY],[policy(species,claim,.5,date)],f'{year}-01-01',f'{year}-12-31',
                    2013,species,pathway=ReferencePathway(activity_growth_pct=growth))
                daily['mass_t']=daily.scenario_emission_tpy/365
                prediction=daily.groupby(daily.date.dt.strftime('%Y-%m')).mass_t.sum()
                for month,estimate in prediction.items():
                    actual=observed.loc[(month,species)]
                    results.append(dict(year=year,month=month,pollutant=species,
                        assumed_start_milestone=date,assumed_emission_share=.5,model_t=estimate,
                        observed_t=actual,residual_t=estimate-actual,
                        role='milestone_and_uniform_time_allocation_sensitivity_not_causal',approved_for_model=False))
    return results


def allocation_diagnostic(panel):
    long=pd.read_csv(CASE/'emissions_unit_month.csv')
    monthly=long.groupby(['month','pollutant']).reported_kg.sum()/1000
    rows=[]
    for species in ['NOx','SOx','total_dust']:
        total=float(panel.loc[(panel.year==2015)&(panel.pollutant==species),'reported_emissions_kg'].iloc[0]/1000)
        prior=np.array([monthly.loc[(f'2013-{m:02}',species)] for m in range(1,13)])
        truth=np.array([monthly.loc[(f'2015-{m:02}',species)] for m in range(1,13)])
        for name,weights in [('uniform_calendar_days',np.array([calendar.monthrange(2015,m)[1]/365 for m in range(1,13)])),
                             ('2013_observed_emission_profile',prior/prior.sum())]:
            estimates=total*weights  # Deliberate oracle annual total isolates timing only.
            errors=estimates-truth
            rows.append(dict(pollutant=species,allocation=name,month_count=12,
                mae_t=float(abs(errors).mean()),max_abs_error_t=float(abs(errors).max()),
                annual_residual_t=float(errors.sum()),
                role='observed_2015_total_conditioned_timing_only_not_forecast',approved_for_model=False))
    return rows


def overlap_diagnostic(panel):
    # Two hypothetical controls on this real inventory; NOT two observed interventions.
    e=float(panel.loc[(panel.year==2013)&(panel.pollutant=='NOx'),'reported_emissions_kg'].iloc[0]/1000)
    a=policy('NOx',16,.5);b=replace(a,start_date='2014-07-02',end_date='2014-07-02')
    calculated,_=annual_call(e,2013,2015,'NOx',[a,b])
    return dict(role='hypothetical_overlap_stress_on_real_inventory',
        current_engine_reduction_pct=100*(1-calculated/e),
        disjoint_equal_emission_cohorts_reduction_pct=16.,
        same_half_same_control_deduplicated_reduction_pct=8.,
        source_partition_known=False,approved_for_model=False)


def coal17():
    # Paper Section 2.3: estimated annualized inventory, NOT June observed emissions.
    # Source inventory year 2013; reconstructed with 2014-2017 CleanSYS evidence.
    rows=[]
    for species,tonnes in [('NOx',19598.),('SOx',8471.),('NH3',1696.)]:
        p=policy(species,100,1.,'2017-06-01',end='2017-06-30',temporary=True)
        daily,_=simulate_period(inventory(tonnes,2013,species),empty_edges(),[LOCAL_KEY],[p],
                                '2017-06-01','2017-06-30',2013,species)
        delta=float(daily.period_emission_delta_tonnes.sum())
        np.testing.assert_allclose(delta,-tonnes*30/365,rtol=1e-12)
        assert daily.delta_pm25.isna().all()
        rows.append(dict(case_id='KR-COAL17',pollutant=species,source_inventory_tpy=tonnes,
            model_june_delta_t=delta,observed_june_delta_t=None,model_delta_pm25=None,
            study_chungnam_june_delta_pm25=-.25,source_species='SO2' if species=='SOx' else species,
            role='literature_inventory_schedule_replay_no_emission_truth_no_concentration_calibration',
            source_url='https://doi.org/10.5572/KOSAE.2020.36.1.048',source_locator='Sections 2.3 and 4',
            approved_for_model=False))
    return rows


def curve_checks(catalog):
    curve=RegionalResponseCurve.load(CURVE/'response_bundle.json')
    held=pd.read_csv(CURVE/'heldout_validation.csv',dtype={'sido_code':str})
    rows=[]
    for r in held.itertuples():
        result=curve.compare(0,float(r.reduction))
        value=next(x['delta_ug_m3'] for x in result['results'] if x['receptor_id']==r.sido_code)
        rows.append(dict(receptor_id=r.sido_code,reduction=r.reduction,predicted=value,
                         same_emulator_reference=r.reference_delta_ug_m3,error=value-r.reference_delta_ug_m3,
                         role='same_emulator_interpolation_not_real_policy_accuracy'))
    audits=[]
    for case in [*catalog['cases'],dict(case_id='KR-NAMJEJU-BIO-2014',name_ko='남제주 바이오중유 도입',
                 country_or_region='대한민국',location='제주 남제주 기력발전소',policy_family='fuel_switch',
                 evaluation_period='2013→2015',dependency_group='KR-NAMJEJU')]:
        effects=[e for e in catalog['effects'] if e['case_id']==case['case_id']]
        # Probe is only a scope test; 10% is not claimed as the observed intervention.
        region=({'KR-INC24':'28','KR-SEOUL25':'11','KR-COAL17':'42+44+48',
                 'KR-NAMJEJU-BIO-2014':'50'}.get(case['case_id']) or
                ('KR_ALL' if case['case_id'].startswith('KR-SM') else case['location']))
        sector=({'KR-COAL17':'Power','KR-NAMJEJU-BIO-2014':'Power',
                 'KR-INC24':'Industry'}.get(case['case_id']) or case['policy_family'])
        params=dict(source_region_id=region,source_sector=sector,
                    pollutant_mode='case_specific_species',period=case['evaluation_period'])
        try:
            curve.compare(0,.1,**params)
            raise AssertionError('Unsupported real case was accepted by bounded research curve')
        except ValueError as exc:
            reason=str(exc)
        audits.append(dict(case_id=case['case_id'],name=case['name_ko'],dependency_group=case['dependency_group'],
            effect_rows=len(effects),requested_source_region=region,requested_source_sector=sector,
            requested_period=case['evaluation_period'],curve_scope='unsupported',runtime_result=reason,
            emission_replay='conditional_plant_observation' if case['case_id']=='KR-NAMJEJU-BIO-2014' else
                            ('literature_inventory_schedule_only' if case['case_id']=='KR-COAL17' else 'inputs_not_matched'),
            missing_evidence='source-resolved baseline/activity/treatment implementation and matched counterfactual',
            causal_accuracy_scorable=False,approved_for_model=False))
    return rows,audits


def forecast_diagnostics():
    """Rerun saved target-free examples and re-score reused 2025 predictions."""
    import joblib
    from clicomap.pipeline.continuous_anchor_blend import predict
    freeze=json.loads((FORECAST/'freeze.json').read_text(encoding='utf-8'))
    for stamp in freeze['files'].values():
        path=ROOT/Path(stamp['source_file'])
        if path.name in {'additive_50_2025.joblib','additive_50_2025.parquet'}:
            if sha(path)!=stamp['sha256']:raise ValueError('Frozen forecast source changed')
    x=pd.read_parquet(FORECAST/'verification/inference_example_2025.parquet')
    assert 'pm25' not in x
    predicted=predict(joblib.load(FORECAST/'additive_50_2025.joblib'),x)
    saved=pd.read_parquet(FORECAST/'additive_50_2025.parquet')
    if saved.duplicated(['sgg_code','date']).any():raise ValueError('Duplicate forecast keys')
    comparison=predicted.merge(saved[['sgg_code','date','prediction','pm25']],on=['sgg_code','date'],
                               suffixes=('_rerun','_saved'),validate='one_to_one')
    assert len(comparison)==len(x)
    np.testing.assert_allclose(comparison.prediction_rerun,comparison.prediction_saved,rtol=1e-12,atol=1e-12)
    valid=saved.loc[saved.pm25.notna()].copy()
    if not np.isfinite(valid[['prediction','pm25','lower_95','upper_95']]).all().all():
        raise ValueError('Invalid forecast score cells')
    seasons=valid.date.dt.month.map({12:'winter',1:'winter',2:'winter',3:'spring',4:'spring',5:'spring',
                                    6:'summer',7:'summer',8:'summer',9:'autumn',10:'autumn',11:'autumn'})
    groups={'all':np.ones(len(valid),bool),'observed_ge_35':valid.pm25>=35,
            'rise_ge_20':valid.pm25-valid.pm_mean_01_20>=20,'fall_le_minus20':valid.pm25-valid.pm_mean_01_20<=-20,
            'Jeju':valid.sgg_code.astype(str).str.startswith('50')}
    groups.update({s:seasons==s for s in ['winter','spring','summer','autumn']})
    rows=[]
    for group,mask in groups.items():
        d=valid.loc[mask];err=d.prediction-d.pm25;old=d.cutoff_control_prediction-d.pm25
        rows.append(dict(year=2025,group=group,n=len(d),mae=float(abs(err).mean()),
            rmse=float(np.sqrt(np.mean(err**2))),bias=float(err.mean()),
            previous_model_mae=float(abs(old).mean()),coverage95=float(d.pm25.between(d.lower_95,d.upper_95).mean()),
            width95=float((d.upper_95-d.lower_95).mean()),
            role='reused_2025_diagnostic_not_independent_policy_effect_validation'))
    return rows,comparison,dict(requested_rows=len(saved),scored_rows=len(valid),
        missing_observation_rows=int(saved.pm25.isna().sum()),saved_model_replay_rows=len(comparison),
        saved_model_replay_max_abs_difference=float(abs(comparison.prediction_rerun-comparison.prediction_saved).max()),
        no_refit=True,independent_test=False,policy_effect_validated=False)


def build():
    OUT.mkdir(parents=True,exist_ok=True)
    files=[CASE/'annual_panel.csv',CASE/'emissions_unit_month.csv',CASE/'sources.json',CASE/'intervention.json',
           CATALOG,CURVE/'response_bundle.json',CURVE/'heldout_validation.csv',
           FORECAST/'additive_50_2025.parquet',FORECAST/'additive_50_2025.joblib',FORECAST/'freeze.json',
           FORECAST/'verification/inference_example_2025.parquet',
           ROOT/'clicomap/data/raw/model_case_audit_2026-09-24/coal_shutdown_2020.html',
           ROOT/'clicomap/data/raw/plant_replay_2026-09-24/kospo_bio_2014.html',
           *[ROOT/f'clicomap/scenarios/{n}.py' for n in ['regional','assessment','policy_schedule','response_curve']],
           *[ROOT/f'clicomap/pipeline/{n}.py' for n in ['continuous_anchor','continuous_anchor_blend']]]
    initial={str(p.relative_to(ROOT)).replace('\\','/'):sha(p) for p in files}
    manifest=json.loads((CASE/'manifest.json').read_text(encoding='utf-8'))
    for name in ['annual_panel.csv','emissions_unit_month.csv']:
        if sha(CASE/name)!=manifest[name]:raise ValueError('Namjeju replay source changed')
    panel=pd.read_csv(CASE/'annual_panel.csv')
    catalog=json.loads(CATALOG.read_text(encoding='utf-8'))
    annual=namjeju_annual(panel);monthly=namjeju_monthly(panel)
    curve,audits=curve_checks(catalog)
    forecasts,examples,forecast_check=forecast_diagnostics()
    tables={'namjeju_annual_scenarios.csv':annual,'namjeju_monthly_scenarios.csv':monthly,
            'outcome_fitted_shares_NOT_VALIDATION.csv':implied_shares(panel),
            'temporal_allocation_diagnostic.csv':allocation_diagnostic(panel),
            'coal17_schedule_replay.csv':coal17(),'curve_interpolation_replay.csv':curve,
            'case_eligibility.csv':audits,'forecast_2025_diagnostics.csv':forecasts,
            'forecast_saved_examples_replay.csv':examples}
    for name,rows in tables.items():save_csv(name,rows)
    errors=np.array([r['error'] for r in curve])
    checks=dict(annual_sensitivity_rows=len(annual),monthly_sensitivity_rows=len(monthly),
        observed_before_after_cases_compared=1,literature_input_schedule_cases=1,
        independent_causal_policy_cases=0,case_contracts_screened=len(audits),
        supported_real_case_concentration_contracts=0,
        interpolation_rows=len(curve),interpolation_heldout_scenarios=3,
        interpolation_mae=float(abs(errors).mean()),interpolation_max_abs_error=float(abs(errors).max()),
        forecast=forecast_check,model_refit=False,default_coefficients_changed=False,
        approved_for_model=False)
    save_json('validation.json',checks)
    save_json('experiment_design.json',dict(
        primary_comparison='Namjeju 2013 -> 2015; 2012 baseline and 2014 timing sensitivities',
        treatment_rate_source='KOSPO 2014-07-10 operator announcement; NOx 16%, SOx 70%; comparison conditions unverified',
        treatment_rates_pct=SPECIES_RATES,assumed_emission_shares=[0,.25,.5,.75,1],
        half_share_interpretation='illustration motivated by 100/200 MW, NOT a measured emission share',
        annual_activity_modes=['frozen_activity','observed_generation_conditioned_ex_post'],
        actual_unit_operation_date=None,milestone_date_sensitivity=['2014-06-27','2014-07-01','2014-07-10'],
        invalid_species_mapping_rejected='total_dust -> PM2.5',
        calibration_policy='outcome-fitted shares are diagnostic only; never reported as validation',
        coal_source='https://doi.org/10.5572/KOSAE.2020.36.1.048',
        coal_inventory_meaning='reconstructed annualized emissions; uniform June allocation is a new assumption, not observed reduction',
        forecast_scope='existing internal research model; not an audit of AirKorea official forecast accuracy',
        heldout_status='2025 reused diagnostic; no new independent observational or causal test set',
        approved_for_model=False))
    save_json('overlap_stress.json',overlap_diagnostic(panel))
    save_json('source_lineage.json',dict(input_sha256=initial,
        namjeju_sources=json.loads((CASE/'sources.json').read_text(encoding='utf-8')),
        catalog_sources=catalog['sources'],engine_adapter='isolated source cohort; mass only; not CAPSS/real geography',
        tested_model_commit='2930045',script_sha256=sha(Path(__file__))))
    if any(sha(ROOT/name)!=digest for name,digest in initial.items()):
        raise ValueError('Input or tested model changed during audit')
    save_json('manifest.json',{p.name:sha(p) for p in sorted(OUT.iterdir())
        if p.suffix in {'.csv','.json'} and p.name!='manifest.json'})
    return checks


if __name__=='__main__':
    print(json.dumps(build(),ensure_ascii=True,indent=2))
