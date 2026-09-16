"""Reproduce the public-source v2 audit without modifying v1 or forecast artifacts."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import json
import re
from functools import lru_cache
from datetime import datetime, timezone
import pandas as pd
from clicomap.pipeline.kospo_audit import sha256
from clicomap.pipeline.kospo_additional_audit import generation_long, annual_generation, revise_fuel_history, reconcile_emissions

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT/'clicomap/data/raw/policy_evidence_v2/kospo'
OUT = ROOT/'clicomap/data/processed/policy_evidence_v2/kospo'
V1 = ROOT/'clicomap/data/processed/policy_evidence_v1/kospo'
sha256 = lru_cache(maxsize=None)(sha256)


def save_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf-8')


def save_csv(name, frame):
    frame.to_csv(OUT/(name+'.csv'), index=False, encoding='utf-8-sig')


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    # These public page/assets were collected with verified Windows curl.
    for name, url in {'air_discharge.html':'https://air.kospo.co.kr/discharge/',
                      'air_density.html':'https://air.kospo.co.kr/density/',
                      'air_density.js':'https://air.kospo.co.kr/assets/density-c59b7a34.js'}.items():
        p=RAW/name; meta=p.with_name(p.name+'.source.json')
        if p.exists() and not meta.exists():
            save_json(meta, dict(id=p.stem+('_script' if p.suffix=='.js' else ''), url=url, downloaded=True, transport='curl_schannel_verified',
                captured_at_utc=datetime.fromtimestamp(p.stat().st_mtime,timezone.utc).isoformat(),
                local_file=str(p.relative_to(ROOT)), bytes=p.stat().st_size, sha256=sha256(p)))
    inventory=[]
    for p in sorted(RAW.glob('*.source.json')):
        r=json.loads(p.read_text(encoding='utf-8'))
        if r.get('downloaded'):
            local=ROOT/r['local_file']
            assert local.exists() and sha256(local)==r['sha256'], p.name
        inventory.append(r)
    save_json(OUT/'source_inventory.json',inventory)
    fuel_schema=json.loads(re.search(r'const swaggerJson = `(.*?)`;', (RAW/'fuel_api.html').read_text(encoding='utf-8'),re.S).group(1))
    save_json(OUT/'fuel_import_api.swagger.json',fuel_schema)
    gen=generation_long(pd.read_csv(RAW/'generation_by_fuel.csv',encoding='cp949'),sha256(RAW/'generation_by_fuel.csv'))
    annual=annual_generation(gen)
    save_csv('generation_fuel_month',gen);save_csv('generation_fuel_year',annual)
    save_csv('activity_quality_exceptions',gen.loc[~gen.activity_status.eq('reported_positive')])
    v1=pd.read_csv(V1/'emissions_long.csv',dtype={'unit_label':str})
    revised=revise_fuel_history(v1)
    save_csv('emissions_long',revised)
    save_csv('fuel_history_status_changes',revised.loc[revised.value_status.ne(revised.v1_value_status)])
    # Human transcription from visually checked PDF tables. Values are displayed integers.
    erows=[]
    for edition, page, years, values in [
        (2023,47,[2020,2021,2022],{'NOx':[6240,5982,5828],'SOx':[3977,4561,4141],'total_dust':[358,361,375]}),
        (2024,64,[2021,2022,2023],{'NOx':[5982,5828,4192],'SOx':[4561,4141,2527],'total_dust':[361,375,294]})]:
        sid=f'sustainability_{edition}_ksa'
        for pollutant, vals in values.items():
            for year,value in zip(years,vals):
                erows.append(dict(source_id=sid, report_edition=edition, pdf_page=page,year=year,pollutant=pollutant,
                    report_tonnes=value, source_sha256=sha256(RAW/(sid+'.pdf')), extraction='visual_verified_transcription'))
    emission_evidence=pd.DataFrame(erows)
    save_csv('report_emissions_evidence',emission_evidence)
    ec=reconcile_emissions(revised,emission_evidence)
    save_csv('emissions_reconciliation_all_vintages',ec)
    latest=ec.sort_values('report_edition').drop_duplicates(['year','pollutant'],keep='last').sort_values(['year','pollutant'])
    save_csv('emissions_reconciliation_latest',latest)
    overlap=emission_evidence.pivot(index=['year','pollutant'],columns='report_edition',values='report_tonnes').dropna().reset_index()
    overlap['equal']=overlap[2023].eq(overlap[2024]);save_csv('emissions_report_vintage_overlap',overlap)
    # Compare named categories only; do not distribute totals to individual generators.
    annual_values={'coal':([29481532,33367175,33526110],'기력 유연탄',0.5),
        'combined':([12510859+16169,15965711+118190,16410340+246770],'복합화력 LNG + 유류',1.0),
        'small_hydro':([8486,13449,11554],'소수력',0.5),
        'solar':([29640,37802,43193],'태양',0.5),'wind':([76612,74132,81301],'풍력',0.5),
        'heavy_oil':([764205,766691,909193],'바이오: 중유와의 대응은 잠정',0.5),
        'fuel_cell':([492521,637520,690489],'연료전지',0.5)}
    grows=[]
    for fuel,(vals,label,tolerance) in annual_values.items():
        for year,value in zip([2020,2021,2022],vals):
            grows.append(dict(year=year,fuel_category=fuel,report_mwh=value,source_category=label,
                rounding_tolerance_mwh=tolerance,mapping_status='provisional_label_mapping' if fuel=='heavy_oil' else 'named_category_comparison',
                source_id='sustainability_2023_ksa',pdf_page=53,source_sha256=sha256(RAW/'sustainability_2023_ksa.pdf')))
    ge=pd.DataFrame(grows);save_csv('report_generation_evidence',ge)
    gc=ge.merge(annual,on=['year','fuel_category'],validate='1:1',how='left')
    gc['difference_mwh']=gc.reported_subtotal_mwh-gc.report_mwh
    gc['within_rounding_on_available_values']=gc.difference_mwh.abs().le(gc.rounding_tolerance_mwh)
    gc['comparison_status']='difference_requires_review'
    gc.loc[gc.within_rounding_on_available_values,'comparison_status']='rounding_consistent'
    gc.loc[gc.mapping_status.eq('provisional_label_mapping'),'comparison_status']='provisional_scope_match_only'
    gc.loc[gc.invalid_months.gt(0),'comparison_status']='capacity_denominator_requires_review'
    gc.loc[gc.observed_months.ne(12) | gc.nonmissing_months.ne(12),'comparison_status']='incomplete_monthly_source'
    save_csv('generation_reconciliation',gc)
    policies=[dict(candidate_id='hadong_control_program_units_1_4_6_7',plant_id='hadong',
        source_id='sustainability_2023_ksa',pdf_page=28,target_unit_labels=['1','4','6','7'],
        evidence='Annual environmental equipment diagnostics and component replacement; concurrent operational measures.',
        date_precision='report_period_only',actual_operation_date=None,policy_effect_eligible=False),
        dict(candidate_id='namjeju_cc_diesel_to_lng',plant_id='namjeju_cc',source_id='sustainability_2024_ksa',pdf_page=36,
        target_unit_labels=[],evidence='Diesel used since 2020 due to pipeline delay; later LNG transition reported. About 40% reduction is an operator claim, not an independent estimate.',
        corroborating_source='sustainability_2023_ksa PDF28',date_precision='undated_retrospective_claim',
        actual_operation_date=None,policy_effect_eligible=False)]
    for p in policies:p['source_sha256']=sha256(RAW/(p['source_id']+'.pdf'))
    save_json(OUT/'additional_policy_evidence.json',policies)
    # Conditional descriptive coal panel: two-plant reported numerator / company coal denominator.
    coal=revised.loc[revised.plant_id.isin(['hadong','samcheok'])].groupby(['month','pollutant']).agg(
        reported_emissions_kg=('reported_value_kg','sum'),reported_units=('reported_unit_key','nunique'),
        unresolved_values=('reviewed_value_kg',lambda s:s.isna().sum())).reset_index()
    coal=coal.merge(gen.loc[gen.fuel_category.eq('coal'),['month','generation_kwh']],on='month',how='inner',validate='m:1')
    coal['conditional_reported_kg_per_mwh']=coal.reported_emissions_kg/(coal.generation_kwh/1000).where(coal.generation_kwh.gt(0))
    coal['scope_equivalence_verified']=False
    coal['interpretation']='descriptive_two_plant_coal_ratio_not_unit_policy_effect'
    coal['policy_effect_eligible']=False
    save_csv('coal_descriptive_panel',coal)
    s=dict(generation_months=int(gen.month.nunique()),generation_rows=len(gen),first_month=gen.month.min(),last_month=gen.month.max(),
        missing_generation_cells=int(gen.generation_kwh.isna().sum()),missing_capacity_cells=int(gen.capacity_kw.isna().sum()),
        missing_calendar_months=[str(x) for x in pd.period_range(gen.month.min(),gen.month.max(),freq='M').difference(pd.PeriodIndex(gen.month.unique(),freq='M'))],
        duplicate_month_fuel_keys=int(gen.duplicated(['month','fuel_category']).sum()),
        capacity_factor_above_one=int(gen.capacity_factor.gt(1).sum()),
        generation_comparison_status=gc.comparison_status.value_counts().to_dict(),
        revised_historical_fuel_cells=int(revised.value_status.eq('historical_fuel_measurement_unresolved').sum()),
        revised_historical_positive_cells=int((revised.value_status.eq('historical_fuel_measurement_unresolved') & revised.reported_value_kg.gt(0)).sum()),
        remaining_positive_scope_conflicts=int(revised.value_status.eq('positive_conflicts_with_published_scope').sum()),
        emissions_latest_comparisons=len(latest),emissions_outside_integer_rounding=int((~latest.within_integer_rounding).sum()),
        vintage_overlap_comparisons=len(overlap),vintage_overlap_equal=int(overlap.equal.sum()),
        coal_panel_rows=len(coal),actual_operation_dates_verified=0,policy_effect_validated=False,
        readiness='partial_activity_validation_policy_evidence_insufficient')
    save_json(OUT/'audit_summary.json',s)
    print(json.dumps(s,ensure_ascii=False,indent=2))


if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
