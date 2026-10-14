"""Package audited v4 comparison without changing frozen research artifacts."""
import argparse,json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import pandas as pd
from clicomap.data_access.replay_predictions import digest,code_digest
from clicomap.data_access.paths import REPOSITORY
from clicomap.research_validation.v4_revision import groups,point_metrics,range_metrics


def main():
    parser=argparse.ArgumentParser(__doc__);parser.add_argument('--source',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    meta=json.loads((args.source/'evaluation.json').read_text(encoding='utf-8'))
    for name,item in meta['outputs'].items():
        if digest(args.source/name)!=item['sha256']:raise ValueError('Calibration output differs')
    q=pd.read_parquet(args.source/'predictions.parquet')
    columns=['sgg_code','date','pm25','v4','revision','selected','pm_lag1','state_pm_late6_lag1','test_year','train_end','training_p80']
    columns += [name for name in q if name.startswith(('v4_static_','v4_context_','v4_calibration_','revision_static_','revision_context_','revision_calibration_'))]
    q[columns].to_parquet(args.output/'predictions.parquet',index=False)
    (args.output/'metrics.csv').write_bytes((args.source/'metrics.csv').read_bytes())
    local=[]
    for (year,region),frame in q.groupby(['test_year','sgg_code']):
        for group,mask in groups(frame).items():
            for point in ['v4','selected']:
                base='v4' if point=='v4' or meta['selected_point']=='v4' else 'revision'
                local.append(dict(test_year=int(year),sgg_code=region,group=group,model=point)|point_metrics(frame.loc[mask],point)|
                    range_metrics(frame.loc[mask],point,base+'_context_lower',base+'_context_upper'))
    pd.DataFrame(local).to_csv(args.output/'regional_metrics.csv',index=False,encoding='utf-8-sig',lineterminator='\n')
    # Retain complete development comparisons, including unsuccessful lag inputs.
    points=Path(args.source.parent/'refined/point_predictions.parquet')
    if digest(points)!=meta['point_ledger_sha256']:raise ValueError('Development ledger differs')
    development=pd.read_parquet(points).query('test_year<2025')
    rows=[]
    for year,frame in development.groupby('test_year'):
        for group,mask in groups(frame).items():
            for point in ['v4',*meta['point_stage']['candidates']]:
                rows.append(dict(test_year=int(year),group=group,model=point)|point_metrics(frame.loc[mask],point))
    pd.DataFrame(rows).to_csv(args.output/'development_metrics.csv',index=False,encoding='utf-8-sig',lineterminator='\n')
    meta.update(version='pm_v4_revision_v1',production_enabled=False,policy_effect_validated=False,
        source_code_sha256={**meta['point_stage']['source_code_sha256'],**meta['source_code_sha256'],
          Path(__file__).relative_to(REPOSITORY).as_posix():code_digest(Path(__file__))},
        references=[dict(title='원본 v4 사양·동일 조건',url='https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.HistGradientBoostingRegressor.html'),
          dict(title='시간 순서를 지킨 검증',url='https://scikit-learn.org/stable/modules/cross_validation.html#time-series-split')],
        limitations=['시차·누락 입력 후보는 개발자료에서 이득을 확인하지 못해 최종 입력에 채택하지 않았습니다. 최종 개선은 학습 구조 변경입니다.',
          '당일 확정 기상·전일 확정 관측을 사용하는 회고 재현입니다. 당시 발행한 예보가 아닙니다.',
          '고농도·급등일의 범위 포함률은 90% 목표에 크게 못 미칩니다. 실제 포함률·폭·범위 점수를 함께 확인하세요.',
          '2023·2024는 후보 선택 자료입니다. 2025도 이전 작업에서 열람한 자료이므로 새 미사용 검증으로 부르지 않습니다.',
          '입력의 시차 상관·조건부 계수와 정책 인과효과·물리적 기여율은 다릅니다. 황사·역외 유입·입자성분·실제 정책 이행은 미확인입니다.'])
    meta['outputs']={p.name:dict(sha256=digest(p),bytes=p.stat().st_size) for p in args.output.iterdir() if p.is_file() and p.name!='evaluation.json'}
    (args.output/'evaluation.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf-8')
    print(len(q),'paired region-days packaged')


if __name__=='__main__':main()
