"""Post-hoc error co-occurrence and paired whole-date block uncertainty."""
import argparse,json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import numpy as np
import pandas as pd
from clicomap.data_access.paths import REPOSITORY,DataPaths
from clicomap.data_access.replay_predictions import digest,code_digest
from clicomap.data_access.v4_replay import load_bundle,ROOT
from clicomap.research_validation.v4_revision import groups


def main():
    parser=argparse.ArgumentParser(__doc__);parser.add_argument('--output',type=Path,default=ROOT/'diagnostics');args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True);data=DataPaths.from_environment().data_root;meta=load_bundle(data)
    q=pd.read_parquet(ROOT/'predictions.parquet').query('test_year==2025').copy()
    inputs=meta['point_stage']['input_hashes'];features=pd.read_parquet(data/inputs['features']['path'])
    state=pd.read_parquet(data/inputs['intraday']['path'])
    fields=['sgg_code','date','pblh_m','wind_speed_mean_ms','pm_upwind_lag1','pm_neighbor_lag1','pm_lag1']
    features=features[fields].merge(state[['sgg_code','date','state_pm_late6_lag1','state_no2_day_lag1']],on=['sgg_code','date'],how='left',validate='one_to_one')
    features['late_gap']=features.state_pm_late6_lag1-features.pm_lag1
    train=features.loc[features.date.dt.year.between(2019,2024)]
    joined=q[['sgg_code','date','pm25','v4','selected','v4_static_lower','v4_static_upper']].merge(features,on=['sgg_code','date'],how='left',validate='one_to_one')
    joined['outside_v4_range']=~joined.pm25.between(joined.v4_static_lower,joined.v4_static_upper)
    specs=[('late_gap','전날 늦은 농도−일평균','전일 확정 관측',.9,'above'),
        ('state_no2_day_lag1','전날 NO₂','전일 확정 관측',.9,'above'),('pm_upwind_lag1','전날 바람 상류 농도','전일 확정 관측',.9,'above'),
        ('pm_neighbor_lag1','전날 주변 농도','전일 확정 관측',.9,'above'),('pblh_m','당일 낮은 혼합 높이','당일 확정 재분석',.1,'below'),
        ('wind_speed_mean_ms','당일 낮은 풍속','당일 확정 재분석',.1,'below')]
    contrasts=[]
    for field,label,availability,quantile,direction in specs:
        threshold=joined.sgg_code.map(train.groupby('sgg_code')[field].quantile(quantile))
        flag=joined[field].gt(threshold) if direction=='above' else joined[field].lt(threshold)
        valid=joined[field].notna()&threshold.notna()
        for outside in [False,True]:
            mask=valid&joined.outside_v4_range.eq(outside)
            contrasts.append(dict(field=field,label=label,availability=availability,outside_v4_range=outside,
                valid_region_days=int(mask.sum()),flag_rate=float(flag[mask].mean()),threshold_quantile=quantile,threshold_years='2019-2024'))
    pd.DataFrame(contrasts).to_csv(args.output/'error_signals.csv',index=False,encoding='utf-8-sig',lineterminator='\n')
    rng=np.random.default_rng(1926);uncertainty=[]
    dates=pd.date_range('2025-01-01','2025-12-31');n=len(dates)
    for group in ['all','high_35','abrupt_10','high_abrupt']:
        rows=q.loc[groups(q)[group]].copy();rows['before']=(rows.pm25-rows.v4).abs();rows['after']=(rows.pm25-rows.selected).abs()
        daily=rows.groupby('date').agg(before=('before','sum'),after=('after','sum'),n=('pm25','size')).reindex(dates,fill_value=0)
        delta=float((daily.after.sum()-daily.before.sum())/daily.n.sum())
        for block in [7,14,28]:
            draws=[]
            for _ in range(1000):
                starts=rng.integers(0,n,size=int(np.ceil(n/block)));index=(starts[:,None]+np.arange(block))%n;sample=daily.iloc[index.ravel()[:n]]
                if sample.n.sum():draws.append(float((sample.after.sum()-sample.before.sum())/sample.n.sum()))
            lo,hi=np.quantile(draws,[.025,.975]);uncertainty.append(dict(group=group,block_days=block,replicates=1000,
                delta_mae=delta,low_95=float(lo),high_95=float(hi),region_days=len(rows)))
    pd.DataFrame(uncertainty).to_csv(args.output/'paired_uncertainty.csv',index=False,encoding='utf-8-sig',lineterminator='\n')
    receipt=dict(version=1,classification='post_hoc_diagnostic_not_candidate_selection',prediction_ledger_sha256=digest(ROOT/'predictions.parquet'),
        source_code_sha256={Path(__file__).relative_to(REPOSITORY).as_posix():code_digest(Path(__file__))},
        input_hashes=inputs,outputs={p.name:digest(p) for p in args.output.glob('*.csv')},
        limitations=['同날짜 전체 지역을 함께 재표본화한 원형 날짜 블록 부트스트랩입니다. 학습모형·후보 선택·관측 수정의 불확실성은 포함하지 않습니다.',
        '상위·하위 경계 초과 빈도는 오차와 신호의 동반 관계입니다. 누락 원인·물리적 기여율·정책효과를 확정하지 않습니다.',
        '시차 입력·가스·상류 농도는 기존 v4에도 일부 포함됩니다. 새로운 변수 발견으로 부르지 않습니다.'])
    (args.output/'manifest.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8')
    print(pd.DataFrame(uncertainty).query('block_days==14').to_string(index=False))


if __name__=='__main__':main()
