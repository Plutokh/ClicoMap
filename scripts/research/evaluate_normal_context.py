"""Generate a new chronological candidate audit without replacing any frozen model."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import pandas as pd
from clicomap.data_access.paths import DataPaths
from clicomap.data_access.policy_history import quality_checked_observations
from clicomap.research_validation.normal_context import evaluate
from clicomap.research_validation.normal_context import WEATHER


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--regions', nargs='+', default=['26380','41220','44270'])
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    paths = DataPaths.from_environment()
    args.output.mkdir(parents=True, exist_ok=True)
    observed_path = paths.processed / 'pm25_sgg_daily.parquet'
    weather_path = paths.processed / 'weather_sgg_daily.parquet'
    sources = {p.name: dict(sha256=hashlib.sha256(p.read_bytes()).hexdigest(),bytes=p.stat().st_size) for p in (observed_path,weather_path)}
    code_files=[Path(__file__), ROOT/'clicomap/research_validation/normal_context.py', ROOT/'clicomap/data_access/policy_history.py']
    code={p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in code_files}
    report = dict(reviewed_on='2026-10-08',sources=sources,code_sha256=code,regions=[],failures=[])
    metrics=[]
    for region in args.regions:
        observed=pd.read_parquet(observed_path,filters=[('sgg_code','==',region)])
        weather=pd.read_parquet(weather_path,filters=[('sgg_code','==',region)])
        # Respect source quality flags without overwriting source files or filling target gaps.
        observed=quality_checked_observations(observed)
        good_weather=(weather.quality_flag.eq('reanalysis') & weather.is_interpolated.eq(False)
                      & weather.valid_hours.eq(24))
        weather=weather.copy()
        weather.loc[~good_weather, list(WEATHER)]=None
        try:
            outcome,predictions=evaluate(observed,weather)
        except ValueError as exc:
            report['failures'].append(dict(region=region,reason=str(exc)))
            continue
        outcome['region']=region
        outcome['observed_source_labels']=sorted(observed.source.dropna().unique().tolist())
        outcome['weather_source_labels']=sorted(weather.source.dropna().unique().tolist())
        outcome['quality_filter']={'pm':'observed, is_real=True, is_interpolated=False',
            'weather':'reanalysis, is_interpolated=False, valid_hours=24; invalid fields kept missing',
            'excluded_pm_days':int(observed.pm25.isna().sum()),
            'excluded_weather_days':int((~good_weather).sum())}
        report['regions'].append(outcome)
        metrics.extend(dict(region=region,**row) for row in outcome['metrics'])
        predictions.to_csv(args.output/f'{region}-heldout-2025.csv',index=False,encoding='utf-8-sig')
    (args.output/'evaluation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    pd.DataFrame(metrics).to_csv(args.output/'metrics.csv',index=False,encoding='utf-8-sig')
    print(json.dumps(dict(regions=len(report['regions']),failures=report['failures'],output=str(args.output)),ensure_ascii=False))


if __name__=='__main__':
    main()
