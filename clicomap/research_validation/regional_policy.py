"""Annual context and fiscal components with explicit identifiability gates."""
import numpy as np
import pandas as pd
from .policy_reliability import Ridge
from .normal_context import WEATHER


def fixed_weather_explanation(panel):
    """One fixed pre-2022 explanatory model for all compared 2022-2025 days.

    This avoids mistaking annual refit/centering changes for weather movement.
    Actual same-day weather is allowed only for retrospective associations.
    """
    data=panel.set_index('date').sort_index()
    if data.index.duplicated().any():raise ValueError('Duplicate date')
    x=data[list(WEATHER)].copy()
    for field in ['pblh_m','precipitation_mm']:x[field]=np.log1p(x[field])
    phase=2*np.pi*(x.index.dayofyear-1)/365.25
    for k in (1,2):
        x[f'sin_{k}']=np.sin(phase*k);x[f'cos_{k}']=np.cos(phase*k)
    x['weekend']=(x.index.dayofweek>=5).astype(float)
    x['trend_year']=(x.index-pd.Timestamp('2018-01-01')).days/365.25
    eligible=data.pm25.notna() & x.notna().all(axis=1)
    train=eligible&(x.index.year<=2020);validation=eligible&(x.index.year==2021)
    test=eligible&(x.index.year>=2022)
    if train.sum()<365 or validation.sum()<90:raise ValueError('Insufficient fixed pre-2022 history')
    trials=[]
    for alpha in (.1,1.,10.,100.):
        model=Ridge.fit(x.loc[train],data.pm25.loc[train],alpha)
        trials.append((float(np.abs(model.predict(x.loc[validation])-data.pm25.loc[validation]).mean()),alpha))
    alpha=min(trials)[1];model=Ridge.fit(x.loc[train|validation],data.pm25.loc[train|validation],alpha)
    terms=model.contributions(x.loc[test])
    predicted=model.predict(x.loc[test])
    weather=terms[list(WEATHER)].sum(axis=1).to_numpy()
    daily=pd.DataFrame(dict(date=x.index[test],observed=data.pm25.loc[test].to_numpy(),weather_sum=weather,
        same_calendar_mean_weather=predicted-weather,unexplained_residual=data.pm25.loc[test].to_numpy()-predicted))
    receipt=dict(train_end='2021-12-31',selected_alpha=alpha,train_n=int((train|validation).sum()),
        columns=model.columns,coefficient=model.coefficient.tolist(),mean=model.mean.tolist(),scale=model.scale.tolist(),
        negative_prediction_days=int((predicted<0).sum()),
        weather_outside_training_range_days=int(((x.loc[test,list(WEATHER)]<x.loc[train|validation,list(WEATHER)].min())|
            (x.loc[test,list(WEATHER)]>x.loc[train|validation,list(WEATHER)].max())).any(axis=1).sum()),
        interpretation='Fixed retrospective weather association; no causal attribution, no issued forecast')
    return receipt,daily


def qualified_annual(daily, fields, minimum_fraction=.75):
    """Every field keeps its own calendar-day denominator and legitimate gaps."""
    data=daily.copy();data['date']=pd.to_datetime(data.date)
    if data.duplicated(['sgg_code','date']).any():
        raise ValueError('Duplicate region/day')
    rows=[]
    for (region,year), group in data.groupby(['sgg_code',data.date.dt.year]):
        expected=366 if pd.Timestamp(year=int(year),month=12,day=31).is_leap_year else 365
        for field in fields:
            values=pd.to_numeric(group[field],errors='coerce').replace([np.inf,-np.inf],np.nan).dropna()
            rows.append(dict(sgg_code=str(region),year=int(year),field=field,
                value=float(values.mean()) if len(values)/expected>=minimum_fraction else None,
                valid_days=len(values),expected_days=expected,aggregation='annual_daily_mean'))
    return pd.DataFrame(rows)


def paired_annual_change(daily, year, fields, minimum_fraction=.75):
    """Differences use the SAME eligible month/day in consecutive years.

    Leap day is excluded. All decomposition terms must exist on the same days,
    so observed change exactly equals calendar + weather + residual changes.
    This is an observational comparison, never an estimated treatment effect.
    """
    data=daily.copy();data['date']=pd.to_datetime(data.date)
    if data.date.duplicated().any():raise ValueError('Duplicate date')
    data=data.loc[~((data.date.dt.month==2)&(data.date.dt.day==29))].copy()
    data['day_key']=data.date.dt.strftime('%m-%d')
    past=data.loc[data.date.dt.year.eq(year-1),['day_key',*fields]]
    current=data.loc[data.date.dt.year.eq(year),['day_key',*fields]]
    paired=current.merge(past,on='day_key',suffixes=('_after','_before'),validate='one_to_one')
    columns=[f+s for f in fields for s in ('_after','_before')]
    paired=paired.loc[np.isfinite(paired[columns].to_numpy(dtype=float)).all(axis=1)]
    enough=len(paired)/365>=minimum_fraction
    return dict(year=int(year),paired_days=len(paired),expected_days=365,
        **{f+'_change':float((paired[f+'_after']-paired[f+'_before']).mean()) if enough else None for f in fields},
        policy_effect_ug_m3=None,untreated_control_verified=False)


def fiscal_profile(records,year):
    """Use reviewed annual paid funding components; no planned ratio allocation."""
    rows=[r for r in records if r['year']==year and r['status']=='actual'
          and r.get('aggregation','annual')=='annual']
    values={r['field']:r['value'] for r in rows}
    fields=['national_paid_mkrw','city_paid_mkrw','district_paid_mkrw']
    ready=all(f in values for f in fields)
    total=sum(values[f] for f in fields)*1e6 if ready else None
    private=values.get('private_financing_mkrw')
    reported=values.get('reported_total_mkrw')
    gap=(reported-sum(values[f] for f in fields)-private)*1e6 if ready and private is not None and reported is not None else None
    return dict(year=year,price_year=year,basis='whole_program_annual_reported_execution',
        public_outlay_krw=total,district_own_outlay_krw=values.get('district_paid_mkrw',np.nan)*1e6 if ready else None,
        national_outlay_krw=values.get('national_paid_mkrw',np.nan)*1e6 if ready else None,
        city_outlay_krw=values.get('city_paid_mkrw',np.nan)*1e6 if ready else None,
        private_financing_krw=private*1e6 if private is not None else None,
        reported_total_minus_components_krw=round(gap,2) if gap is not None else None,
        fiscal_ready=ready,unit_cost_krw=None,social_resource_cost_krw=None,
        missing=['同一 지급 코호트의 시설별 총자원비·유지관리비','실제 중단시간·추가 시간손실·생산손실',
                 '보조금 이전지출과 자원 사용을 연결한 비용 명세'],
        interpretation='Reported public execution, not final audited settlement or marginal policy rate; private financing is not gross private resource cost.')
