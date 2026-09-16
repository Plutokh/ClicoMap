"""Second iteration on development years only; cannot promote incomplete fire inputs."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd
from clicomap.pipeline.common import DATA, write_json, write_frame, fingerprint
from clicomap.pipeline.firms_features import build_fire_features
from clicomap.pipeline.improvement_features import IMPROVED
from clicomap.pipeline.model_improvement import (CRITERIA, OUT, assess, evaluation_frame,
                                               fit_candidate, historic_features, predict, subset_train)


def main():
    output = DATA / 'models/improvement_fire_ablation'
    criteria = json.loads(CRITERIA.read_text())
    freeze = json.loads((OUT / 'freeze.json').read_text())
    config = freeze['selected']
    path = IMPROVED / 'firms_sgg_lagged.parquet'
    fire = pd.read_parquet(path) if path.exists() else build_fire_features()
    frame = historic_features().merge(fire, on=['sgg_code','date'], how='left', validate='one_to_one')
    write_json(output / 'protocol.json', {
        'criteria':fingerprint(CRITERIA), 'config':config, 'fire':fingerprint(path),
        'folds':[2023,2024], 'created_at':pd.Timestamp.now(tz='UTC').isoformat(),
        'promotion_block':'2025-2026 matching fire input is missing; do not test/promote to those years'})
    reports = []
    for year in [2023,2024]:
        train = subset_train(frame, year, config)
        test = frame.loc[frame.training_eligible & frame.date.dt.year.eq(year)].copy()
        fitted = fit_candidate(train, config)
        scored = evaluation_frame(train, test, predict(fitted, test))
        report = assess(scored, criteria)
        write_frame(output / f'predictions_{year}.parquet', scored)
        reports.append({'year':year, 'report':report})
        write_json(output / 'development.json', reports)
        print(json.dumps({'fire_ablation_year':year,'overall':report['overall'],'failures':report['failures']}), flush=True)


if __name__ == '__main__':
    main()
