"""Read-only historical next-day forecasts shared by chat and the dashboard."""
from hashlib import sha256
from io import BytesIO
import json

import pandas as pd

from .paths import REPOSITORY


def load_outlook(paths):
    directory = (REPOSITORY/'data/timestral_hybrid/2026-11-03'
                 if paths.data_root == (REPOSITORY/'clicomap/data').resolve()
                 else paths.processed/'timestral_hybrid')
    evaluation = json.loads((directory/'evaluation.json').read_text(encoding='utf-8'))
    if (evaluation['protocol']['version'] != 'hybrid_pm25_holdout_v1'
            or evaluation['demo_eligible'] is not True
            or not all(evaluation['gates'][key] is True
                       for key in ('unchanged_center','high_coverage','interval_score'))):
        raise ValueError('검증 결과를 확인하세요.')

    def verified_table(name):
        content = (directory/name).read_bytes()
        if sha256(content).hexdigest() != evaluation['files'][name]:
            raise ValueError('평가 자료가 변경되었습니다.')
        return pd.read_parquet(BytesIO(content))

    return verified_table('forecast_days.parquet'), verified_table('observations.parquet'), evaluation
