"""Audit public activity by its real grain; never infer joint fleet distributions."""
import csv
import hashlib
import json
from pathlib import Path
import re
import sys

import openpyxl
import pandas as pd

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from clicomap.planning.vehicle_cohorts import evaluate_cohorts

RAW=ROOT/'clicomap/data/raw/road_expansion_2026-10-22'
OUT=ROOT/'data/road_expansion/2026-10-22'
REGIONS=dict(zip(('ALL','SEOUL','BUSAN','DAEGU','INCHEON','GWANGJU','DAEJEON','ULSAN','SEJONG','GYEONGGI','GANGWON','CHUNGBUK','CHUNGNAM','JEONBUK','JEONNAM','GYEONGBUK','GYEONGNAM','JEJU'),
    ('전국','서울','부산','대구','인천','광주','대전','울산','세종','경기','강원','충북','충남','전북','전남','경북','경남','제주')))


def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
def dump(name,payload): (OUT/name).write_text(json.dumps(payload,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8',newline='\n')
def csvout(name,frame): frame.to_csv(OUT/name,index=False,encoding='utf-8-sig',lineterminator='\n')


def ts_activity():
    sources=[p for p in RAW.glob('ts_*_20*.json') if not p.name.endswith('.source.json')]
    sources += [ROOT/f'clicomap/data/raw/road_update_2026-10-07/ts_fuel_vkt_{year}.json' for year in (2023,2024)]
    result=[]
    for path in sorted(sources):
        records=json.loads(path.read_bytes())
        if not isinstance(records,list) or not records: raise ValueError('Empty TS table '+path.name)
        byfuel='fuel' in path.name
        unit='thousand_km/year' if '_annual_' in path.name else 'km/vehicle/day'
        for row in records:
            for region,name in REGIONS.items():
                value=row.get(region)
                if value is not None and (type(value) not in (int,float) or value<0): raise ValueError('Invalid TS value')
                vehicle=row.get('CAR_CLS_NM','계')
                category=row.get('FUEL_CLS_NM','계') if byfuel else row.get('CAR_PPSE_NM','계')
                size='' if byfuel else row.get('CAR_DTL_CLS_NM','계')
                result.append(dict(year=int(row['YEAR']),region=region,region_name=name,use=row['CAR_USE_NM'],
                    dimension='fuel' if byfuel else 'type_size',vehicle_type=vehicle,category=category,size=size,unit=unit,
                    value=value,aggregate_row=vehicle=='계' or category=='계' or not byfuel and size=='계',
                    source_zero=value==0 if value is not None else False,source_file=path.name,source_row=row['SEQ'],
                    evidence_status='official_weighted_survey_estimate',spatial_basis='registered_region_not_road_location'))
    frame=pd.DataFrame(result)
    keys=['year','region','use','dimension','vehicle_type','category','size','unit']
    if frame.duplicated(keys).any(): raise ValueError('Duplicate TS identity')
    csvout('regional_activity.csv',frame)
    coverage=frame.groupby(['year','region','region_name','dimension','unit','use'],as_index=False).agg(
        cells=('value','size'),nonnull_cells=('value','count'),source_zero_cells=('source_zero','sum'))
    csvout('regional_coverage.csv',coverage)
    return dict(rows=len(frame),regions=frame.region.nunique(),provinces=frame.loc[frame.region.ne('ALL'),'region'].nunique(),
        years=sorted(map(int,frame.year.unique())),duplicate_keys=0,source_zeros=int(frame.source_zero.sum()),
        missing=int(frame.value.isna().sum()),method='pre2025_weighted_survey_estimate',
        no_joint_age_fuel_size_distribution=True),frame


def district_history():
    d=pd.read_csv(RAW/'sgg_vkt_2019.csv',encoding='cp949')
    if d.duplicated(['시도','시군구']).any(): raise ValueError('Duplicate historical district')
    rows=[]
    for record in d.to_dict('records'):
        for col in d.columns[2:]:
            use,vehicle=col.split('_',1)
            rows.append(dict(year=2019,province=record['시도'],district=record['시군구'],use=use,
                vehicle_type=vehicle,daily_km_per_vehicle=record[col],aggregate_row=vehicle=='계',
                source_file='sgg_vkt_2019.csv',applicability='historical_only_not_2023_or_current'))
    csvout('district_activity_2019.csv',pd.DataFrame(rows))
    return dict(district_rows=len(d),provinces=int(d['시도'].nunique()),derived_rows=len(rows),year=2019,
                current_year_ready=False,warning='2019 행정구역·등록지 기반 과거 통계. 현재 경계로 자동 재매핑하지 않음.')


def observed_volume():
    rows=[]
    for path in sorted(RAW.glob('topis_volume_*.xlsx')):
        w=openpyxl.load_workbook(path,read_only=True,data_only=True)
        month=path.stem.rsplit('_',1)[1]
        candidates=[s for s in w if s.max_column==30 and next(s.iter_rows(values_only=True))[0]=='일자']
        if len(candidates)!=1: raise ValueError('Ambiguous traffic sheet')
        sheet=candidates[0]
        locations={}
        loc=w['수집지점 주소 및 좌표']
        for row in loc.iter_rows(min_row=2,values_only=True):
            if row[0]: locations[str(row[0])]=row
        header=next(sheet.iter_rows(values_only=True))
        if list(header[6:]) != [f'{h}시' for h in range(24)]: raise ValueError('Traffic hour schema changed')
        for r in sheet.iter_rows(min_row=2,values_only=True):
            if r[0] is None: continue
            counts=r[6:30]
            if any(v is not None and (type(v) not in (int,float) or v<0) for v in counts): raise ValueError('Invalid count')
            address=locations.get(str(r[3]),[None]*9)[5] or ''
            m=re.search(r'(\S+구)',str(address))
            valid=[v for v in counts if v is not None]
            operating=counts[6:21]
            complete=len(valid)==24
            rows.append(dict(date=pd.to_datetime(str(int(r[0])),format='%Y%m%d').date().isoformat(),
                station_id=r[3],station_name=r[2],direction=r[4],movement=r[5],district=m.group(1) if m else '',
                valid_hours=len(valid),expected_hours=24,partial_observed_count=sum(valid) if valid else None,
                complete_day_count=sum(valid) if complete else None,
                count_06_21=sum(operating) if all(v is not None for v in operating) else None,
                count_share_06_21=sum(operating)/sum(valid) if complete and sum(valid)>0 else None,
                source_file=path.name))
        w.close()
    frame=pd.DataFrame(rows)
    if frame.duplicated(['date','station_id','direction','movement']).any(): raise ValueError('Duplicate station movement day')
    # Full daily panel stays local; version the coverage and region summaries, not millions of cells.
    frame.to_parquet(RAW/'station_daily.parquet',index=False)
    summary=frame.groupby(['district','date'],as_index=False).agg(station_direction_days=('station_id','size'),
        complete_days=('complete_day_count','count'),valid_hours=('valid_hours','sum'),expected_hours=('expected_hours','sum'))
    csvout('observed_volume_coverage.csv',summary)
    reference=frame.loc[frame.valid_hours.eq(24)&frame.complete_day_count.gt(0)]
    examples=reference.loc[reference.district.isin(['강남구','종로구','노원구'])].sort_values(['district','station_id','date']).groupby('district',group_keys=False).head(4)
    csvout('observed_volume_examples.csv',examples)
    return dict(station_direction_days=len(frame),stations=int(frame.station_id.nunique()),
        start=frame.date.min(),end=frame.date.max(),complete_days=int(frame.complete_day_count.notna().sum()),
        missing_hour_cells=int((24-frame.valid_hours).sum()),duplicate_keys=0,
        panel=dict(path=(RAW/'station_daily.parquet').relative_to(ROOT).as_posix(),sha256=sha(RAW/'station_daily.parquet')),
        interpretation='통과 대수·관측 완결성. 해당 구 총 VKT·차종/등급별 활동량·정책 인과효과 아님.')


def observed_speed():
    path=RAW/'topis_speed_202312.xlsx'
    w=openpyxl.load_workbook(path,read_only=True,data_only=True)
    sheet=w.active
    header=next(sheet.iter_rows(values_only=True))
    if list(header[12:]) != [f'{h:02}시' for h in range(1,25)]: raise ValueError('Speed hour schema changed')
    coverage={}; examples=[]; total=0; keys=set()
    for row in sheet.iter_rows(min_row=2,values_only=True):
        if row[0] is None: continue
        key=(row[0],row[3])
        if key in keys: raise ValueError('Duplicate speed date/link')
        keys.add(key); total+=1
        district=str(row[11]); values=[v for v in row[12:36] if type(v) in (int,float) and v>0]
        item=coverage.setdefault(district,dict(link_days=0,valid_hour_cells=0,expected_hour_cells=0))
        item['link_days']+=1; item['valid_hour_cells']+=len(values); item['expected_hour_cells']+=24
        if district in ('강남구','종로구','노원구') and sum(e['district']==district for e in examples)<4:
            examples.append(dict(date=str(row[0]),district=district,road=row[2],link_id=str(row[3]),
                source_hour_label='01시',speed_kmh=row[12],distance_source_units=row[7],source_file=path.name))
    w.close()
    csvout('observed_speed_coverage.csv',pd.DataFrame([dict(district=k,**v) for k,v in coverage.items()]))
    csvout('observed_speed_examples.csv',pd.DataFrame(examples))
    return dict(link_days=total,districts=len(coverage),duplicate_keys=0,period='2023-12',
        hour_semantics='원문01~24시 보존. 교통량0~23시와 자동 결합하지 않음.',
        valid_interpretation='링크별 시간 집계 속도. 차량군별 VKT 가중 분포가 아니며 무가중 빈도로 배출계수 가중 불가.')


def main():
    manifest=json.loads((OUT/'source_manifest.json').read_text(encoding='utf-8'))
    for row in manifest['sources']:
        if row['status']=='downloaded' and sha(ROOT/row['path'])!=row['sha256']: raise ValueError('Raw source changed')
    previous=json.loads((ROOT/'data/road_model_inputs/2026-10-07/manifest.json').read_text(encoding='utf-8'))
    reused=[r for r in previous['sources'] if Path(r['file']).name in ('ts_fuel_vkt_2023.json','ts_fuel_vkt_2024.json','capss_manual_vii.pdf')]
    for row in reused:
        if sha(ROOT/row['file'])!=row['sha256']: raise ValueError('Reused original changed')
    ts,frame=ts_activity()
    audit=dict(version=1,ts=ts,historical_district=district_history(),volume=observed_volume(),speed=observed_speed(),
        originals=len(manifest['sources']),unavailable=sum(x['status']!='downloaded' for x in manifest['sources']),
        reused_sources=[dict(path=r['file'],sha256=r['sha256'],source_page=r['source_page'],retrieved_at_utc=r['retrieved_at_utc']) for r in reused])
    factors=json.loads((OUT/'reviewed_factors.json').read_text(encoding='utf-8'))
    audit['reviewed_factor_branches']=len(factors['factors'])
    audit['factor_source_reused']=factors['source']
    # Source-backed regional proxy with explicit scenario count/model/speeds; not an observed policy effect.
    demos=[]
    for region in ('SEOUL','BUSAN','INCHEON','DAEGU','DAEJEON','GYEONGGI','JEJU'):
        q=frame.loc[frame.region.eq(region)&frame.year.eq(2023)&frame.use.eq('전체')&frame.dimension.eq('fuel')&
            frame.vehicle_type.eq('승용차')&frame.category.eq('경유')&frame.unit.eq('km/vehicle/day')]
        km=float(q.value.iloc[0])
        cohort=dict(id=region,vehicle_type='passenger_small',fuel='diesel',model_month='2010-01',ambient_temperature_c=15,
            reference_total_vkt_km=100*km*2,policy_total_vkt_km=100*km*2*.6,
            reference_speed_bins=[dict(speed_kmh=15,vkt_share=.4),dict(speed_kmh=40,vkt_share=.6)],
            policy_speed_bins=[dict(speed_kmh=20,vkt_share=.4),dict(speed_kmh=45,vkt_share=.6)],
            device_reduction_fraction={'NOx':0,'PM2.5':0},device_basis='시나리오: NOx·PM2.5 추가 저감장치 없음 가정',
            activity_basis=f'공식2023 {REGIONS[region]} 승용차 경유 전체용도 {km:g}km/대/일 시도 조사 평균 대용',
            assumption_note='비교용 가정: 2010-01 소형 경유100대·2일·주행40% 감소·15도 및 VKT 가중 속도 2구간. 실측 정책 아님')
        result=evaluate_cohorts([cohort],factors['factors'],inventory_year=2023,assumptions_confirmed=True)
        demos.append(dict(region=region,region_name=REGIONS[region],daily_km_proxy=km,status='conditional_scenario',result=result))
    dump('regional_model_examples.json',dict(scenarios=demos,policy_effect_validated=False))
    audit['outputs']={p.name:sha(p) for p in OUT.iterdir() if p.is_file() and p.suffix!='.ipynb' and p.name not in ('audit.json','.gitattributes')}
    dump('audit.json',audit)
    print(json.dumps({k:v for k,v in audit.items() if k not in ('outputs','factor_source_reused')},ensure_ascii=False))


if __name__=='__main__': main()
