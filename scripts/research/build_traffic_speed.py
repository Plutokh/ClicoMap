"""Profile published link-day speeds; preserve source labels, gaps and identity."""
from pathlib import Path
from datetime import datetime
import hashlib,json,math,re
import openpyxl
import pandas as pd

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'data/traffic_speed/2026-10-25'


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def parse(path,source,codes):
    book=openpyxl.load_workbook(path,read_only=True,data_only=True)
    if len(book.worksheets)!=1:raise ValueError('Speed worksheet count changed')
    sheet=book.active;header=list(next(sheet.iter_rows(values_only=True)))
    if header[:12]!=['일자','요일','도로명','링크아이디','시점명','종점명','방향','거리','차선수','기능유형구분','도심/외곽구분','권역구분']:
        raise ValueError('Speed identity header changed')
    hours=header[12:]
    if hours not in ([f'{h:02}시' for h in range(1,25)],[f'~{h:02}시' for h in range(1,25)]):
        raise ValueError('Unknown source hour labels')
    rows=[];outside=[];non_numeric=[];missing_tokens=[];blank=0
    for number,values in enumerate(sheet.iter_rows(min_row=2,values_only=True),2):
        if all(v is None for v in values):blank+=1;continue
        try:day=datetime.strptime(str(int(values[0])),'%Y%m%d').date()
        except (TypeError,ValueError):raise ValueError(f'Unrecognized speed date row {number}') from None
        if day.strftime('%Y-%m')!=source['observation_month']:
            outside.append(dict(source_row=number,date=day.isoformat(),link_id=str(values[3])));continue
        link=str(values[3])
        if not re.fullmatch(r'\d{10}',link):raise ValueError('Invalid link ID '+link)
        observed=[]
        for slot,value in enumerate(values[12:36]):
            if value=='NULL':
                missing_tokens.append(dict(source_row=number,source_hour=hours[slot],raw=value));observed.append(None)
            elif value is not None and (type(value) not in (int,float) or not math.isfinite(value)):
                non_numeric.append(dict(source_row=number,source_hour=hours[slot],raw=str(value)));observed.append(None)
            else:observed.append(value)
        valid=[v for v in observed if v is not None and v>0]
        ef=[v for v in valid if 5<=v<=120]
        district=str(values[11]);region=codes.get(district,'')
        identity=[link,*values[2:3],*values[4:12]]
        rows.append(dict(date=day.isoformat(),calendar_weekday=day.weekday(),reported_day_label=str(values[1]),
            region=region,district_raw=district,road=str(values[2]),link_id=link,start_node_name=str(values[4]),
            end_node_name=str(values[5]),direction=str(values[6]),distance_raw=values[7],lanes_raw=values[8],
            road_function=str(values[9]),area_class=str(values[10]),hourly_speeds=observed,
            valid_hours=len(valid),ef_supported_hours=len(ef),zero_hours=sum(v==0 for v in observed),
            negative_hours=sum(v is not None and v<0 for v in observed),
            complete_arithmetic_mean_kmh=sum(valid)/24 if len(valid)==24 else None,
            link_key=hashlib.sha256(json.dumps(identity,ensure_ascii=False).encode()).hexdigest(),
            source_id=source['id'],source_file=source['path'],source_sheet=sheet.title,source_row=number,
            source_sha256=source['sha256']))
    book.close();frame=pd.DataFrame(rows)
    duplicates=frame.loc[frame.duplicated(['date','link_id'],keep=False),['date','link_id','source_row']].to_dict('records')
    profile=dict(month=source['observation_month'],rows=len(frame),source_blank_rows=blank,
        links=int(frame.link_id.nunique()),districts=int(frame.loc[frame.region.ne(''),'region'].nunique()),
        unmapped_rows=int(frame.region.eq('').sum()),hour_labels=hours,
        complete_link_days=int(frame.complete_arithmetic_mean_kmh.notna().sum()),
        invalid_or_missing_hour_cells=int((24-frame.valid_hours).sum()),
        unsupported_ef_hour_cells=int((frame.valid_hours-frame.ef_supported_hours).sum()),
        duplicate_records=duplicates,outside_month=outside,non_numeric_cells=non_numeric,
        literal_NULL_cells=len(missing_tokens),literal_NULL_examples=missing_tokens[:10],
        unmapped_district_labels=sorted(frame.loc[frame.region.eq(''),'district_raw'].unique().tolist()),
        min_published_positive_speed=min((v for row in frame.hourly_speeds for v in row if v is not None and v>0),default=None),
        max_published_speed=max((v for row in frame.hourly_speeds for v in row if v is not None),default=None))
    return frame,profile


def main():
    manifest=json.loads((OUT/'source_manifest.json').read_text('utf-8'))
    for source in manifest['sources']:
        path=ROOT/source['path']
        if sha(path)!=source['sha256'] or path.stat().st_size!=source['bytes']:raise ValueError('Source differs')
    geo=ROOT/'clicomap/data/static/sgg.geojson'
    codes={p['properties']['sgg_short_name']:p['properties']['sgg_code'] for p in json.loads(geo.read_text('utf-8'))['features'] if p['properties']['sido_code']=='11'}
    frames=[];profiles=[]
    for source in manifest['sources']:
        if not source.get('observation_month'):continue
        frame,profile=parse(ROOT/source['path'],source,codes);frames.append(frame);profiles.append(profile)
        print(json.dumps({k:len(v) if isinstance(v,list) else v for k,v in profile.items()},ensure_ascii=False),flush=True)
    validation=dict(version=2,grain='published_link_KST_calendar_date_with_literal_24_source_slots',profiles=profiles,
        source_manifest_sha256=sha(OUT/'source_manifest.json'),builder_sha256=sha(Path(__file__)),
        hourly_alignment_verified=False,point_detector_link_join_verified=False,fleet_vkt_distribution_observed=False,
        distance_unit_verified=False,automatic_numeric_policy_input=False,
        note='Positive published link aggregates are not independently validated vehicle speeds. Unsupported EF values are not clipped; literal labels retained. No point-count hourly join or distance conversion yet.')
    if any(p['duplicate_records'] or p['outside_month'] or p['non_numeric_cells'] for p in profiles):
        validation['structured_panel_ready']=False
    else:
        data=pd.concat(frames,ignore_index=True)
        if data.duplicated(['date','link_id']).any():raise ValueError('Cross-source key overlap')
        path=OUT/'raw/link_days-v2.parquet';data.to_parquet(path,index=False)
        validation.update(structured_panel_ready=True,panel=dict(path=path.relative_to(ROOT).as_posix(),sha256=sha(path),rows=len(data)))
        index=data.groupby(['region','link_id','road','start_node_name','end_node_name','direction'],dropna=False).agg(
            first_date=('date','min'),last_date=('date','max'),link_days=('date','size')).reset_index().to_dict('records')
        index_path=OUT/'links-v2.json';index_path.write_text(json.dumps(index,ensure_ascii=False,indent=2)+'\n','utf-8',newline='\n')
        validation['index']=dict(path=index_path.relative_to(ROOT).as_posix(),sha256=sha(index_path),rows=len(index))
    (OUT/'validation-v2.json').write_text(json.dumps(validation,ensure_ascii=False,indent=2)+'\n','utf-8',newline='\n')


if __name__=='__main__':main()
