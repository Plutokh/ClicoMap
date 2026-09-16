"""Resume issued CAMS jobs, then group remaining origins by year to reduce tape overhead."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd

from clicomap.pipeline import cams_forecast as cf
from clicomap.pipeline.common import ROOT, fingerprint, validate_keys, write_frame, write_json
from clicomap.pipeline.gfas_collect import make_client


def run():
    plan_path = cf.OUT / 'annual_plan.json'
    output = cf.OUT / 'cams_forecast_history.parquet'
    if output.exists():
        print('History already complete; existing artifact preserved.', flush=True)
        return
    if plan_path.exists():
        plan = json.loads(plan_path.read_text(encoding='utf-8'))['jobs']
    else:
        plan = []
        last = pd.Timestamp('2017-12-30')
        for path in sorted(cf.RAW.glob('*.collection.json')):
            state = json.loads(path.read_text(encoding='utf-8'))
            a, b = [pd.Timestamp(d) for d in state['request']['date'][0].split('/')]
            if a != last + pd.Timedelta(days=1):
                raise ValueError('Existing jobs are not a contiguous prefix')
            plan.append({'tag': path.name.removesuffix('.collection.json'), 'request': state['request']})
            last = b
        while last < pd.Timestamp('2025-12-30'):
            a = last + pd.Timedelta(days=1)
            b = min(pd.Timestamp(year=a.year, month=12, day=31), pd.Timestamp('2025-12-30'))
            plan.append({'tag': f'{a:%Y-%m-%d}_{b:%Y-%m-%d}', 'request': cf.request_for(a, b)})
            last = b
        write_json(plan_path, {'jobs': plan, 'reason': 'Reuse all submitted monthly jobs, then reduce tape retrieval overhead with annual origin groups',
            'source_code': fingerprint(cf.__file__), 'orchestrator': fingerprint(__file__),
            'new_target_observations_read': False, 'historical_arrival_verified': False})
    client = make_client()
    reports, frames = [], []
    for item in plan:
        tag, request = item['tag'], item['request']
        source, converted = cf.RAW / (tag + '.zip'), cf.OUT / (tag + '.parquet')
        write_json(cf.OUT / 'progress.json', {'state': 'running', 'completed': len(reports), 'total': len(plan), 'current': tag})
        cf.fetch(request, source, client)
        if converted.exists():
            meta = json.loads(converted.with_suffix('.json').read_text(encoding='utf-8'))
            for name in ['source', 'output', 'code', 'boundary']:
                stamp = meta[name]
                if fingerprint(ROOT / stamp['source_file'])['sha256'] != stamp['sha256']:
                    raise ValueError('Existing conversion changed')
        else:
            meta = cf.convert(source, request, converted)
        reports.append(meta); frames.append(pd.read_parquet(converted))
        print(f'CAMS complete {len(reports)}/{len(plan)}: {tag}', flush=True)
    frame = pd.concat(frames, ignore_index=True).sort_values(['date', 'sgg_code']).reset_index(drop=True)
    validate_keys(frame)
    expected = pd.MultiIndex.from_product([pd.date_range('2018-01-01', '2025-12-31'), sorted(frame.sgg_code.unique())], names=['date','sgg_code'])
    if len(frame) != 730500 or len(expected.difference(pd.MultiIndex.from_frame(frame[['date','sgg_code']]))):
        raise ValueError('Incomplete fixed 250-district daily forecast history')
    write_frame(output, frame)
    write_json(output.with_suffix('.json'), {'partitions': reports, 'output': fingerprint(output),
        'rows': len(frame), 'historical_arrival_verified': False, 'plan': fingerprint(plan_path)})
    write_json(cf.OUT / 'progress.json', {'state': 'complete', 'completed': len(plan), 'total': len(plan), 'rows': len(frame)})


if __name__ == '__main__':
    try:
        run()
    except Exception as exc:
        status = {'state': 'stopped', 'error_type': type(exc).__name__,
                  'http_status': getattr(getattr(exc, 'response', None), 'status_code', None)}
        write_json(cf.OUT / 'last_error.json', status)
        print(json.dumps(status), flush=True)
        raise SystemExit(1) from None
