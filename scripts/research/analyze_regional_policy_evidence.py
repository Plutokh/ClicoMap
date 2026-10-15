"""Reproducible regional context, weather association and evidence readiness."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import geopandas as gpd
import numpy as np
import pandas as pd
from clicomap.data_access.regional_policy_evidence import ROOT as EVIDENCE,load_combined_bundle
from clicomap.research_validation.regional_policy import qualified_annual,paired_annual_change,fiscal_profile,fixed_weather_explanation
from clicomap.research_validation.policy_reliability import checked_panel,weather_attribution


def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')


def main(output):
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    data=ROOT/'clicomap/data';processed=data/'processed'
    inputs={'observations':processed/'pm25_sgg_daily.parquet','weather':processed/'weather_sgg_daily.parquet',
        'boundary':data/'static/sgg.geojson','capss':processed/'capss_sector_yearly.parquet',
        'input_associations':ROOT/'data/input_dynamics/2026-10-14/associations.parquet',
        'conditional_lags':ROOT/'data/input_dynamics/2026-10-14/conditional_pm.parquet',
        'reviewed':EVIDENCE/'reviewed.json','legacy_reviewed':ROOT/'data/long_term_history/2026-10-15/reviewed.json'}
    hashes={k:dict(path=str(p.relative_to(ROOT)),sha256=digest(p)) for k,p in inputs.items()}
    geo=gpd.read_file(inputs['boundary']).to_crs(5179);centroids=geo.geometry.centroid
    targets=['41250','28260','11110'];neighbors=[]
    for region in targets:
        at=np.flatnonzero(geo.sgg_code.astype(str).eq(region))[0]
        distances=centroids.distance(centroids.iloc[at])/1000
        close=geo.loc[distances.gt(0)&distances.le(75)].assign(distance_km=distances).nsmallest(5,'distance_km')
        for row in close.itertuples():neighbors.append(dict(region=region,neighbor=str(row.sgg_code),distance_km=float(row.distance_km)))
    codes=sorted(set(targets+[r['neighbor'] for r in neighbors]))
    filters=[('sgg_code','in',codes)]
    panel,quality=checked_panel(pd.read_parquet(inputs['observations'],filters=filters),pd.read_parquet(inputs['weather'],filters=filters))
    fields=['pm25','wind_speed_mean_ms','pblh_m','precipitation_mm','temperature_2m_c']
    annual=qualified_annual(panel,fields)
    annual.to_csv(output/'annual_context.csv',index=False,lineterminator='\n')
    daily=[];importance=[];failures=[];fixed_models=[]
    for region in codes:
        local=panel.loc[panel.sgg_code.eq(region)]
        receipt,prediction=fixed_weather_explanation(local)
        fixed_models.append(dict(sgg_code=region,**receipt));daily.append(prediction.assign(sgg_code=region))
        for year in (2021,2022,2023,2024,2025):
            try:
                _, factors, prediction=weather_attribution(local,year)
            except ValueError as exc:
                failures.append(dict(region=region,year=year,reason=str(exc)));continue
            importance.append(factors.assign(sgg_code=region,year=year))
    explained=pd.concat(daily,ignore_index=True)
    terms=['observed','same_calendar_mean_weather','weather_sum','unexplained_residual']
    changes=[]
    for region in codes:
        local=explained.loc[explained.sgg_code.eq(region)]
        for year in (2023,2024,2025):
            changes.append(dict(sgg_code=region,**paired_annual_change(local,year,terms)))
    changed=pd.DataFrame(changes);changed.to_csv(output/'annual_changes.csv',index=False,lineterminator='\n')
    pd.concat(importance,ignore_index=True).to_csv(output/'weather_associations.csv',index=False,lineterminator='\n')
    nearby=[]
    for region in targets:
        selected=[r['neighbor'] for r in neighbors if r['region']==region]
        for year in (2023,2024,2025):
            rows=changed.loc[changed.sgg_code.isin(selected)&changed.year.eq(year)]
            nearby.append(dict(region=region,year=year,neighbor_count=len(selected),
                **{f+'_change':float(rows[f+'_change'].mean()) if len(rows)==len(selected) and rows[f+'_change'].notna().all() else None for f in terms},
                untreated_control_verified=False,policy_spillover_ug_m3=None))
    pd.DataFrame(nearby).to_csv(output/'neighbor_context.csv',index=False,lineterminator='\n')
    capss=pd.read_parquet(inputs['capss'],filters=filters)
    capss=capss.loc[capss.quality_flag.eq('observed') & ~capss.is_interpolated].copy()
    capss.groupby(['sgg_code','year','sector'])[['nox_tpy','sox_tpy','pm25_tpy','voc_tpy','nh3_tpy']].sum(min_count=1).reset_index().to_csv(output/'emissions_context.csv',index=False,lineterminator='\n')
    for label in ('input_associations','conditional_lags'):
        frame=pd.read_parquet(inputs[label]);column='region' if 'region' in frame else 'sgg_code'
        frame.loc[frame[column].astype(str).isin(targets)].to_csv(output/(label+'.csv'),index=False,lineterminator='\n')
    bundle=load_combined_bundle();rows=bundle['records']
    fiscal=[dict(case_id='incheon_seo_industry',region='28260',source_id='seo_2025',**fiscal_profile(
        [r for r in rows if r['case_id']=='incheon_seo_industry'],year)) for year in (2023,2024)]
    save(output/'cost_profiles.json',dict(profiles=fiscal,auto_apply=False,
        research_reference='https://ppp.worldbank.org/public-private-partnership/sites/ppp.worldbank.org/files/2022-05/Handbook-Economic-Analysis-Investment-Operations.pdf',
        existing_social_time_rates='data/policy_reliability/2026-10-13/social_cost_rates.json',
        rationale='Annual whole-program public payments have no matched marginal unit denominator. Subsidies transfer purchasing power; financing shares do not identify gross resource costs.'))
    save(output/'fixed_weather_models.json',fixed_models)
    readiness=dict(version=1,targets=targets,context_region_count=len(codes),quality=quality,failures=failures,
        relation_windows=dict(correlation_observation_start='2018-01-01',correlation_observation_end='2025-12-31',
            calendar_adjustment_fit_end='2023-12-31',conditional_coefficient_fit_end='2023-12-31'),
        neighbors=neighbors,policy_effect_validated=False,causal_estimate_ug_m3=None,
        gates=[dict(stage='regional_collection',status='partial',reason='서울 광역과 동두천·과거 인천 서구 공식 실적 연결. 동두천 실지출·모든 지역 시설별 준공일은 미확보.'),
            dict(stage='effect_attribution',status='descriptive_only',reason='정확한 가동 시작·집행 강도·미시행 비교집단이 없어 정책효과와 파급효과는 산정하지 않음. 기상 조건부 설명과 주변 연간 변화만 계산.'),
            dict(stage='v4_new_holdout',status='source_check_pending',reason='기존 2026 1~2월은 이미 평가한 기간. 3월 이후 공식 관측·55개 입력·황사 및 역외자료를 동일조건으로 확보해야 함.'),
            dict(stage='policy_cost',status='partial',reason='인천 서구 연도별 구비와 공공 집행은 계산. 동일 지급대상 분모·총자원비·시간/생산손실 미확보로 대당 단가와 전체 사회비용은 미산정.')],
        limitations=['전년 변화 분해는 2018~2020 학습·2021 선택 후 2021까지 재학습한 고정 모형으로 2022~2025를 설명. 연도별 재학습·중심 기준 변화가 섞이지 않음. 인과 기여율이 아님.',
            '별도 요인 중요도 표는 이전 연도까지 학습하는 연도별 진단이며 고정 모형 변화 분해와 다른 모형임.',
            '전년 대비는 윤일을 제외한 동일 월일·동일 완전 사례를 사용. 유효 대응일 75% 미만이면 차이를 숨김. 공식 연평균 인증 기준이 아님.',
            '주변은 75km 이내 가장 가까운 중심점 최대5곳. 미시행 대조군이나 검증된 풍하 수송망이 아님.',
            '서울 시행은 도시 전체, 11110 농도·기상은 종로구 맥락. 서울 효과로 외삽하지 않음.',
            'CAPSS는 2018~2023 배출 인벤토리. 2024·2025 결측은 외삽하지 않으며 지원사업 감축 실측치가 아님.',
            '상관·시차 탐색은2018~2025관측 전체,달력 보정 적합과 다변량 계수 학습은2023년까지. 2024~2025도 포함한 기술 탐색이며 정책 반응계수나 독립 예측평가로 부르지 않음.'])
    spring=ROOT/'data/pm_v4_spring_validation/2026-10-15/evaluation.json'
    if spring.exists():
        spring_meta=json.loads(spring.read_text(encoding='utf-8'))
        readiness['gates'][2].update(status='new_period_evaluated_not_operational',reason=
            f'새2026년3~4월61일·250지역 중 {spring_meta["eligible_region_days"]}개 동일 유효 지역·일에서 동결 v4/보완을 비교. 고농도·급등 범위 90% 목표 미달, 누락 요인 추가·운영 검증은 남음.')
        hashes['spring_evaluation']=dict(path=str(spring.relative_to(ROOT)),sha256=digest(spring))
        inputs['spring_evaluation']=spring
    save(output/'readiness.json',readiness)
    names=['annual_context.csv','annual_changes.csv','weather_associations.csv','neighbor_context.csv',
        'emissions_context.csv','input_associations.csv','conditional_lags.csv','cost_profiles.json','readiness.json','fixed_weather_models.json']
    manifest=dict(version=1,inputs=hashes,outputs={n:digest(output/n) for n in names},
        producing_code={str(p.relative_to(ROOT)):digest(p) for p in [Path(__file__),ROOT/'clicomap/research_validation/regional_policy.py',ROOT/'clicomap/research_validation/policy_reliability.py']})
    if any(digest(inputs[k])!=v['sha256'] for k,v in hashes.items()):raise ValueError('Input changed during analysis')
    save(output/'analysis_manifest.json',manifest)
    print(json.dumps(dict(regions=len(codes),annual_rows=len(annual),paired_changes=len(changes),failures=failures),ensure_ascii=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser(__doc__);parser.add_argument('--output',type=Path,default=EVIDENCE)
    main(parser.parse_args().output)
