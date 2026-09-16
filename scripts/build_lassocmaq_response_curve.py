"""Fit and audit a local 17-province curve from seven public model scenarios."""
from pathlib import Path
import sys,json,hashlib,re
from importlib.metadata import version
import numpy as np
import pandas as pd
import rdata

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.build_lassocmaq_geography import polygon_call
from clicomap.scenarios.response_curve import RegionalResponseCurve

RAW=ROOT/'clicomap/data/raw/lassocmaq_pilot_v1'
OUT=ROOT/'clicomap/data/processed/lassocmaq_pilot_v2'
RATES=[0,.05,.1,.15,.2,.25,.3]
KNOTS=[0,.1,.2,.3]
HOLDOUT=[.05,.15,.25]

def build():
    OUT.mkdir(parents=True,exist_ok=True)
    protocol=json.loads((ROOT/'examples/lassocmaq_pilot_v1.json').read_text(encoding='utf-8'))
    assert protocol['construction_reductions']==KNOTS and protocol['heldout_reductions']==HOLDOUT
    assert protocol['engineering_mae_target_ug_m3']==.1 and protocol['engineering_p90_target_ug_m3']==.25
    assert protocol['material_difference_ug_m3']==.5
    weights=pd.read_csv(OUT/'province_grid_weights.csv',dtype={'sido_code':str})
    geo=json.loads((OUT/'geography_audit.json').read_text(encoding='utf-8'))
    coverage=pd.read_csv(OUT/'province_coverage.csv',dtype={'sido_code':str})
    index=pd.read_csv(OUT/'source_grid_index.csv')
    baseline_map=polygon_call(ROOT/'clicomap/data/raw/lassocmaq_public_map_v1/baseline_messages.jsonl')
    geom_hash=hashlib.sha256(json.dumps(baseline_map[0],sort_keys=True).encode()).hexdigest()
    grids=[];profiles=[];source_files=[]
    for rate in RATES:
        tag=f'chungnam_industry_r{round(rate*100):02d}'
        path=RAW/f'{tag}.rds'
        receipt=json.loads(path.with_suffix('.rds.source.json').read_text())
        digest=hashlib.sha256(path.read_bytes()).hexdigest();assert digest==receipt['sha256']
        obj=rdata.read_rds(path);x=obj['pm']
        assert x.shape==(5494,24,123) and np.isfinite(x).all() and (x>=0).all()
        mean=x.mean((1,2));grids.append(mean)
        profile=dict(reduction=rate,values=x.size,missing=0,negative=0,sha256=digest)
        if rate:
            csv=RAW/f'{tag}.csv'
            frame=pd.read_csv(csv).set_index('Region')
            expected=pd.DataFrame(1.0,index=frame.index,columns=frame.columns)
            expected.loc['Chungnam','Industry']=1-rate
            assert frame.shape==(17,7) and frame.index.is_unique
            assert np.allclose(frame,expected,rtol=0,atol=1e-12)
            if 'input_sha256' in receipt:
                assert hashlib.sha256(csv.read_bytes()).hexdigest()==receipt['input_sha256']
        if 'map_messages_file' in receipt:
            args=polygon_call(ROOT/receipt['map_messages_file'])
            assert args[1]==baseline_map[1]
            assert hashlib.sha256(json.dumps(args[0],sort_keys=True).encode()).hexdigest()==geom_hash
            rounded=np.array([float(v.rsplit('Value: ',1)[1]) for v in args[6]])
            maxerr=float(np.max(np.abs(rounded-mean)))
            assert maxerr<=.05000001
            profile['map_rounding_match_count']=5494
            profile['map_rds_max_abs_difference']=maxerr
        profiles.append(profile);source_files.append(dict(path=str(path.relative_to(ROOT)),sha256=digest))
        del obj,x
    matrix=np.column_stack(grids)
    assert len({p['sha256'] for p in profiles})==7
    np.savez_compressed(OUT/'grid_scenario_means.npz',reductions=RATES,mean_ug_m3=matrix)
    regions=weights[['sido_code','sido_name']].drop_duplicates().sort_values('sido_code')
    regional=[]
    for _,region in regions.iterrows():
        w=weights.loc[weights.sido_code==region.sido_code]
        regional.append(w.weight.to_numpy() @ matrix[w.export_grid_index_1based.to_numpy()-1])
    regional=np.asarray(regional)
    delta=regional-regional[:,[0]]
    records=[]
    for i,(_,reg) in enumerate(regions.iterrows()):
        for j,rate in enumerate(RATES):
            records.append(dict(sido_code=reg.sido_code,sido_name=reg.sido_name,
                reduction=rate,mean_ug_m3=regional[i,j],delta_ug_m3=delta[i,j],
                scenario_role='construction' if rate in KNOTS else 'heldout'))
    pd.DataFrame(records).to_csv(OUT/'province_response_all_rates.csv',index=False)
    knot_ix=[RATES.index(r) for r in KNOTS];held_ix=[RATES.index(r) for r in HOLDOUT]
    fit=delta[:,knot_ix]
    coefficients=[]
    for i,(_,reg) in enumerate(regions.iterrows()):
        for j in range(len(KNOTS)-1):
            coefficients.append(dict(sido_code=reg.sido_code,sido_name=reg.sido_name,
                reduction_start=KNOTS[j],reduction_end=KNOTS[j+1],
                delta_at_start_ug_m3=fit[i,j],
                slope_ug_m3_per_reduction_percentage_point=(fit[i,j+1]-fit[i,j])/((KNOTS[j+1]-KNOTS[j])*100)))
    pd.DataFrame(coefficients).to_csv(OUT/'segment_coefficients.csv',index=False)
    estimate=np.asarray([np.interp(HOLDOUT,KNOTS,row) for row in fit])
    actual=delta[:,held_ix];errors=estimate-actual
    validation_records=[]
    for i,(_,reg) in enumerate(regions.iterrows()):
        for j,rate in enumerate(HOLDOUT):
            validation_records.append(dict(sido_code=reg.sido_code,sido_name=reg.sido_name,
                reduction=rate,reference_delta_ug_m3=actual[i,j],
                predicted_delta_ug_m3=estimate[i,j],error_ug_m3=errors[i,j]))
    pd.DataFrame(validation_records).to_csv(OUT/'heldout_validation.csv',index=False)
    per_scenario=[]
    for j,rate in enumerate(HOLDOUT):
        ae=np.abs(errors[:,j]);material=np.abs(actual[:,j])>=.5
        per_scenario.append(dict(reduction=rate,mae_ug_m3=float(ae.mean()),p90_abs_error_ug_m3=float(np.quantile(ae,.9)),
            max_abs_error_ug_m3=float(ae.max()),material_sign_case_count=int(material.sum()),
            material_sign_agreement=float(np.mean(np.sign(estimate[material,j])==np.sign(actual[material,j]))) if material.any() else None))
    cn=list(regions.sido_code).index('44')
    passed=all(v['mae_ug_m3']<=.1 and v['p90_abs_error_ug_m3']<=.25 for v in per_scenario) and np.max(np.abs(errors[cn]))<=.25
    rank_cases=[]
    for i,(_,reg) in enumerate(regions.iterrows()):
        for left in range(len(HOLDOUT)):
            for right in range(left+1,len(HOLDOUT)):
                d=actual[i,right]-actual[i,left]
                if abs(d)>=.5:rank_cases.append(bool(np.sign(d)==np.sign(estimate[i,right]-estimate[i,left])))
    validation=dict(reference='same public LassoCMAQ emulator; not raw CMAQ or observations',
        split_unit='entire reduction scenario',fit_scenarios=KNOTS,heldout_scenarios=HOLDOUT,
        receptor_count=17,heldout_comparison_count=51,
        interpolation_targets_passed=bool(passed),per_scenario=per_scenario,
        max_abs_error_by_receptor_ug_m3={rid:float(np.max(np.abs(errors[i]))) for i,rid in enumerate(regions.sido_code)},
        material_threshold_ug_m3=.5,material_rank_case_count=len(rank_cases),
        material_rank_agreement=float(np.mean(rank_cases)) if rank_cases else None,
        zero_eligible_cases_means='not_evaluable_not_passed',
        total_value_count=sum(p['values'] for p in profiles),profiles=profiles,
        raw_ctm_validation=False,observational_validation=False,confidence_interval=None)
    validation['runtime_versions']={name:version(name) for name in ['rdata','numpy','pandas','geopandas','shapely','pyproj','websockets']}
    bundle=dict(schema_version='regional_response_curve_research_v1',bundle_id='lassocmaq_chungnam_industry_four_month_v2',
        status='research_interpolation_checked' if passed else 'research_interpolation_failed',
        source_region_id='44',source_region_name='충청남도',source_sector='Industry',
        pollutant_mode='source_model_sector_bundle',period='source_model_representative_four_months',
        construction_reductions=KNOTS,receptor_ids=regions.sido_code.tolist(),receptor_names=regions.sido_name.tolist(),
        coverage_fraction_by_receptor={row.sido_code:min(float(row.coverage_fraction),1.0) for row in coverage.itertuples()},
        delta_ug_m3=fit.tolist(),baseline_concentrations_ug_m3=regional[:,0].tolist(),
        decision_difference_ug_m3=.5,validation=validation,production_enabled=False,
        external_contact_policy='forbidden_by_user',source_files=source_files,
        geography=geo,conditions=[
            '충남 도 전체의 공개 모형 Industry 배출 묶음만 비례 조정. 특정 시군구·사업장 또는 NOx 단독 저감이 아님.',
            '공개 모형의 대표4개월 조건 평균. 미래 예보·완전한 연평균·현재 배출재고의 효과로 전용하지 않음.',
            '프로젝트 행정경계와 격자의 교차 면적 가중 평균. 경북 동쪽 도서 일부 제외; 인구 가중 아님.',
            '보간 검증은 동일 공개 축약모형 기준. 실제 정책효과 신뢰구간이나 원 CMAQ 독립 검증이 아님.',
            '논문상2015재고·2017기상. 공개 배포 모델의 별도 버전 식별자는 제공되지 않음.'])
    (OUT/'response_bundle.json').write_text(json.dumps(bundle,ensure_ascii=False,indent=2),encoding='utf-8')
    (OUT/'curve_validation.json').write_text(json.dumps(validation,ensure_ascii=False,indent=2),encoding='utf-8')
    if passed:
        example=RegionalResponseCurve(bundle).compare(.1,.3)
        (OUT/'example_reference10_alternative30.json').write_text(json.dumps(example,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:validation[k] for k in ['interpolation_targets_passed','per_scenario','material_rank_case_count','total_value_count']},ensure_ascii=False,indent=2))
    print(pd.DataFrame(records).query("sido_code=='44'").to_string(index=False))
    return bundle

if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8');build()
