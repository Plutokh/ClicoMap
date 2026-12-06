"""Read dated PM2.5, regional wind and named facility activity independently."""

from datetime import timedelta
import math

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from clicomap.utils.file_revision import file_revision

from . import cheongju_incinerator
from .municipal_context import load_context
from .paths import DataPaths
from .replay_predictions import digest


FACILITY = '청주권 광역소각시설'
FACILITY_REGION = '43113'
WIND_URL = 'https://cds.climate.copernicus.eu/datasets/reanalysis-era5-single-levels'


def _wind_frame(path, region, first, last):
    columns = ('sgg_code', 'date', 'wind_speed_mean_ms', 'quality_flag',
               'valid_hours', 'timezone', 'is_interpolated', 'source')
    before = file_revision(path)
    if before[1] is None:
        return {}, None
    schema = pq.read_schema(path)
    if not set(columns) <= set(schema.names) or not pa.types.is_timestamp(schema.field('date').type):
        return {}, None
    code = int(region) if pa.types.is_integer(schema.field('sgg_code').type) else region
    frame = pd.read_parquet(path, columns=list(columns), filters=[
        ('sgg_code','=',code), ('date','>=',pd.Timestamp(first)), ('date','<=',pd.Timestamp(last))])
    if frame.date.duplicated().any():
        raise ValueError('해당 시군구의 기상 날짜가 중복되었습니다.')
    mask = (frame.quality_flag.eq('reanalysis') & frame.valid_hours.eq(24) &
            frame.timezone.eq('Asia/Seoul') & frame.is_interpolated.eq(False) &
            frame.source.eq('CDS/reanalysis-era5-single-levels'))
    wind = {stamp.date().isoformat(): float(value) for stamp,value in
            frame.loc[mask,['date','wind_speed_mean_ms']].itertuples(index=False,name=None)
            if pd.notna(value) and math.isfinite(value) and value >= 0}
    sha = digest(path)
    if before != file_revision(path):
        raise ValueError('조회 중 기상 원장이 변경되었습니다.')
    return wind, dict(title='Copernicus · ERA5 10m 바람',url=WIND_URL,sha256=sha,
                       basis='KST 24시간 · 풍속 크기를 격자 면적과 시간으로 평균 · 재분석')


def load_window(region, anchor, days, furnaces=(), paths=None, *, include_wind=True):
    """Use the district code and KST date explicitly. Missing values remain null."""
    if furnaces and region != FACILITY_REGION:
        raise ValueError('청주권 광역소각시설 가동 기록은 청주시 흥덕구와 연결됩니다.')
    paths = paths or DataPaths.from_environment()
    first, last = anchor-timedelta(days=days), anchor+timedelta(days=days-1)
    observations = load_context(region,paths,periods=sorted({str(first.year),str(last.year)}))
    pm = {row['date']:row for row in observations['snapshot'] if first.isoformat()<=row['date']<=last.isoformat()}
    wind, weather = (_wind_frame(paths.processed/'weather_sgg_daily.parquet',region,first,last)
                     if include_wind else ({},None))
    operations = cheongju_incinerator.load() if furnaces else {}
    sources = []
    if source := observations['source'].get('url'):
        sources.append(dict(title='에어코리아 · 최종확정 측정자료',url=source,
                            sha256=observations['source']['sha256'],basis='시군구의 유효 도시대기 관측 일별 집계'))
    if weather:
        sources.append(weather)
    if furnaces:
        sources.append(dict(title='청주도시공사 · 공단 소각장 일일대기질 현황',url=cheongju_incinerator.SOURCE,
                            sha256=cheongju_incinerator.HASH,basis='호기별 일일 폐기물 처리량'))
    daily = []
    for offset in range(2*days):
        day = first+timedelta(days=offset)
        stamp = day.isoformat()
        observed = pm.get(stamp,{})
        selected = [operations.get((day,furnace),{}).get('treated_tonnes') for furnace in furnaces]
        if not furnaces:
            activity, status = None, '대상 시설 미연결'
        elif any(value is None for value in selected):
            activity, status = None, '호기별 공개 처리량 미확보'
        elif any(value == 0 for value in selected):
            activity, status = None, '원장에 0톤 기록 · 운영일지 확인 필요'
        else:
            activity, status = math.fsum(selected), '호기별 공개 처리량'
        daily.append(dict(date=stamp,pm25=observed.get('pm25'),pm_status=observed.get('status','missing'),
                          stations=observed.get('station_count'),wind=wind.get(stamp),
                          activity=activity,activity_status=status))
    return dict(daily=daily,sources=sources)
