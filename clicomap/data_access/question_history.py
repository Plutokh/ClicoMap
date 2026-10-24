"""Read existing quality-scoped observations and verified retrospective model ledgers."""
from pathlib import Path
import pandas as pd

from .paths import DataPaths, REPOSITORY
from .replay_predictions import digest, code_digest
from .v4_replay import revisions as model_revisions, load_window, ROOT as MODEL_ROOT
from clicomap.utils.file_revision import file_revision


def revisions(paths=None):
    paths = paths or DataPaths.from_environment()
    files = [paths.processed/'pm25_sgg_daily.parquet', paths.processed/'weather_sgg_daily.parquet']
    files += [REPOSITORY/f'clicomap/{part}/question_history.py' for part in ('data_access','planning','reporting')]
    return tuple(file_revision(p) for p in files) + model_revisions(paths.data_root)


def load_history(region, paths=None):
    paths = paths or DataPaths.from_environment()
    obs_path, met_path = [paths.processed/name for name in ('pm25_sgg_daily.parquet','weather_sgg_daily.parquet')]
    observed = pd.read_parquet(obs_path, filters=[('sgg_code','==',region)])
    weather = pd.read_parquet(met_path, filters=[('sgg_code','==',region)]) if met_path.exists() else pd.DataFrame()
    source = dict(observations=dict(file=obs_path.name,sha256=digest(obs_path),
        description='AirKorea 확정 도시대기 시간자료: 일18시간 이상 측정소의 일평균을 시군구 내 등가 평균. 인구가중 노출 아님.'),
        weather=None if not met_path.exists() else dict(file=met_path.name,sha256=digest(met_path),
            description='보유 KST 일별 기상. 품질·24시간·비보간 조건 확인. 재분석은 당시 예보와 구분.'),
        code_sha256={str(p.relative_to(REPOSITORY)).replace('\\','/'):code_digest(p)
            for p in [REPOSITORY/f'clicomap/{part}/question_history.py' for part in ('data_access','planning','reporting')]})
    predictions = pd.DataFrame()
    source['model_status'] = '이 지역에 관측 기록이 없어 모델 대조를 준비하지 않았습니다.'
    if not observed.empty:
        try:
            predictions, meta = load_window(paths.data_root,[region],observed.date.min(),observed.date.max())
            source['model_status'] = '동결 v4 대조 원장의 출처·학습/보정 시점 확인. 당일 확정 기상을 포함한 회고 재현.'
            source['model'] = dict(version=meta['version'],selected_point=meta['selected_point'],
                evaluation_sha256=digest(MODEL_ROOT/'evaluation.json'),
                ledger_sha256=meta['outputs']['predictions.parquet']['sha256'],
                production_enabled=False,policy_effect_validated=False)
        except (OSError,ValueError,KeyError) as exc:
            source['model_status'] = '모델 대조 원장이 없거나 출처를 확인하지 못해 관측만 제공합니다: '+str(exc)
    return dict(observed=observed,weather=weather,predictions=predictions,source=source)
