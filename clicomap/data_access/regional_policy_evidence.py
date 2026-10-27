"""Additive regional evidence; frozen annual evidence remains byte-identical."""
from pathlib import Path
import json
import hashlib
import pandas as pd
from .paths import REPOSITORY
from .long_term_history import ROOT as LEGACY_ROOT, load_bundle

ROOT=REPOSITORY/'data/regional_policy_evidence/2026-10-15'
EMISSION_FIELDS={'road_nox_tpy':('도로이동 NOx 인벤토리','t/년'),
    'industry_nox_tpy':('산업 연소·생산공정 NOx 인벤토리','t/년'),
    'primary_pm25_tpy':('전체 부문 1차 PM2.5 인벤토리','t/년')}


def load_combined_bundle(regional_root=ROOT):
    original=load_bundle(LEGACY_ROOT)
    extra=load_bundle(regional_root)
    for key in ('sources','fields'):
        if set(original[key]) & set(extra[key]):
            raise ValueError('중복된 지역 시행 근거 식별자입니다.')
        original[key].update(extra[key])
    original['cases'].extend(extra['cases']);original['records'].extend(extra['records'])
    original['missing']=list(dict.fromkeys(original['missing']+extra['missing']))
    return original


def load_analysis(root=ROOT):
    root=Path(root);manifest=json.loads((root/'analysis_manifest.json').read_text(encoding='utf-8'))
    for name, sha in manifest['outputs'].items():
        if Path(name).name!=name or hashlib.sha256((root/name).read_bytes()).hexdigest()!=sha:
            raise ValueError('지역 시행 분석 기록이 검토 결과와 다릅니다.')
    return json.loads((root/'readiness.json').read_text(encoding='utf-8'))


def annual_actual_rows(bundle,case_id):
    """Exclude plans and cumulative/partial periods from annual chart lines."""
    return [r for r in bundle['records'] if r['case_id']==case_id and r['status']=='actual'
            and r.get('aggregation','annual')=='annual']


def emission_context(capss,region,years):
    local=capss.loc[capss.sgg_code.astype(str).eq(str(region))].copy()
    if local.duplicated(['year','sector']).any():raise ValueError('CAPSS 부문·연도 중복')
    local=local.loc[local.quality_flag.isin(['observed','reported_inventory_subtotal']) & local.is_interpolated.eq(False)]
    specifications={'road_nox_tpy':(['도로이동오염원'],'nox_tpy'),
        'industry_nox_tpy':(['에너지산업 연소','제조업 연소','생산공정'],'nox_tpy'),
        'primary_pm25_tpy':(None,'pm25_tpy')}
    rows=[]
    for year in years:
        for field,(sectors,column) in specifications.items():
            data=local.loc[local.year.eq(year)]
            if sectors is not None:data=data.loc[data.sector.isin(sectors)]
            expected=len(sectors) if sectors else 13
            values=pd.to_numeric(data[column],errors='coerce').where(lambda v:v.ge(0))
            value=float(values.sum()) if values.notna().sum()==expected else None
            row=dict(year=int(year),field=field,value=value,scope=str(region),status='inventory_context')
            if not data.empty and data.quality_flag.eq('reported_inventory_subtotal').all():
                row.update(status='reported_inventory_subtotal',physical_inventory_complete=False,
                    detail_blank_cells=int(data[column+'_blank_cells'].sum()),
                    source_sha256=sorted(data.source_sha256.unique().tolist()))
            rows.append(row)
    return pd.DataFrame(rows)
