"""Freeze calendars and model recipes before new forecast collection or fitting."""
from datetime import date,datetime,timedelta,timezone
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
DIRECTORY=ROOT/'data/weather_fusion/2026-11-05'


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def calendar(first,last,step):
    a,b=date.fromisoformat(first),date.fromisoformat(last)
    return [(a+timedelta(days=i)).isoformat() for i in range(0,(b-a).days+1,step)]


def register():
    import sklearn
    from scripts.research.adapt_timestral_pm25 import SOURCE_REV,WEIGHTS_SHA,CONFIG_SHA
    excluded=[f'2025-{m:02d}-15' for m in range(1,13)]+['2026-05-02']
    outer2026=[d for d in calendar('2026-01-04','2026-10-31',8) if d not in excluded]
    splits=dict(train=calendar('2023-01-04','2023-12-31',4),selection=calendar('2024-01-04','2024-06-30',8),
        calibration=calendar('2024-07-01','2024-12-31',2),
        outer_2025=[d for d in calendar('2025-01-04','2025-12-31',8) if d not in excluded],
        outer_2026_Jan_Apr=[d for d in outer2026 if d<'2026-05-01'],outer_2026_May_Oct=[d for d in outer2026 if d>='2026-05-01'])
    models={
        'persistence':dict(family='last_PM_observation',weather=None),
        'timestral_pm':dict(family='frozen_Timestral28M',weather=None),
        'timestral_known_coarse':dict(family='frozen_Timestral28M',weather='1p00',known=['temperature_c','wind_speed_ms'],past_delay_hours=0),
        'timestral_known_fine':dict(family='frozen_Timestral28M',weather='0p25',known=['temperature_c','wind_speed_ms'],past_delay_hours=0),
        'timestral_known_both':dict(family='frozen_Timestral28M',weather='both',known=['temperature_c','wind_speed_ms'],past_delay_hours=0),
        'timestral_known_fine_delay48':dict(family='frozen_Timestral28M',weather='0p25',known=['temperature_c','wind_speed_ms'],past_delay_hours=48),
        'ridge_pm':dict(family='ridge_point',weather=None),
        'ridge_both':dict(family='ridge_point',weather='both'),
        'hgb_pm':dict(family='hist_gradient_quantiles',weather=None),
        'hgb_coarse':dict(family='hist_gradient_quantiles',weather='1p00'),
        'hgb_fine':dict(family='hist_gradient_quantiles',weather='0p25'),
        'hgb_both':dict(family='hist_gradient_quantiles',weather='both')}
    protocol=dict(version='pm_future_weather_fusion_v1',registered_at=datetime.now(timezone.utc).isoformat(),splits=splits,
        diagnostic_previously_weather_inspected=excluded,calendar_selection='Fixed4day train/8day selection and outer/2day calibration grid; rotates weekdays, never chosen by target concentration or forecast error',
        geography='Same frozen25Seoul districts; shared weather reference is not25independent weather observations',
        retrospective=True,outer_periods_previously_inspected=True,new_blind_holdout=False,pretraining_overlap_verified=False,
        forecast_input=dict(origin='Previous calendar day06UTC',cutoff='Target00KST',valid='Target09KST only (lead18h)',resolutions={'1p00':1.,'0p25':.25},
            fields=['pressure_hpa','temperature_c','dewpoint_c','u10_ms','v10_ms','pblh_m'],derived=['wind_speed_ms','dewpoint_depression_c','ventilation_10m_pblh_proxy'],
            proxy='Nearest grid point around Seoul37.5667N126.9667E; wind10m*pblh is a predictive proxy, not actual layer-mean ventilation or causal chemistry'),
        nwp_collection=dict(total_grib_bytes=2*1024**3,case_grib_bytes=16*1024**2,message_bytes=4*1024**2,metadata_response_bytes=2*1024**2,workers=4,
            missing_rule='Require all registered forecast dates/fields before fitting; report source failures without replacing dates using outcomes'),
        station_context=dict(station='KSI0000RKSL',source_station='ICAO-RKSL',source='NOAA GHCNh v1.1PSV',
            reused_years=[2022,2023,2024,2025],new_year=2026,new_url='https://www.ncei.noaa.gov/oa/global-historical-climatology-network/hourly/access/by-year/2026/psv/GHCNh_KSI0000RKSL_2026.psv',max_bytes=16*1024**2,
            fields=['temperature_c','wind_speed_ms'],qualification='Existing source223/QC1/FM12 measurement admission; exact09KST reports, no interpolation or time-shift substitution',
            known_covariates='96past daily09KST qualified observations plus target09KST archived NWP in the horizon; same variables/units, explicitly different station/grid provenance',
            delay48='Mask past reports whose physical report time+assumed48h exceeds target00KST; never shift report labels or alter forecast horizon',
            publication_time_verified=False),
        pm_context=dict(days=96,eligibility='Observed target and prior-day PM are required, same paired cases for every method; retain other missing past PM/calendar gaps',
            publication_time_verified=False,features='Frozen pm_autoregressive.features lag/calendar design; region categorical for trees/onehot for ridge; no target-day observed meteorology'),
        models=models,fit=dict(train_split='train only',sklearn=sklearn.__version__,seed=80,
            tree=dict(max_iter=100,max_leaf_nodes=15,min_samples_leaf=80,l2_regularization=1.,early_stopping=False,random_state=80),
            quantiles=[.05,.5,.95],ridge_alpha=100.,ridge_imputation='Training-only finite median +missing indicators; training-only scaling; fixed25region onehot',
            tree_missing='Native missing-value branches; no weather completeness filtering',nonnegative=True,quantile_crossing_repair='min/max of q05/q50/q95, point=max(0,q50)'),
        timestral=dict(source=SOURCE_REV,weights_sha256=WEIGHTS_SHA,config_sha256=CONFIG_SHA,parameter_updates=False,device='cpu',threads=6,batch=32,
            levels=[.05,.5,.95],known_support='Pinned config layer schedule supports_known_covariates; cannot fabricate a past PBL history, so native known inputs use only temperature/wind',
            cached_control='Reused calibration/query PM-only native outputs must match the new PM contexts and24evenly indexed live replay outputs before reuse'),
        selection=dict(split='selection',quantile_candidates=['timestral_known_coarse','timestral_known_fine','timestral_known_both','hgb_coarse','hgb_fine','hgb_both'],
            reference='timestral_pm',rule='Among candidates with rawMAE<=1.05*reference, observed>35 range coverage>=reference, raw interval score<=reference, choose minimum raw interval score (then listed order). Require>=3high-event dates; otherwise retain reference.',
            ridge='Point-only ridge/persistence are cost baselines, excluded from raw-quantile selector',refit_after_selection=False),
        calibration=dict(split='calibration',rule='Per-region nonnegative CQR padding using max(lower-y,y-upper,0), rank ceil((n+1)*0.9), minimum60distinct valid calendar days. Ridge/persistence start with a point interval.',alpha=.1,
            stress_same_rule=True,exchangeability_verified=False,conditional_high_coverage_guaranteed=False),
        evaluation=dict(periods=['outer_2025','outer_2026_Jan_Apr','outer_2026_May_Oct'],
            metrics=['MAE','RMSE','bias','underprediction_rate','coverage','mean_width','interval_score_alpha0.1'],
            subsets=['all','frozen districtP80 through2023','observed>35','previous<=35 to observed>35 onset'],
            separate_diagnostic=excluded,uncertainty=dict(joint_date_blocks=16,repeats=1000,seed=80,spatial_rows_not_independent=True),
            promotion='No automatic default change. A selected candidate needs nonworse high coverage and lower interval score on every outer period with>=5distinct high-event dates; require paired date-bootstrap95% bounds to support the joint direction, otherwise insufficient evidence.'),
        cost=dict(threads=6,queries=24,warmups=2,repeats=3,selection='Evenly indexed query dates, no error-based choice',
            model_only='Prepared inputs/model, three quantiles together; exclude data/source audit/feature construction/LLM/UI',separate_end_to_end=True),
        no_model_promotion=True,policy_causality_validated=False,
        references=['https://github.com/mistralai/timestral/','https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.HistGradientBoostingRegressor.html','https://arxiv.org/abs/1905.03222'],
        source_snapshots={str(p.relative_to(ROOT)):digest(p) for p in [ROOT/'data/gfs_seasonal_inputs/2026-11-05/collection.json',ROOT/'data/gfs_forecast_case/2026-11-04/collection.json',
            ROOT/'data/timestral_covariates/2026-11-04/study.json',ROOT/'clicomap/research_validation/pm_autoregressive.py',ROOT/'clicomap/planning/ghcnh_reference.py']})
    DIRECTORY.mkdir(parents=True,exist_ok=True)
    with (DIRECTORY/'protocol.json').open('x',encoding='utf-8',newline='\n') as f:json.dump(protocol,f,ensure_ascii=False,indent=2);f.write('\n')
    definitions=DIRECTORY/'definitions';definitions.mkdir(exist_ok=True)
    with (definitions/'registration-producer-v1.py').open('xb') as f:f.write(Path(__file__).read_bytes())
    print(json.dumps({k:len(v) for k,v in splits.items()}),flush=True)


if __name__=='__main__':register()
