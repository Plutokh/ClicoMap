"""Observed covariates with explicit units and UTC/KST availability bounds."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
import tarfile
import numpy as np
import pandas as pd

STATION='KSI0000RKSL'
MEANS={
    'mean_temperature':('temperature_c','degC',-80.,60.),
    'mean_dew_point_temperature':('dewpoint_c','degC',-100.,60.),
    'mean_sea_level_pressure':('sea_level_pressure_hpa','hPa',300.,1100.),
    'mean_wind_speed':('wind_speed_ms','m/s',0.,120.),
}
GASES={'no2':('no2_ppb','ppb',1000.),'co':('co_ppm','ppm',1.),'o3':('o3_ppb','ppb',1000.)}


def ssod_observations(frame,station=STATION):
    required={'STATION','DATE','Station_name','LATITUDE','LONGITUDE','ELEVATION',*MEANS,*[k+'_Measurement_Code' for k in MEANS]}
    if not required.issubset(frame):raise ValueError('Expected SSODv2 SI headers; legacy GSOD is a different schema')
    if not frame.STATION.eq(station).all():raise ValueError('Weather station identifier differs')
    out=frame[['DATE','STATION','Station_name','LATITUDE','LONGITUDE','ELEVATION']].copy()
    out['date_utc']=pd.to_datetime(out.pop('DATE'),format='%Y-%m-%d',errors='raise')
    if out.date_utc.duplicated().any():raise ValueError('Duplicate UTC source day')
    out['source_end_utc']=out.date_utc.dt.tz_localize('UTC')+pd.Timedelta(days=1)
    for source,(field,unit,low,high) in MEANS.items():
        value=pd.to_numeric(frame[source],errors='coerce');count=pd.to_numeric(frame[source+'_Measurement_Code'],errors='coerce')
        good=np.isfinite(value)&value.between(low,high)&count.between(4,24)&count.eq(count.round())
        out[field]=value.where(good);out[field+'_reported_hours']=count
        out[field+'_qualified']=good
    if 'total_precipitation' in frame and 'total_precipitation_Measurement_Code' in frame:
        rain=pd.to_numeric(frame.total_precipitation,errors='coerce');code=frame.total_precipitation_Measurement_Code.astype(str).str.strip()
        complete=code.isin(['D','F','G','24'])
        out['precipitation_mm']=rain.where(np.isfinite(rain)&rain.between(0,2000)&complete)
        out['precipitation_measurement_code']=code
        out['precipitation_complete_24h']=complete&out.precipitation_mm.notna()
    return out.sort_values('date_utc').reset_index(drop=True)


def ssod_for_kst_days(observations,input_days,publication_delay_hours=0):
    """Each KST input day ends at next midnight; never include later UTC hours.

    The delay is an explicit scenario, not a verified historical release time.
    Missing expected UTC dates stay missing: no carry-forward or interpolation.
    """
    days=pd.DatetimeIndex(input_days)
    if days.tz is not None or days.has_duplicates or not days.equals(days.normalize()) or type(publication_delay_hours) is not int or not 0<=publication_delay_hours<=168:
        raise ValueError('Unique midnight KST labels and explicit0..168h delay required')
    cutoff=(days.tz_localize('Asia/Seoul')+pd.Timedelta(days=1)).tz_convert('UTC')
    source_date=(cutoff-pd.Timedelta(hours=publication_delay_hours)).floor('D')-pd.Timedelta(days=1)
    table=pd.DataFrame(dict(input_date_kst=days,source_date_utc=source_date.tz_localize(None),input_cutoff_utc=cutoff))
    out=table.merge(observations.rename(columns={'date_utc':'source_date_utc'}),on='source_date_utc',how='left',validate='many_to_one')
    out['available_at_assumed_utc']=out.source_end_utc+pd.Timedelta(hours=publication_delay_hours)
    if out.available_at_assumed_utc.gt(out.input_cutoff_utc).any():raise ValueError('Future weather entered past context')
    out['publication_delay_hours_assumed']=publication_delay_hours;out['publication_time_verified']=False
    return out


def seoul_gas_observations(payload,year,month,station_map,pollutant):
    from scripts.research.collect_seoul_daily_holdout import normalize
    if pollutant not in GASES:raise ValueError('Unsupported concentration pollutant')
    field,unit,factor=GASES[pollutant]
    # Reuse the strict official roster/month/missing-value parser, then rename
    # its generic daily scalar explicitly so gas values cannot become PM2.5.
    original=json.loads(payload) if isinstance(payload,str) else payload
    parsed=deepcopy(original);representation={}
    for row in parsed['list']:
        if str(row['msradm'])=='서울시 평균':continue
        for key,value in row.items():
            if not re.fullmatch(r'day\d+',key):continue
            kind='missing_literal' if value is None or isinstance(value,str) and value.strip() in ('','-') else 'json_number'
            if isinstance(value,str) and value.strip() not in ('','-'):
                if not re.fullmatch(r'-?(?:\d+(?:\.\d*)?|\.\d+)',value.strip()):raise ValueError('Unrecognized published gas decimal')
                row[key]=float(value);kind='decimal_string'
            representation[(str(row['msradm']),int(key[3:]))]=kind
    result=pd.DataFrame(normalize(parsed,year,month,station_map)).rename(columns={'pm25':'source_value_ppm'})
    result['date']=pd.to_datetime(result.date);result['pollutant']=pollutant
    result['source_representation']=[representation.get((str(code),day.day),'omitted') for code,day in zip(result.station_code,result.date)]
    result['value']=result.source_value_ppm*factor;result['unit']=unit;result['field']=field
    result['source_kind']='Seoul_provisional_daily';result['hourly_completeness_verified']=False
    return result


def past_covariate_windows(frame,target_dates,columns,window=96):
    """Return(N,C,T) strictly before each target, retaining calendar gaps."""
    index=frame.index;targets=pd.DatetimeIndex(target_dates)
    if not isinstance(index,pd.DatetimeIndex) or index.tz is not None or index.has_duplicates or not index.is_monotonic_increasing or not index.equals(index.normalize()):
        raise ValueError('Covariates require unique sorted daily labels')
    if type(window) is not int or window<1 or not columns or not len(targets):raise ValueError('Invalid context dimensions')
    daily=frame.reindex(pd.date_range(index.min(),max(index.max(),targets.max())))
    positions=daily.index.get_indexer(targets)
    if not len(targets) or (positions<window).any():raise ValueError('Insufficient strictly past covariate days')
    values=daily[list(columns)].to_numpy(dtype=float)
    if np.isinf(values).any():raise ValueError('Infinite covariate values')
    windows=np.lib.stride_tricks.sliding_window_view(values.T,window,axis=-1)
    return windows[:,positions-window,:].transpose(1,0,2).astype(np.float32)


def verify_collection(directory,repository=None):
    """Rebuild admitted tables from preserved raw data, not only their hashes."""
    directory=Path(directory);repository=Path(repository) if repository else Path(__file__).resolve().parents[2]
    read=lambda p:json.loads(Path(p).read_text(encoding='utf-8'))
    digest=lambda p:sha256(Path(p).read_bytes()).hexdigest()
    receipt=read(directory/'collection.json');protocol=read(directory/'protocol.json')
    if receipt['version']!='forecast_observed_covariates_v1' or not receipt['no_model_promotion'] or receipt['publication_times_verified']:
        raise ValueError('Covariate research scope differs')
    if digest(directory/'protocol.json')!=receipt['protocol_sha256']:raise ValueError('Covariate protocol changed')
    for name,expected in receipt['source_hashes'].items():
        name=name.replace('\\','/')
        path=directory/name if name.startswith('raw/') else repository/name
        if digest(path)!=expected:raise ValueError('Covariate raw source changed')
    for name,expected in receipt['definitions'].items():
        if digest(directory/'definitions'/name)!=expected:raise ValueError('Covariate definition changed')
    for name,expected in receipt['files'].items():
        if digest(directory/name)!=expected:raise ValueError('Covariate normalized file changed')
    with tarfile.open(directory/'definitions/ssod-inventory2026.tar.gz') as archive:
        metadata=json.load(archive.extractfile(f'SSOD_{STATION}_2026.json'))
    weather=[]
    for year in protocol['ssod']['years']:
        path=directory/'raw/ssod'/f'SSOD_{STATION}_{year}.csv';source=read(path.with_suffix('.csv.receipt.json'))
        if source['status']!=200 or source['sha256']!=digest(path):raise ValueError('Unverified SSOD response')
        table=ssod_observations(pd.read_csv(path));table['source_file']=path.relative_to(directory).as_posix();weather.append(table)
    expected=pd.concat(weather,ignore_index=True);actual=pd.read_parquet(directory/'ssod_seoul_observed.parquet')
    try:pd.testing.assert_frame_equal(expected,actual,check_exact=True)
    except AssertionError as exc:raise ValueError('SSOD units or qualification replay differs') from exc
    if expected.STATION.nunique()!=1 or metadata['stations'][0]['id']!=STATION or expected.LONGITUDE.nunique()!=1 or expected.LATITUDE.nunique()!=1:
        raise ValueError('SSOD station reference differs')
    if metadata['location']['coordinates']!=[float(expected.LONGITUDE.iloc[0]),float(expected.LATITUDE.iloc[0])]:raise ValueError('Station coordinates differ')
    days=pd.date_range('2018-01-01','2026-10-31')
    for delay in protocol['ssod']['publication_delay_scenarios_hours']:
        rebuilt=ssod_for_kst_days(expected,days,delay);aligned=pd.read_parquet(directory/f'ssod_kst_context_delay{delay}h.parquet')
        try:pd.testing.assert_frame_equal(rebuilt,aligned,check_exact=True)
        except AssertionError as exc:raise ValueError('UTC/KST availability replay differs') from exc
    mapping_path=repository/'data/seoul_daily_holdout/2026-11-04/collection.json'
    if digest(mapping_path)!=receipt['station_map_source_sha256']:raise ValueError('Station map source changed')
    mapping=read(mapping_path)['station_map'];gas=[]
    for pollutant in GASES:
        for month in protocol['gases']['months_2026']:
            path=directory/'raw/seoul'/f'{pollutant}-2026-{month:02d}.json';source=read(path.with_suffix('.json.receipt.json'))
            if source['status']!=200 or source['sha256']!=digest(path) or source['request']['pollutantType']!=pollutant:raise ValueError('Unverified gas response')
            table=seoul_gas_observations(read(path),2026,month,mapping,pollutant);table['source_file']=path.relative_to(directory).as_posix();gas.append(table)
    gas=pd.concat(gas,ignore_index=True)
    try:pd.testing.assert_frame_equal(gas,pd.read_parquet(directory/'seoul_gases_provisional_2026.parquet'),check_exact=True)
    except AssertionError as exc:raise ValueError('Gas unit/date/missingness replay differs') from exc
    if len(actual)!=receipt['weather_rows'] or len(gas)!=receipt['gas_rows']:raise ValueError('Covariate case counts differ')
    for pollutant in GASES:
        if int(gas.loc[gas.pollutant.eq(pollutant),'value'].notna().sum())!=receipt['gas_numeric_counts'][pollutant]:raise ValueError('Gas completeness differs')
    from clicomap.data_access.replay_copollutants import MANIFEST,observation_days
    manifest=read(MANIFEST);old=repository/'clicomap/data'/manifest['inputs']['daily']['path']
    if digest(old)!=manifest['inputs']['daily']['sha256']:raise ValueError('Historic gas manifest differs')
    historical=observation_days(pd.read_parquet(old));historical=historical.loc[historical.sgg_code.isin(mapping.values())]
    try:pd.testing.assert_frame_equal(historical.reset_index(drop=True),pd.read_parquet(directory/'seoul_gases_historic_2018_2025.parquet'),check_exact=True)
    except AssertionError as exc:raise ValueError('Historic gas observation-day replay differs') from exc
    reference_path=repository/'clicomap/data/processed/model_improvement/intraday_fresh_lagged.parquet'
    if digest(reference_path)!=receipt['reference_gas_sha256']:raise ValueError('Gas overlap reference changed')
    reference=observation_days(pd.read_parquet(reference_path))
    for pollutant,(field,unit,_) in GASES.items():
        paired=gas.loc[gas.pollutant.eq(pollutant)&gas.date.lt('2026-03-01')].merge(reference[['sgg_code','date',field]],on=['sgg_code','date'],validate='one_to_one')
        difference=(paired.value-paired[field]).abs().dropna();reported=receipt['overlap'][pollutant]
        if len(difference)!=reported['n'] or unit!=reported['unit']:raise ValueError('Gas overlap count/unit differs')
        if not np.allclose([difference.mean(),difference.max(),difference.quantile(.95)],
            [reported['mean_absolute_difference'],reported['max_absolute_difference'],reported['p95_absolute_difference']],rtol=1e-12,atol=1e-12):raise ValueError('Gas overlap numeric replay differs')
    return dict(weather_rows=len(actual),weather_stations=int(actual.STATION.nunique()),gas_rows=len(gas),reused_gas_rows=len(historical),
        publication_times_verified=False,no_model_promotion=True,raw_numeric_replay=True)
