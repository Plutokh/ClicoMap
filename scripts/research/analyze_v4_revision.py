"""Resume validated point-stage output without altering its producing sources."""
import argparse
from datetime import datetime,timezone
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import pandas as pd
from clicomap.data_access.paths import REPOSITORY,DataPaths
from clicomap.data_access.replay_predictions import digest,code_digest
from clicomap.research_validation.v4_revision import point_metrics,range_metrics,groups
from clicomap.research_validation.v4_calibration import rolling_calibration,select_correction


def save_json(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')


def main():
    parser=argparse.ArgumentParser(__doc__);parser.add_argument('--source',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    selection_path=args.source/'selection_before_2025.json';selection=json.loads(selection_path.read_text(encoding='utf-8'))
    data=DataPaths.from_environment().data_root
    for item in selection['input_hashes'].values():
        if digest(data/item['path'])!=item['sha256']:raise ValueError('Pinned input differs')
    for name,value in selection['source_code_sha256'].items():
        if code_digest(REPOSITORY/name)!=value:raise ValueError('Point-stage source differs')
    points_path=args.source/'point_predictions.parquet';points=pd.read_parquet(points_path)
    code={name:code_digest(REPOSITORY/name) for name in ['clicomap/research_validation/v4_calibration.py','scripts/research/analyze_v4_revision.py']}
    protocol=dict(version='v4_past_residual_calibration_v1',declared_at=datetime.now(timezone.utc).isoformat(),
        point_stage=selection,point_ledger_sha256=digest(points_path),point_selection_sha256=digest(selection_path),source_code_sha256=code,
        recovery='Point training/selection/ledger completed. Original range reporting failed on duplicate n key; sources retained unchanged. This separate analyzer resumes validated point outputs.',
        method='365-day previous out-of-sample residual window; all regions of a date forecast before any same-date labels appended. Same v4-defined strata and fallback for both point models. Signed residual q05/q95 ranges and optional q50 point correction.',
        choice='Raw vs median correction selected on 2024 development only, unchanged 2% pooled MAE/RMSE guard and 35/35/30 all/high35/rise10 MAE score. Freeze before computing 2025 correction metrics.',
        interpretation='Retrospective hindcast uses realized same-day ERA5 as frozen v4. Empirical rolling 90% ranges; not issued forecasts, causal policy effects, conditional-coverage guarantees, or a fresh unseen 2025 test.')
    protocol_path=args.output/'protocol.json'
    if protocol_path.exists():
        old=json.loads(protocol_path.read_text(encoding='utf-8'))
        if old['source_code_sha256']!=code or old['point_ledger_sha256']!=protocol['point_ledger_sha256']:raise ValueError('Producing source changed')
        protocol=old
    else:save_json(protocol_path,protocol)
    ranged=[];metrics=[]
    for year in [2024,2025]:
        frame=points.loc[points.test_year.eq(year)].copy()
        previous=points.loc[points.test_year.eq(year-1)]
        for point in ['v4','revision']:
            path=args.output/f'calibration_{point}_{year}.parquet';receipt=path.with_suffix('.json')
            if path.exists() and receipt.exists() and digest(path)==json.loads(receipt.read_text())['sha256']:result=pd.read_parquet(path)
            else:
                print(f'Past-only calibration {year}/{point}',flush=True)
                result=rolling_calibration(previous,frame,point)
                result.to_parquet(path,index=False);save_json(receipt,dict(sha256=digest(path)))
            keys=['sgg_code','date','adjusted','static_lower','static_upper','context_lower','context_upper','calibration_start','calibration_end','calibration_group','calibration_n']
            frame=frame.merge(result[keys].rename(columns={key:point+'_'+key for key in keys if key not in ['sgg_code','date']}),on=['sgg_code','date'],validate='one_to_one')
        if year==2024:
            selected,choices=select_correction(frame)
            protocol.update(selected_point=selected,correction_choices=choices)
            save_json(args.output/'correction_selection_before_2025.json',protocol)
            print(f'Frozen correction {selected}: {choices}',flush=True)
        frame['selected']=frame[protocol['selected_point']]
        ranged.append(frame)
        for group,mask in groups(frame).items():
            for point in ['v4','v4_adjusted','revision','revision_adjusted','selected']:
                base='v4' if point.startswith('v4') or (point=='selected' and protocol['selected_point']=='v4') else 'revision'
                for method in ['static','context']:
                    metrics.append(dict(test_year=year,group=group,model=point,interval_method=method)|point_metrics(frame.loc[mask],point)|
                        range_metrics(frame.loc[mask],point,base+'_'+method+'_lower',base+'_'+method+'_upper'))
    predictions=pd.concat(ranged,ignore_index=True);predictions.to_parquet(args.output/'predictions.parquet',index=False)
    pd.DataFrame(metrics).to_csv(args.output/'metrics.csv',index=False,encoding='utf-8-sig',lineterminator='\n')
    for name,value in code.items():
        if code_digest(REPOSITORY/name)!=value:raise ValueError('Analyzer changed during execution')
    protocol['outputs']={p.name:dict(sha256=digest(p),bytes=p.stat().st_size) for p in args.output.iterdir() if p.is_file() and p.name!='evaluation.json'}
    save_json(args.output/'evaluation.json',protocol)
    print(pd.DataFrame(metrics).query("test_year==2025 and model in ['v4','selected'] and interval_method=='context' and group in ['all','high_35','abrupt_10','high_abrupt']").to_string(index=False),flush=True)


if __name__=='__main__':main()
