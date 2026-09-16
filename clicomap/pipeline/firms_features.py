"""FIRMS catalog detections, not fire emissions or measured smoke concentrations.

Zero means no selected detection in a downloaded complete annual catalog. Clouds,
overpass timing and outages can still hide fires. An unavailable catalog is NaN.
Only preceding KST calendar-day detections enter an explanatory feature.
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

from .common import fingerprint, validate_keys, write_frame, write_json
from .improvement_features import RAW_NEW, IMPROVED, geometry_table

COUNTRIES = ['Republic_of_Korea', 'Dem_Rep_Korea', 'China']


def parse_detections(raw):
    expected = ['latitude','longitude','acq_date','acq_time','confidence','frp','type']
    if not set(expected) <= set(raw):
        raise ValueError('Unexpected FIRMS schema')
    hour = pd.to_numeric(raw.acq_time, errors='raise')
    if not hour.mod(1).eq(0).all() or not hour.floordiv(100).between(0,23).all() or not hour.mod(100).between(0,59).all():
        raise ValueError('FIRMS acquisition time must be UTC HHMM')
    utc = pd.to_datetime(raw.acq_date, utc=True) + pd.to_timedelta(hour.floordiv(100), unit='h') + pd.to_timedelta(hour.mod(100), unit='m')
    out = raw.copy()
    out['date'] = utc.dt.tz_convert('Asia/Seoul').dt.tz_localize(None).dt.normalize()
    if not np.isfinite(out[['latitude','longitude']]).all().all():
        raise ValueError('Invalid FIRMS coordinates')
    if not out.latitude.between(-90,90).all() or not out.longitude.between(-180,180).all():
        raise ValueError('Invalid FIRMS coordinates')
    # Invalid FRP is quarantined, not converted to zero. Raw files are preserved
    # and the excluded count is recorded by the caller.
    out = out.loc[out['type'].eq(0) & out.confidence.str.lower().isin(['n','h'])
                  & np.isfinite(out.frp) & out.frp.ge(0)]
    return out


def build_fire_features(directory=RAW_NEW / 'firms'):
    directory = Path(directory)
    frames, sources, years, counts = [], [], [], []
    for year in range(2018, 2027):
        files = [directory / f'viirs-snpp_{year}_{c}.csv' for c in COUNTRIES]
        if not all(p.exists() for p in files):
            continue
        years.append(year)
        for path in files:
            sidecar = json.loads(path.with_name(path.name + '.source.json').read_text())
            stamp = fingerprint(path)
            if stamp['sha256'] != sidecar['sha256']:
                raise ValueError('Raw FIRMS hash changed')
            raw = pd.read_csv(path)
            if not pd.to_datetime(raw.acq_date).dt.year.eq(year).all():
                raise ValueError('Unexpected year in annual FIRMS file')
            detected = parse_detections(raw)
            # Only the clearly defined upwind East Asia study box is retained.
            keep = detected.latitude.between(25,45) & detected.longitude.between(110,135)
            filtered = detected.loc[keep, ['latitude','longitude','date','frp','acq_date','acq_time']].copy()
            filtered['country_file'] = path.name
            frames.append(filtered)
            sources.append(stamp)
            counts.append({'file':path.name, 'raw_rows':len(raw), 'selected_vegetation_in_box':len(filtered),
                           'quarantined_invalid_frp':int((~np.isfinite(raw.frp) | raw.frp.lt(0)).sum()),
                           'raw_type_counts':{str(k):int(v) for k,v in raw['type'].value_counts().items()}})
    if not years:
        raise ValueError('No complete three-country annual catalog')
    events = pd.concat(frames, ignore_index=True)
    # Do not merge independent satellite passes; this is a detection-sum proxy.
    duplicates = events.duplicated(['latitude','longitude','acq_date','acq_time'])
    if duplicates.any():
        raise ValueError('Duplicate detections across country files; inspect before using')
    geo = geometry_table().set_index('sgg_code')
    dates = pd.date_range(f'{min(years)}-01-01', f'{max(years)+1}-12-31')
    records = []
    event_days = {day:group for day,group in events.groupby('date')}
    for target in dates:
        prior = target - pd.Timedelta(days=1)
        # KST prior day spans two UTC dates. Both catalogs must exist.
        complete = prior.year in years and (prior - pd.Timedelta(days=1)).year in years
        result = geo.reset_index()[['sgg_code']].copy()
        result['date'] = target
        result['fire_catalog_available_lag1'] = int(complete)
        for name in ['fire_local_frp_lag1','fire_regional_frp_lag1','fire_regional_count_lag1']:
            result[name] = 0. if complete else np.nan
        ev = event_days.get(prior)
        if complete and ev is not None:
            north = (geo.latitude.to_numpy()[:,None] - ev.latitude.to_numpy()[None,:]) * 111.2
            east = (geo.longitude.to_numpy()[:,None] - ev.longitude.to_numpy()[None,:]) * 111.2 * np.cos(np.deg2rad(geo.latitude.to_numpy()[:,None]))
            distance = np.hypot(north,east)
            result['fire_local_frp_lag1'] = (distance <= 100) @ ev.frp.to_numpy()
            result['fire_regional_frp_lag1'] = (np.exp(-distance / 300) * (distance <= 1000)) @ ev.frp.to_numpy()
            result['fire_regional_count_lag1'] = (distance <= 1000).sum(axis=1)
        records.append(result)
    out = pd.concat(records, ignore_index=True)
    validate_keys(out)
    write_frame(IMPROVED / 'firms_sgg_lagged.parquet', out)
    write_frame(IMPROVED / 'firms_vegetation_events.parquet', events)
    report = {'sources':sources, 'complete_catalog_years_utc':years,
        'unavailable_years':[y for y in range(2018,2027) if y not in years], 'file_counts':counts,
        'selected_events':len(events), 'feature_rows':len(out),
        'selection':'S-NPP only; presumed vegetation type=0; nominal/high confidence; 110..135E,25..45N',
        'timing':'Previous KST calendar day; raw acquisition timestamps are UTC',
        'units':'FRP is MW per detection; sums are sampled detection proxies, NOT daily mean power or emissions',
        'zero':'No selected detection in the downloaded catalog; satellite/cloud coverage remains unknown',
        'missing':'Unavailable year remains NaN, never assumed zero fire',
        'reference':'https://www.earthdata.nasa.gov/s3fs-public/2024-07/VIIRS_C2_AF-375m_User_Guide_1.0.pdf'}
    write_json(IMPROVED / 'firms_quality.json', report)
    print(json.dumps({k:report[k] for k in ['complete_catalog_years_utc','unavailable_years','selected_events','feature_rows']}), flush=True)
    return out


if __name__ == '__main__':
    build_fire_features()


def build_harmonized():
    """Same fixed country mask for annual files and new regional API detections."""
    import geopandas as gpd
    import shapely
    boundary_path = RAW_NEW / 'boundaries/ne_10m_admin_0_countries.zip'
    geo = gpd.read_file('zip://' + str(boundary_path.resolve()))
    selected = geo.loc[geo.ADM0_A3.isin(['CHN','PRK','KOR'])]
    if len(selected) != 3 or not selected.geometry.is_valid.all():
        raise ValueError('Need three valid fixed country boundaries')
    mask = selected.geometry.union_all()
    sources, frames, utc_coverage, qc = [], [], set(), []
    annuals = RAW_NEW / 'firms'
    inputs = []
    for year in range(2018,2025):
        files = [annuals / f'viirs-snpp_{year}_{c}.csv' for c in COUNTRIES]
        if not all(p.exists() for p in files):
            raise ValueError('Missing historical country file')
        for p in files:
            inputs.append((p,p.with_name(p.name + '.source.json')))
        utc_coverage.update(pd.date_range(f'{year}-01-01', f'{year}-12-31'))
    for p in sorted((RAW_NEW / 'firms_api').glob('VIIRS_SNPP_SP_*.csv')):
        meta = json.loads(p.with_suffix('.source.json').read_text())
        if meta['area'] != '110,25,135,45' or meta['product'] != 'VIIRS_SNPP_SP':
            raise ValueError('Unexpected FIRMS API domain/product')
        dates = set(pd.date_range(meta['start'],meta['end']))
        if dates & utc_coverage:
            raise ValueError('Overlapping raw catalog dates')
        utc_coverage.update(dates)
        inputs.append((p,p.with_suffix('.source.json')))
    required = set(pd.date_range('2018-01-01','2026-02-28'))
    if not required <= utc_coverage:
        raise ValueError('FIRMS API collection is not complete through 2026-02-28')
    for p, meta_path in inputs:
        stamp = fingerprint(p)
        if stamp['sha256'] != json.loads(meta_path.read_text())['sha256']:
            raise ValueError('FIRMS source hash mismatch')
        raw = pd.read_csv(p)
        detection = parse_detections(raw)
        box = detection.latitude.between(25,45) & detection.longitude.between(110,135)
        in_country = shapely.contains_xy(mask, detection.longitude.to_numpy(), detection.latitude.to_numpy())
        subset = detection.loc[box & in_country, ['latitude','longitude','date','frp','acq_date','acq_time']].copy()
        frames.append(subset)
        sources.append(stamp)
        qc.append({'file':p.name,'raw_rows':len(raw),'selected_rows':len(subset),
                   'invalid_frp':int((~np.isfinite(raw.frp) | raw.frp.lt(0)).sum()),
                   'outside_fixed_mask_after_quality':int((box & ~in_country).sum())})
    events = pd.concat(frames,ignore_index=True)
    collisions = int(events.duplicated(['latitude','longitude','acq_date','acq_time'],keep=False).sum())
    if events.duplicated(['latitude','longitude','acq_date','acq_time','frp']).any():
        raise ValueError('Repeated harmonized detection records; inspect original brightness/scan fields')
    regions = geometry_table()
    event_days = {d:g for d,g in events.groupby('date')}
    records = []
    for day in pd.date_range('2018-01-01','2026-02-28'):
        prior = day - pd.Timedelta(days=1)
        covered = prior in utc_coverage and prior - pd.Timedelta(days=1) in utc_coverage
        row = regions[['sgg_code']].copy()
        row['date'] = day
        row['fire_catalog_available_lag1'] = int(covered)
        for name in ['fire_local_frp_lag1','fire_regional_frp_lag1','fire_regional_count_lag1']:
            row[name] = 0. if covered else np.nan
        ev = event_days.get(prior)
        if covered and ev is not None:
            north = (regions.latitude.to_numpy()[:,None] - ev.latitude.to_numpy()[None,:]) * 111.2
            east = (regions.longitude.to_numpy()[:,None] - ev.longitude.to_numpy()[None,:]) * 111.2 * np.cos(np.deg2rad(regions.latitude.to_numpy()[:,None]))
            distance = np.hypot(north,east)
            row['fire_local_frp_lag1'] = (distance <= 100) @ ev.frp.to_numpy()
            row['fire_regional_frp_lag1'] = (np.exp(-distance / 300) * (distance <= 1000)) @ ev.frp.to_numpy()
            row['fire_regional_count_lag1'] = (distance <= 1000).sum(axis=1)
        records.append(row)
    output = pd.concat(records,ignore_index=True)
    validate_keys(output)
    write_frame(IMPROVED / 'firms_harmonized_sgg_lagged.parquet', output)
    write_frame(IMPROVED / 'firms_harmonized_events.parquet', events)
    report = {'sources':sources,'country_boundary':fingerprint(boundary_path), 'qc':qc,
        'utc_coverage_start':'2018-01-01','utc_coverage_end':'2026-02-28',
        'sources_total_bytes':sum(s['size_bytes'] for s in sources),
        'selected_events':len(events),'feature_rows':len(output),
        'coordinate_minute_collision_rows':collisions,
        'domain':'Natural Earth 5.1.1 ADM0_A3 CHN/PRK/KOR intersected with 110..135E,25..45N',
        'caveats':['Cartographic boundary, not legal or exact FIRMS boundary; near-border support may differ',
                   'Annual/API use same S-NPP standard science product, not mixed sensors/NRT',
                   'Detections/FRP sums are sampled proxies, not PM emission masses',
                   'No detection does not establish no fire; cloud/overpass/outage coverage unknown',
                   'Historical catalog availability is not real-time availability',
                   'Negative FRP quarantined, original bytes retained',
                   'Coordinate-minute collisions with distinct FRP are retained as separate catalog records, not claimed to be unique physical fires',
                   'Only previous KST day, not same-day or future detections'],
        'policy_effect_validated':False}
    write_json(IMPROVED / 'firms_harmonized_quality.json', report)
    print(json.dumps({k:report[k] for k in ['selected_events','feature_rows','sources_total_bytes']}),flush=True)
    return output
