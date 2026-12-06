"""Read existing observed daily aggregates; no collection, filling or output writes."""
from hashlib import sha256
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from clicomap.planning.municipal_context import build,unavailable
from clicomap.utils.file_revision import file_revision
from .paths import DataPaths


def _sha(path):
    h=sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def load_context(region, paths=None, *, periods=None):
    paths=paths or DataPaths.from_environment()
    path=paths.processed/'pm25_sgg_daily.parquet'
    before=(file_revision(path),file_revision(paths.boundary))
    if before[0][1] is None:return unavailable(region,'보관 관측 파일이 없습니다. 정책 계산은 유지하고 관측 맥락은 제외합니다.')
    schema=pq.read_schema(path)
    if 'sgg_code' not in schema.names:return unavailable(region,'관측 파일의 지역 식별 열을 확인할 수 없습니다.')
    dtype=schema.field('sgg_code').type
    code=int(region) if pa.types.is_integer(dtype) else region
    columns=[c for c in ('sgg_code','date','pm25','is_real','is_interpolated','station_count','reporting_stations','valid_hours','source_file','source_sha256') if c in schema.names]
    frame=pd.read_parquet(path,columns=columns,filters=[('sgg_code','=',code)])
    source=dict(dataset=path.name,sha256=_sha(path),
        boundary_sha256=_sha(paths.boundary) if paths.boundary.exists() else None,
        url='https://www.airkorea.or.kr/web/last_amb_hour_data?pMENU_NO=123',
        basis='보관 AirKorea 관측의 기존 시군구 일별 집계. 원문 재수집·측정소 이력 재검증은 이번 화면 작업에서 수행하지 않음.')
    if before!=(file_revision(path),file_revision(paths.boundary)):
        raise ValueError('관측 맥락을 읽는 중 자료가 변경되었습니다.')
    return build(frame,region,source,periods=periods)
