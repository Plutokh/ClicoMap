"""Load the frozen forecast replay and the separately labelled weather sensitivity study."""
from hashlib import sha256
from io import BytesIO
import json

import numpy as np
import pandas as pd

from .paths import REPOSITORY


BUNDLE = REPOSITORY/'data/adopted_outlook_seasonal/2026-11-11/autumn'
_DATES = pd.date_range('2026-08-01', '2026-10-31')
_MODEL_KEYS = ('weights_sha256', 'config_sha256', 'context_days', 'code_revision')


def load(area, parent):
    if area not in ('gyeongju', 'seoul'):
        raise ValueError('등록한 가을 검증 지역을 선택하세요.')
    manifest = json.loads((BUNDLE/'manifest.json').read_text(encoding='utf-8'))

    def verified(name, binary=False):
        raw = (BUNDLE/name).read_bytes()
        if not binary:
            raw = raw.replace(b'\r\n', b'\n')
        if sha256(raw).hexdigest() != manifest[name]:
            raise ValueError('가을 검증 자료의 식별값을 확인하지 못했습니다.')
        return raw

    study = json.loads(verified(f'{area}-evaluation.json'))
    protocol = verified(f'{area}-protocol.json')
    weather = verified(f'{area}-weather.json')
    ledger = verified(f'{area}-paired.parquet', binary=True)
    if any(study['inference'][key] != parent['run'][key] for key in _MODEL_KEYS):
        raise ValueError('가을 평가 모형이 채택 모형과 일치하지 않습니다.')
    if area == 'gyeongju':
        setup = study['source']
        provenance = setup['frozen_inputs']
        if (study['boundary_replayed'] != 1 or set(study['districts']) != {'47130'}
                or setup['gates']['41115']['accepted'] or not setup['gates']['47130']['accepted']
                or setup['gates']['47130']['max_center_shift'] > .30
                or setup['protocol_sha256'] != sha256(protocol).hexdigest()
                or setup['weather_proof_sha256'] != sha256(weather).hexdigest()):
            raise ValueError('경주 자료 대조 조건을 확인할 수 없습니다.')
        archived = provenance['original_ledgers']
        selection = provenance['selection_sha256']
        paired_hash = study['ledger_sha256']
        count = study['districts']['47130']['valid_days']
    else:
        setup = study['prepared']
        provenance = setup['historical_inputs']
        original = json.loads(verified('seoul-original-source-check.json'))
        if (study['boundary_replayed'] != 25 or setup['july_overlap']['center_pairs'] != 775 or original['passed']
                or setup['rounding_protocol_sha256'] != sha256(protocol).hexdigest()
                or setup['weather_evidence_sha256'] != sha256(weather).hexdigest()):
            raise ValueError('서울 강수 민감도 자료를 확인할 수 없습니다.')
        archived = provenance['january_april_input_sha256']
        selection = provenance['model_selection_sha256']
        paired_hash = study['paired_sha256']
        count = study['paired']
    if (archived != parent['files'] or selection != parent['inputs']['selection_sha256']
            or paired_hash != sha256(ledger).hexdigest()):
        raise ValueError('가을 자료의 원장과 모형 설정을 확인할 수 없습니다.')
    rows = pd.read_parquet(BytesIO(ledger))
    regions = sorted(rows.region.unique())
    index = pd.MultiIndex.from_frame(rows[['region', 'date']]).sort_values()
    expected = pd.MultiIndex.from_product([regions, _DATES], names=['region', 'date'])
    predicted = rows.loc[rows.center.notna()]
    if (not index.equals(expected) or (regions != ['47130'] if area == 'gyeongju' else len(regions) != 25)
            or (area == 'seoul' and not all(code.startswith('11') for code in regions))
            or int(predicted.observed.notna().sum()) != count
            or not np.isfinite(predicted[['center', 'hybrid_lower', 'hybrid_upper', 'training_p80']]).all().all()
            or not predicted.center.between(predicted.hybrid_lower, predicted.hybrid_upper).all()):
        raise ValueError('가을 예측과 관측의 날짜 또는 값이 일치하지 않습니다.')
    if area == 'seoul':
        if not predicted.center.between(predicted.center_min-1e-8, predicted.center_max+1e-8).all():
            raise ValueError('서울 강수 민감도 범위를 확인할 수 없습니다.')
        study['original_source_check'] = original
    return rows, study
