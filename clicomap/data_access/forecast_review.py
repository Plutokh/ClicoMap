"""Verified, frozen retrospective predictions; no fitting or live inference."""
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from pathlib import Path

import numpy as np
import pandas as pd

from .paths import REPOSITORY,DataPaths
from clicomap.planning.forecast_review_focus import METHODS
SOURCES={'adaptation':'timestral_adaptation','covariates':'timestral_covariates','quantiles':'observed_quantile'}


def source_revision(paths=None):
    """Current content identities, including changes that retain size/mtime."""
    paths=paths or DataPaths.from_environment()
    default=paths.data_root==(REPOSITORY/'clicomap/data').resolve()
    directories=tuple(str(REPOSITORY/'data'/name/'2026-11-04' if default else paths.processed/name) for name in SOURCES.values())
    signature=[]
    for directory in directories:
        for p in sorted(Path(directory).iterdir()):
            if p.is_file():signature.append((str(p),sha256(p.read_bytes()).hexdigest()))
    for name in ('adaptation_evidence','covariate_evidence','observed_quantile_evidence','pm_autoregressive','timestral_adaptation','timestral_covariate_inputs'):
        p=REPOSITORY/'clicomap/research_validation'/(name+'.py');signature.append((str(p),sha256(p.read_bytes()).hexdigest()))
    return directories,tuple(signature)


def load(paths=None):
    directories,signature=source_revision(paths)
    frame,lineage=_verified(directories,signature)
    return frame.copy(deep=True),deepcopy(lineage)


@lru_cache(maxsize=2)
def _verified(directories,signature):
    from clicomap.research_validation import adaptation_evidence,covariate_evidence,observed_quantile_evidence
    evidence=[module.load(Path(directory)) for module,directory in zip((adaptation_evidence,covariate_evidence,observed_quantile_evidence),directories)]
    if evidence[0]['protocol']['splits']!={'train':['2018-01-01','2023-12-31'],'selection':['2024-01-01','2024-06-30'],'calibration':['2024-07-01','2024-12-31']}:
        raise ValueError('학습·선택·구간 보정 기간을 확인하세요.')
    if evidence[2]['protocol']['train_end']!='2024-06-30' or any(e['protocol']['calibration']!=['2024-07-01','2024-12-31'] for e in evidence[1:]):
        raise ValueError('기간 밖 검증의 학습·보정 경계가 다릅니다.')
    tables=[pd.read_parquet(Path(directory)/'paired_forecasts.parquet') for directory in directories]
    source_identity=tables[1].loc[tables[1].model.eq('native_pm_only'),['region','date','period','observed','training_p80','previous','center_kind']]
    selected=[(0,'fixed_original','hybrid_raw'),(0,'fixed_original_cqr','hybrid_cqr'),(0,'fixed_natural_cqr','head_cqr'),
              (1,'native_pm_only','timestral_pm'),(1,'native_gases','timestral_gas'),(2,'pm_only_cqr','boosted_pm'),(2,'gases_cqr','boosted_gas'),
              (0,'native_natural','head_native'),(0,'native_natural_cqr','head_native_cqr')]
    parts=[];reference=source_identity.sort_values(['region','date']).reset_index(drop=True)
    for index,original,alias in selected:
        part=tables[index].loc[tables[index].model.eq(original)].sort_values(['region','date']).reset_index(drop=True)
        if not part[['region','date','period']].equals(reference[['region','date','period']]) or not np.allclose(part[['observed','training_p80']],reference[['observed','training_p80']],rtol=0,atol=1e-10):
            raise ValueError('모델별 채점 대상·관측값이 다릅니다.')
        part=part[['region','date','predicted','lower','upper']].merge(source_identity,on=['region','date'],validate='one_to_one')
        part['model']=alias;parts.append(part)
    frame=pd.concat(parts,ignore_index=True)
    if frame.date.min()<=pd.Timestamp('2024-12-31') or frame.date.max()>pd.Timestamp('2026-10-31'):
        raise ValueError('등록된 학습 밖 비교 기간을 벗어납니다.')
    hashes={str(Path(path).relative_to(REPOSITORY)) if Path(path).is_relative_to(REPOSITORY) else str(path):digest for path,digest in signature}
    lineage=dict(version='frozen_forecast_review_sources_v1',local_fitting_end='2024-06-30',calibration_end='2024-12-31',
        head_train=['2018-01-01','2023-12-31'],head_selection=['2024-01-01','2024-06-30'],calibration=['2024-07-01','2024-12-31'],
        eligible_dates=['2025-01-01','2026-10-31'],outer_periods_previously_inspected=True,pretraining_overlap_verified=False,
        publication_times_verified=False,default_model_changed=False,source_hashes=hashes)
    return frame,lineage
