"""Verify the saved external reply and its answer-free PM2.5 test packet."""

from hashlib import sha256
import json
from math import isfinite
from pathlib import Path

from .paths import REPOSITORY


BUNDLE = REPOSITORY/'data/model_comparison/2026-11-11'
LOCAL_ARCHIVE = REPOSITORY/'data/regional_forecast_service/2026-11-05'
LABELS = {'chatgpt_web':'ChatGPT 웹 Default','timestral_pm':'Timestral 28M 단독','persistence':'직전 관측 유지'}


def load(directory: Path = BUNDLE):
    manifest = json.loads((directory/'manifest.json').read_text(encoding='utf-8'))
    expected = {'chatgpt-raw.txt','chatgpt-receipt.json','comparison.json','external-replies.json',
                'input-packet.json','protocol.json','scoring-key.json'}
    if set(manifest)!=expected:
        raise ValueError('동일 입력 비교의 자료 목록을 확인할 수 없습니다.')
    bodies = {name:(directory/name).read_text(encoding='utf-8') for name in manifest}
    if any(sha256(body.encode()).hexdigest()!=manifest[name] for name,body in bodies.items()):
        raise ValueError('보관한 외부 답안과 비교 자료의 식별값을 확인하지 못했습니다.')
    packet, truth, replies, report, protocol, receipt = (json.loads(bodies[name+'.json']) for name in
        ('input-packet','scoring-key','external-replies','comparison','protocol','chatgpt-receipt'))
    if (receipt['prompt_sha256']!=manifest['input-packet.json']
        or receipt['response_sha256']!=manifest['chatgpt-raw.txt']
        or not receipt['assistant_complete'] or receipt['dispatch']!='dispatched'
        or replies['chatgpt_web']['predictions']!=json.loads(bodies['chatgpt-raw.txt'])):
        raise ValueError('외부의 실제 응답을 보낸 입력과 연결하지 못했습니다.')
    keys = set(truth['cases'])
    packet_keys = [row['case_id'] for row in packet['cases']]
    if len(packet_keys)!=len(keys) or set(packet_keys)!=keys:
        raise ValueError('입력의 익명 문항과 관측 원장의 문항이 다릅니다.')
    if len({(row['region'],row['date']) for row in truth['cases'].values()})!=len(keys):
        raise ValueError('관측 원장에 중복된 지역·날짜가 있습니다.')
    for reply in replies.values():
        if reply['prompt_sha256']!=receipt['prompt_sha256'] or set(reply['predictions'])!=keys:
            raise ValueError('같은 입력과 식별자로 연결된 외부 답변이 필요합니다.')
        if any(value is not None and (type(value) not in (int,float) or not isfinite(value) or value<0)
               for value in reply['predictions'].values()):
            raise ValueError('원문 답안에는 0 이상의 농도 또는 명시적 결측을 사용해야 합니다.')
    return dict(packet=packet,truth=truth,replies=replies,report=report,protocol=protocol,receipt=receipt,
                downloads=bodies,manifest=manifest)


def verify_local_sources(archive, directory=LOCAL_ARCHIVE):
    """Confirm the scoring key against the frozen observation and forecast rows."""
    import pandas as pd

    source = archive['truth']['sources']
    names = {'protocol.json','pm-daily.parquet','paired-forecasts.parquet'}
    if set(source)!=names or any(sha256((directory/name).read_bytes()).hexdigest()!=source[name] for name in names):
        raise ValueError('관측·예측의 원자료 지문이 채점 원장과 일치하지 않습니다.')
    observations = pd.read_parquet(directory/'pm-daily.parquet',columns=['sgg_code','date','pm25']).set_index(['sgg_code','date'])
    forecasts = pd.read_parquet(directory/'paired-forecasts.parquet',columns=['region','date','horizon','model','predicted','observed'])
    forecasts = forecasts.loc[forecasts.horizon.eq(1)].set_index(['region','date','model'])
    if not observations.index.is_unique or not forecasts.index.is_unique:
        raise ValueError('같은 지역·대상일에 중복된 원자료가 있습니다.')
    for row in archive['truth']['cases'].values():
        region,day = row['region'],pd.Timestamp(row['date'])
        actual = float(observations.loc[(region,day),'pm25'])
        if not isfinite(actual) or abs(actual-row['observed'])>1e-9:
            raise ValueError('채점에 사용한 관측이 해당 지역·대상일 원자료와 다릅니다.')
        for method,value in row['local'].items():
            item = forecasts.loc[(region,day,method)]
            checked = (float(item.predicted),float(item.observed))
            if not all(map(isfinite,checked)) or max(abs(checked[0]-value),abs(checked[1]-row['observed']))>1e-9:
                raise ValueError('채점에 사용한 로컬 예측이 해당 지역·대상일 원장과 다릅니다.')
    return json.loads((directory/'protocol.json').read_text(encoding='utf-8'))
