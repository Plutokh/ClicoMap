"""Execution-unit responses over explicit calendar dates and contrasted activity shapes."""
from copy import deepcopy
from datetime import date
import math
import pandas as pd
from .calendar_activity import activity,validate_profile
from .portfolio_units import build as _resolve_units,_factor
from .vehicle_cohorts import deterioration
from clicomap.scenarios.emission_inventory import SPECIES


def build(catalog,request,profile):
    r=deepcopy(request);months=r.pop('period_months',None);declared_end=r.pop('end',None)
    if months is not None and (type(months) is not int or not 1<=months<=36):raise ValueError('1..36 calendar months required')
    start=date.fromisoformat(r['start'])
    implied_end=None if months is None else (pd.Timestamp(start)+pd.DateOffset(months=months)-pd.Timedelta(days=1)).date()
    end=date.fromisoformat(declared_end) if declared_end is not None else implied_end
    if end is None or implied_end is not None and implied_end!=end:raise ValueError('Explicit end and month count disagree')
    if not start<=end<(pd.Timestamp(start)+pd.DateOffset(years=3)).date():raise ValueError('Calendar window must be positive and at most3years')
    # Only resolve static per-unit parameters/costs with the old builder. Every
    # activity/effect field is replaced below; its annual result is never exposed.
    r['years']=1
    original_budget=r['budget_krw'];original_caps={k:r[k] for k in ('bus_capacity','boiler_capacity')}
    r['budget_krw']=0 if original_budget is None else original_budget
    if original_budget is None:r.update(bus_capacity=0,boiler_capacity=0)
    out=_resolve_units(catalog,r);v=out['resolved'];vehicle=catalog['vehicle'];boiler=catalog['boiler']
    shares=validate_profile(profile)
    clock=activity(start.isoformat(),end.isoformat(),annual_gas_m3=v['annual_reference_gas_m3'],monthly_shares=shares,
        lead_days=r['lead_days'],daily_km=v['daily_km'],warranty_km=vehicle['warranty_km'])
    years=[]
    for year in sorted({row['year'] for row in clock['rows']}):
        selected=[row for row in clock['rows'] if row['year']==year]
        years.append(dict(year=year,active_days=sum(x['active_days'] for x in selected),
            vehicle_km=math.fsum(x['reference_vkt_km'] for x in selected),
            reference_gas_m3=math.fsum(x['seasonal_reference_gas_m3'] for x in selected),
            uniform_reference_gas_m3=math.fsum(x['uniform_reference_gas_m3'] for x in selected)))
    scenarios=[];bus_effects={};boiler_effects={};bus_detail=[];boiler_detail=[]
    for shape,gas in (('national_monthly',clock['seasonal_gas_m3']),('uniform_daily',clock['uniform_gas_m3'])):
        policy=gas*v['reference_efficiency']/v['policy_efficiency']
        boiler_values={s:None for s in SPECIES}
        for species,ef in boiler['reference_kg_per_1000m3'].items():
            post=boiler['policy_kg_per_1000m3'][species];base=gas*ef/1000;alt=policy*post/1000
            boiler_values[species]=base-alt
            boiler_detail.append(dict(activity_shape=shape,pollutant=species,reference_kg=base,scenario_kg=alt,reduction_kg=base-alt))
        for speed in v['speeds_kmh']:
            case=shape+'__speed_'+format(speed,'g');vals={s:None for s in SPECIES}
            for species in ('NOx','PM2.5'):
                ef,fid=_factor(vehicle['road_factors'],v['vehicle_month'],species,speed)
                base=math.fsum(row['vehicle_km']*ef*deterioration(vehicle.get('cohort_type','bus_large'),'diesel',v['vehicle_month'],row['year'],species)/1000 for row in years)
                fraction=vehicle['device_fraction']['NOx' if species=='NOx' else 'PM2_5'];alt=base*(1-fraction)
                vals[species]=base-alt
                bus_detail.append(dict(case_id=case,pollutant=species,reference_kg=base,scenario_kg=alt,reduction_kg=base-alt,factor_id=fid))
            bus_effects[case]=vals;boiler_effects[case]=deepcopy(boiler_values)
            scenarios.append(dict(id=case,activity_shape=shape,speed_kmh=speed,probability=None))
    for a,key,effects in zip(out['actions'],('bus_capacity','boiler_capacity'),(bus_effects,boiler_effects)):
        a['effects_kg']=effects
        if original_budget is None:
            a['capacity']=original_caps[key]
            a['capacity_basis']='Mathematical requirement, not eligible stock' if original_caps[key] is None else 'User declared bound, not field-verified'
    out.update(version='calendar_execution_units_v1',scenarios=scenarios,monthly_unit_activity=clock['rows'],
        yearly_unit_activity=years,bus_detail=bus_detail,boiler_detail=boiler_detail,calendar=clock,
        unit_vehicle_vkt_km=clock['vkt_km'],reference_total_gas_m3=clock['seasonal_gas_m3'],
        scenario_total_gas_m3=clock['seasonal_gas_m3']*v['reference_efficiency']/v['policy_efficiency'],
        filterable_pm_total_kg_by_shape={shape:gas*(boiler['extra_filterable_pm_total']['reference']-
            v['reference_efficiency']/v['policy_efficiency']*boiler['extra_filterable_pm_total']['policy'])/1000
            for shape,gas in (('national_monthly',clock['seasonal_gas_m3']),('uniform_daily',clock['uniform_gas_m3']))})
    out.pop('extra_filterable_pm_total_kg',None)
    out['resolved']['active_start']=clock['active_start']
    out['driving_clipped_at_warranty']=clock['vkt_km']<sum(row['active_days']*v['daily_km'] for row in years)-1e-7
    out['comparison_scope']='National2025 residential energy shape vs uniform daily gas are explicit contrasting assumptions, not probability, confidence bounds, or municipal metering. Constant monthly calorific value/volume conversion is assumed.'
    return out
