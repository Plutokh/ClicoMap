"""Resume reconstruction of already-inspected 2018-2025 hourly observations."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pandas as pd

from clicomap.pipeline import issue_time_features as features
from clicomap.pipeline.common import fingerprint, ROOT, PROCESSED, validate_keys, write_frame, write_json


def run():
    output = features.OUT / 'cutoff_history.parquet'
    if output.exists():
        raise FileExistsError('Combined history exists; use the saved artifacts')
    progress_path = features.OUT / 'cutoff_progress.json'
    reports, frames = [], []
    for year in range(2018, 2026):
        for month in range(1, 13):
            path = features.OUT / 'cutoff_partitions' / f'{year}-{month:02d}.parquet'
            meta = path.with_suffix('.json')
            if path.exists() or meta.exists():
                report = json.loads(meta.read_text(encoding='utf-8'))
                for stamp in [report['source'], report['code'], report['crosswalk'], report['output']]:
                    if fingerprint(ROOT / stamp['source_file'])['sha256'] != stamp['sha256']:
                        raise ValueError('Existing reconstruction lineage changed')
            else:
                report = features.reconstruct(year, month)
            frames.append(pd.read_parquet(path))
            reports.append(report)
            write_json(progress_path, {'state': 'running', 'completed_months': len(reports), 'planned_months': 96,
                'last_month': f'{year}-{month:02d}', 'availability_verified': False})
            print(f'Cutoff reconstruction {len(reports)}/96: {year}-{month:02d}', flush=True)
    frame = pd.concat(frames, ignore_index=True).sort_values(['date', 'sgg_code']).reset_index(drop=True)
    validate_keys(frame)
    write_frame(output, frame)
    write_json(output.with_suffix('.json'), {'partitions': reports, 'output': fingerprint(output),
        'rows': len(frame), 'districts': int(frame.sgg_code.nunique()),
        'dates': int(frame.date.nunique()), 'source_start': str(frame.source_date.min().date()),
        'source_end': str(frame.source_date.max().date()),
        'availability_verified': False, 'operational_forecast_validated': False,
        'missing_by_column': {k: int(v) for k, v in frame.isna().sum().items()},
        'scope': 'Reconstructed clock cutoff from finalized observations; original release/version not established'})
    write_json(progress_path, {'state': 'complete', 'completed_months': 96, 'planned_months': 96,
        'rows': len(frame), 'output': fingerprint(output), 'availability_verified': False})


if __name__ == '__main__':
    run()
