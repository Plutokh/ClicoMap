"""Recover source-provided map polygons and independently area-weight regional responses."""
from pathlib import Path
import json,re,hashlib
import numpy as np
import pandas as pd
import geopandas as gpd
from shapely.geometry import Polygon, MultiPolygon

ROOT=Path(__file__).resolve().parents[1]
RAW=ROOT/'clicomap/data/raw/lassocmaq_public_map_v1'
OUT=ROOT/'clicomap/data/processed/lassocmaq_pilot_v2'

def polygon_call(path):
    calls=[]
    for line in path.read_text(encoding='utf-8').splitlines():
        obj=json.loads(line)
        msg=obj.get('custom',{}).get('leaflet-calls',{})
        if msg.get('id')=='pm_plot':
            calls.extend(c for c in msg.get('calls',[]) if c['method']=='addPolygons')
    if len(calls)!=1:raise ValueError(f'Expected one PM map, got {len(calls)}')
    return calls[0]['args']

def build():
    OUT.mkdir(parents=True,exist_ok=True)
    path=RAW/'baseline_messages.jsonl'
    args=polygon_call(path)
    assert len(args[0])==len(args[1])==len(args[6])==5494
    assert args[1]==[f'{row}_{col}' for row in range(1,83) for col in range(1,68)]
    geoms=[]
    for feature in args[0]:
        parts=[]
        for rings in feature:
            coords=[list(zip(r['lng'],r['lat'])) for r in rings]
            parts.append(Polygon(coords[0],coords[1:]))
        geoms.append(parts[0] if len(parts)==1 else MultiPolygon(parts))
    labels=[re.fullmatch(r'Region: (.*), Value: ([-0-9.]+)',s) for s in args[6]]
    assert all(labels)
    g=gpd.GeoDataFrame(dict(export_grid_index_1based=np.arange(1,5495),
        source_grid_id=args[1],source_region_label=[m[1] for m in labels],
        source_map_rounded_baseline=[float(m[2]) for m in labels]),geometry=geoms,crs='EPSG:4326')
    assert g.geometry.is_valid.all() and not g.geometry.is_empty.any()
    response=pd.read_csv(ROOT/'clicomap/data/processed/lassocmaq_pilot_v1/grid_response_r00_r10.csv')
    error=np.abs(response.baseline_four_month_mean_ug_m3.to_numpy()-g.source_map_rounded_baseline.to_numpy())
    assert (error<=0.05000001).all(), 'Map/RDS ordering mismatch'
    # Exact map IDs + all 5494 displayed numeric fingerprints anchor the order.
    g.to_file(OUT/'source_grid.geojson',driver='GeoJSON')
    g.drop(columns='geometry').to_csv(OUT/'source_grid_index.csv',index=False)
    boundary_path=ROOT/'clicomap/data/static/sgg.geojson'
    boundary=gpd.read_file(boundary_path)
    assert len(boundary)==250 and boundary.sgg_code.is_unique
    assert boundary.geometry.is_valid.all()
    provinces=boundary[['sido_code','sido_name','geometry']].dissolve(by=['sido_code','sido_name']).reset_index()
    # Korean projected CRS in metres; common metric for intersections and denominators.
    gm=g.to_crs(5179);pm=provinces.to_crs(5179)
    pieces=gpd.overlay(pm,gm[['export_grid_index_1based','geometry']],how='intersection',keep_geom_type=True)
    pieces['intersection_area_m2']=pieces.geometry.area
    weights=pieces.drop(columns='geometry').groupby(['sido_code','sido_name','export_grid_index_1based'],as_index=False).intersection_area_m2.sum()
    coverage=weights.groupby(['sido_code','sido_name']).intersection_area_m2.sum().rename('covered_area_m2').reset_index()
    coverage=coverage.merge(pm.assign(region_area_m2=pm.geometry.area).drop(columns='geometry'),validate='one_to_one')
    coverage['coverage_fraction']=coverage.covered_area_m2/coverage.region_area_m2
    # The eastern domain excludes the small offshore islands of Gyeongbuk.
    # Preserve measured coverage and normalize only the covered boundary area.
    assert (coverage.coverage_fraction.between(.9999,1.00001)).all()
    weights=weights.merge(coverage[['sido_code','region_area_m2','covered_area_m2']],on='sido_code',validate='many_to_one')
    weights['weight']=weights.intersection_area_m2/weights.covered_area_m2
    assert np.allclose(weights.groupby('sido_code').weight.sum(),1,rtol=0,atol=1e-10)
    weights.to_csv(OUT/'province_grid_weights.csv',index=False)
    coverage.to_csv(OUT/'province_coverage.csv',index=False)
    merged=weights.merge(response,on='export_grid_index_1based',validate='many_to_one')
    cols=['baseline_four_month_mean_ug_m3','industry_r10_four_month_mean_ug_m3','delta_ug_m3','secant_ug_m3_per_reduction_percentage_point']
    for col in cols:merged[col]*=merged.weight
    regional=merged.groupby(['sido_code','sido_name'])[cols].sum().reset_index()
    regional.to_csv(OUT/'province_response_r00_r10.csv',index=False)
    audit=dict(source='public Leaflet addPolygons response',grid_count=len(g),
        explicit_source_grid_ids=True,source_map_numeric_order_match_count=int((error<=.05000001).sum()),
        map_rounding_absolute_tolerance_ug_m3=.05,map_rds_max_absolute_difference_ug_m3=float(error.max()),
        source_label_counts=g.source_region_label.value_counts().to_dict(),
        province_count=len(regional),boundary_feature_count=len(boundary),
        boundary_sha256=hashlib.sha256(boundary_path.read_bytes()).hexdigest(),
        map_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        min_province_coverage=float(coverage.coverage_fraction.min()),
        weighting='intersection area with existing project boundaries in EPSG:5179; not population weighted',
        aggregation='all 123 exported days and 24 hours; four-month proxy, not complete annual',
        source_control='Chungnam Industry bundle; not individual municipality or NOx-only',
        external_correspondence_sent=False)
    (OUT/'geography_audit.json').write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding='utf-8')
    print(regional.sort_values('delta_ug_m3').to_string(index=False));print(json.dumps(audit,ensure_ascii=False,indent=2))
    return audit

if __name__=='__main__':
    import sys
    sys.stdout.reconfigure(encoding='utf-8');build()
