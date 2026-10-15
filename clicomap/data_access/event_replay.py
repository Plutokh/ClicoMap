"""Quality-scoped observations with optional evaluated hindcasts, never policy simulation."""
import math
import numpy as np
import pandas as pd
from .policy_history import quality_checked_observations
from .replay_copollutants import FIELDS as COPOLLUTANTS
from .replay_predictions import attach_predictions, comparison_summary, PLOT_NUMBERS
from .replay_revision import attach_revision, revision_summary, PLOT_FIELDS as REVISION_FIELDS, SIGNALS as REVISION_SIGNALS

FIELDS = {
    'pm25': ('PM2.5 관측', 'µg/m³'),
    'wind_speed_mean_ms': ('풍속', 'm/s'),
    'pblh_m': ('대기 혼합 높이', 'm'),
    'precipitation_mm': ('강수량', 'mm/일'),
    'temperature_2m_c': ('기온', '°C'),
}
WEATHER = tuple(k for k in FIELDS if k != 'pm25')
COMPONENTS = ('u10_ms', 'v10_ms')


def nearby_regions(geo, region):
    geo = geo.copy()
    geo['sgg_code'] = geo.sgg_code.astype(str).str.zfill(5)
    if geo.sgg_code.duplicated().any() or region not in set(geo.sgg_code):
        raise ValueError('선택 지역의 고유한 경계가 필요합니다.')
    centers = geo.to_crs(5179).geometry.centroid
    selected = geo.index[geo.sgg_code.eq(region)][0]
    distances = centers.distance(centers.loc[selected]) / 1000
    neighbors = geo.loc[~geo.sgg_code.eq(region) & distances.le(75)].assign(distance_km=distances)
    neighbors = neighbors.sort_values(['distance_km', 'sgg_code']).head(5)
    codes = [region, *neighbors.sgg_code.tolist()]
    result = geo.set_index('sgg_code').loc[codes].reset_index()
    result['distance_km'] = [0., *neighbors.distance_km.tolist()]
    return result


def wind_direction(u, v):
    """Meteorological FROM bearing. Daily vector cancellation is not calm wind."""
    if u is None or v is None or not np.isfinite([u, v]).all() or math.hypot(u, v) < .1:
        return None
    return float((180 + math.degrees(math.atan2(u, v))) % 360)


def _number(value):
    return float(value) if pd.notna(value) and np.isfinite(value) else None


def _unique_dates(frame, label):
    frame = frame.copy(deep=True)
    frame['sgg_code'] = frame.sgg_code.astype(str).str.zfill(5)
    frame['date'] = pd.to_datetime(frame.date, errors='coerce')
    if frame.date.isna().any() or frame.duplicated(['sgg_code', 'date']).any():
        raise ValueError(f'{label}의 지역·날짜가 없거나 중복되었습니다.')
    if 'timezone' in frame and not frame.timezone.eq('Asia/Seoul').all():
        raise ValueError(f'{label}는 한국시간 일별 자료여야 합니다.')
    return frame


def quality_checked_weather(weather):
    """Copy and mask unqualified daily fields while retaining source metadata."""
    met = _unique_dates(weather, '기상') if not weather.empty else pd.DataFrame(columns=['sgg_code','date'])
    required = {'quality_flag', 'is_interpolated', 'valid_hours'}
    qualified = (met.quality_flag.isin(['reanalysis', 'asos_idw']) & met.is_interpolated.eq(False)
                 & met.valid_hours.eq(24)) if required <= set(met) else pd.Series(False, index=met.index)
    for field in (*WEATHER, *COMPONENTS):
        values = pd.to_numeric(met[field], errors='coerce').replace([np.inf,-np.inf],np.nan) if field in met else pd.Series(np.nan,index=met.index)
        if field in ('wind_speed_mean_ms','pblh_m','precipitation_mm'):
            values = values.where(values.ge(0))
        met[field] = values.where(qualified)
    return met


def prepare_event_replay(observed, weather, geo, region, event, other_events=(), *, copollutants=None, predictions=None, revisions=None,v4_replay=None):
    """15 real daily frames with fixed geographic membership and complete baselines."""
    area = nearby_regions(geo, region)
    codes = area.sgg_code.tolist()
    when = pd.Timestamp(event['date'])
    dates = pd.date_range(when-pd.Timedelta(days=7), when+pd.Timedelta(days=7))
    obs = _unique_dates(observed, '관측')
    obs = quality_checked_observations(obs)
    obs['pm25'] = pd.to_numeric(obs.pm25, errors='coerce').where(lambda x: np.isfinite(x) & x.ge(0))
    met = quality_checked_weather(weather)
    fields = {**FIELDS, **COPOLLUTANTS}
    gases = _unique_dates(copollutants, '오염물질') if copollutants is not None and not copollutants.empty else pd.DataFrame(columns=['sgg_code','date',*COPOLLUTANTS])
    for field in COPOLLUTANTS:
        values = pd.to_numeric(gases[field], errors='coerce')
        gases[field] = values.where(np.isfinite(values) & values.ge(0))
    daily = []
    baseline = {}
    for code in codes:
        frame = pd.DataFrame({'date':dates})
        local_obs = obs.loc[obs.sgg_code.eq(code), ['date','pm25']]
        local_met = met.loc[met.sgg_code.eq(code), ['date',*WEATHER,*COMPONENTS]]
        frame = frame.merge(local_obs,on='date',how='left',validate='one_to_one').merge(local_met,on='date',how='left',validate='one_to_one')
        frame = frame.merge(gases.loc[gases.sgg_code.eq(code), ['date',*COPOLLUTANTS]],on='date',how='left',validate='one_to_one')
        frame['region'] = code
        frame['wind_from_deg'] = [wind_direction(_number(u),_number(v)) for u,v in zip(frame.u10_ms,frame.v10_ms)]
        daily.append(frame)
        prior = frame.loc[frame.date.between(when-pd.Timedelta(days=3),when-pd.Timedelta(days=1))]
        baseline[code] = {field:dict(valid_days=int(prior[field].notna().sum()),
            mean=_number(prior[field].mean()) if prior[field].notna().sum()==3 else None) for field in fields}
    daily = pd.concat(daily,ignore_index=True)
    daily = attach_predictions(daily, predictions)
    daily = attach_revision(daily, revisions)
    if v4_replay is not None:
        from .v4_replay import attach
        daily=attach(daily,*v4_replay)
    shapes = area.to_crs(3857)
    minx,miny,maxx,maxy = shapes.total_bounds
    span = max(maxx-minx, (maxy-miny)*1.65, 100.)
    left=(minx+maxx-span)/2; top=(miny+maxy+span/1.65)/2
    def point(x,y): return [round(16+(x-left)/span*448,2),round(12+(top-y)/span*448,2)]
    regions = []
    for row in shapes.itertuples():
        geometry = row.geometry.simplify(120,preserve_topology=True)
        polygons = list(geometry.geoms) if geometry.geom_type=='MultiPolygon' else [geometry]
        paths=[]
        for polygon in polygons:
            for ring in [polygon.exterior,*polygon.interiors]:
                coordinates=[point(x,y) for x,y in ring.coords]
                paths.append('M'+' L'.join(f'{x},{y}' for x,y in coordinates)+' Z')
        center=geometry.representative_point()
        name=(str(getattr(row,'sido_name',''))+' '+str(getattr(row,'sgg_short_name',row.sgg_code))).strip()
        regions.append(dict(code=row.sgg_code,name=name,distance_km=round(row.distance_km,1),path=' '.join(paths),
            center=point(center.x,center.y),in_announced_scope=row.sgg_code[:2] in event['sido_prefixes']))
    frames=[]
    for day in dates:
        rows=daily.loc[daily.date.eq(day)]
        values={row.region:{field:_number(getattr(row,field)) for field in (*fields,'wind_from_deg',*PLOT_NUMBERS,*REVISION_FIELDS,*REVISION_SIGNALS.values())} for row in rows.itertuples()}
        selected = rows.loc[rows.region.eq(region)].iloc[0]
        prediction = {key:(selected[key].date().isoformat() if pd.notna(selected[key]) else None)
                      for key in ('prediction_input_date','prediction_train_end','prediction_calibration_end')}
        prediction.update(model=selected.prediction_model if pd.notna(selected.prediction_model) else None,
            status=selected.prediction_status,
            inputs_imputed=bool(selected.prediction_inputs_imputed) if pd.notna(selected.prediction_inputs_imputed) else None)
        revision={key:(pd.Timestamp(selected[key]).date().isoformat() if pd.notna(selected[key]) else None)
                  for key in ('revision_input_date','revision_train_end','revision_calibration_end')}
        revision.update(model=selected.revision_model if pd.notna(selected.revision_model) else None,status=selected.revision_status)
        neighbors=[values[c]['pm25'] for c in codes[1:]]
        neighbor_mean=float(np.mean(neighbors)) if neighbors and all(v is not None for v in neighbors) else None
        frames.append(dict(date=day.date().isoformat(),relative_day=int((day-when).days),values=values,prediction=prediction,revision=revision,
            neighbor_pm25=neighbor_mean,neighbor_valid=sum(v is not None for v in neighbors),
            other_announcements=[dict(date=e['date'],label=e.get('title',e['date']+' 비상저감조치'),stage=e.get('evidence_stage','announcement'))
                for e in other_events if e['id']!=event['id'] and e['date']==day.date().isoformat() and region[:2] in e['sido_prefixes']]))
    finite=daily.pm25.dropna()
    sources=sorted(weather.source.dropna().astype(str).unique()) if 'source' in weather else []
    return dict(version=1,region=region,regions=regions,event=event,frames=frames,baseline=baseline,
        fields=[dict(key=k,label=v[0],unit=v[1],digits=2 if k=='co_ppm' else 1,
                     group='다른 오염물질' if k in COPOLLUTANTS else '기상' if k in WEATHER else '기준 농도') for k,v in fields.items()],
        initial_index=7,color_max=max(75,int(math.ceil(finite.max()/10)*10)) if len(finite) else 75,
        prediction_summary=comparison_summary(daily.loc[daily.region.eq(region)]),
        revision_summary=revision_summary(daily.loc[daily.region.eq(region)]),
        weather_sources=sources,quality=dict(observed_valid_days=int(daily.pm25.notna().sum()),
            expected_region_days=len(dates)*len(codes),weather_valid_days=int(daily[list(WEATHER)].notna().all(axis=1).sum())),
        interpretation='observed_context_not_causal_policy_effect',resolution='KST_daily_no_interpolation'),daily
