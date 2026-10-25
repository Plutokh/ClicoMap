"""Versioned published PM hour cells, separate from the unchanged daily series."""
from copy import deepcopy
from datetime import datetime
from pathlib import Path
import hashlib,json,math,re,zipfile
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit
import pandas as pd
from .paths import REPOSITORY
from .replay_predictions import digest,code_digest
from clicomap.utils.file_revision import file_revision

FOLDER=Path('data/pm_clock/2026-10-26')
PANEL=FOLDER/'raw/hour-cells.parquet'
DATASETS={
    'airkorea_202401':dict(path='airkorea/2024/2024년 1월.xlsx',month='2024-01',sha256='4e9ac9497d087b82bc4dda1e1f69bba4783ce6fc177534e60ed1f8960ca139ae',bytes=33526757),
    'airkorea_202501':dict(path='airkorea/2025/2025년 1월.xlsx',month='2025-01',sha256='c07e984b5be51f65c1d86b6b8846faf9efc717c6ddc4235f1a027234986b03e1',bytes=34212959)}
HTTP_SOURCES={
    'guideline_2024':(FOLDER/'raw/guideline_2024.pdf','https://www.keco.or.kr/download.do?uuid=dd6bea93-569c-4f9a-a70a-f57622c80c04.pdf'),
    'guideline_landing':(FOLDER/'raw/guideline_landing.html','https://www.keco.or.kr/web/lay1/bbs/S1T166C1023/A/78/view.do?article_seq=80112'),
    'airkorea_landing':(FOLDER/'raw/airkorea_landing.html','https://www.airkorea.or.kr/web/last_amb_hour_data')}
GUIDELINE_SHA='612eec60d7c01fe7c6d542407941ddf3bb19f5d020280b6c7a6dfd7e12148244'
DEPENDENCIES={
    'geography':Path('clicomap/data/static/sgg.geojson'),
    'station_crosswalk':Path('clicomap/data/processed/station_boundary_crosswalk.parquet'),
    'base_pm_daily':Path('clicomap/data/processed/pm25_sgg_daily.parquet')}
for _year in (2024,2025):
    for _label,_suffix in [('monthly_metadata','.json'),('monthly_daily','.parquet')]:
        DEPENDENCIES[f'{_label}_{_year}01']=Path(f'clicomap/data/processed/pm_partitions/{_year}_{_year}년 1월{_suffix}')
HOUR_DEFINITION=dict(timezone='Asia/Seoul',published_end_hours=list(range(1,25)),
    interval_start_offset_hours=-1,interval_end_exclusive=True,hours_per_day=24,
    quantity='published_urban_pm25_hour_concentration',unit='ug/m3',printed_day_label24_stays_on_printed_day=True)
TIMEZONE_BASIS='보관 자료의 한국 현지 달력을 KST로 해석합니다. 검토한 원문에 명시적 UTC 오프셋은 없습니다.'
HOUR_EVIDENCE=dict(source_id='guideline_2024',pdf_page=177,printed_page=169,
    section='별표6-1 대기측정망 데이터 통신규약 ③ 자료생성일시',
    rule='AirKorea/NAMIS의 한 시간 자료는 종료시각 표기; 02:00:00~02:59:59는03시 자료',
    daily_rule_pdf_page=31,daily_rule_printed_page=23,standard_daily_minimum_hours=18)
ACQUISITION_NOTE='PM 월별 파일은 기존 보관본을 재사용하며 최초 수집 요청·시각은 미확인입니다. 지침·공개 안내의 실제 HTTP 수집 기록과 구분합니다.'
PUBLICATION_NOTE='공개 안내는2025년* 자료에 월보 통계·연간 확정 수정 가능성을 표시합니다. 보관 월별 파일의 현재 공개본 동일성·최초 공개일은 검증하지 않았습니다.'
VECTOR_FIELDS=('hourly_pm25','hourly_raw_text','hourly_status','source_rows')
FIELDS=('date','region','station_code','station_name','address','station_key','valid_hours','published_zero_hours',
    'day18_mean','source_id','source_sha256','source_file','source_sheet',*VECTOR_FIELDS)


def station_key(region,code,name,address):
    return hashlib.sha256(json.dumps([region,code,name,address],ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def cell(value):
    """Keep reader-decoded source text and reason; zero is a published PM number."""
    if value is None or (isinstance(value,float) and math.isnan(value)) or isinstance(value,str) and not value.strip():
        return None,None,'blank'
    text=str(value)
    if isinstance(value,bool):return None,text,'invalid_boolean'
    try:number=float(value)
    except (TypeError,ValueError):return None,text,'invalid_text'
    if not math.isfinite(number):return None,text,'nonfinite'
    if number<0:return None,text,'negative_or_sentinel'
    return number,text,'published_value'


def verify_excel_rows(path,expected_rows):
    """Prove parsed record index+2 is the actual Excel row, without a full XML tree."""
    ns={'s':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    with zipfile.ZipFile(path) as archive:
        sheets=ET.fromstring(archive.read('xl/workbook.xml')).findall('s:sheets/s:sheet',ns)
        if len(sheets)!=1 or sheets[0].attrib['name']!='Data':raise ValueError('검수한 단일 Data 시트를 확인하세요.')
        targets={x.attrib['Id']:x.attrib['Target'] for x in ET.fromstring(archive.read('xl/_rels/workbook.xml.rels'))}
        rid=sheets[0].attrib['{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id']
        target=targets[rid];member=target.lstrip('/') if target.startswith('/') else 'xl/'+target
        count=0;tail=b''
        with archive.open(member) as stream:
            while chunk:=stream.read(1024*1024):
                data=tail+chunk;end=data.rfind(b'>')+1;tail=data[end:]
                for match in re.finditer(rb'<row\b[^>]*\br="(\d+)"[^>]*>',data[:end]):
                    count+=1
                    if int(match[1])!=count:raise ValueError('Excel 자료 행이 연속되지 않아 원문 행 위치를 확인할 수 없습니다.')
        if count!=expected_rows+1:raise ValueError('Excel 원문 행 수와 해석한 자료 행 수가 다릅니다.')
    return dict(sheet='Data',header_row=1,data_rows=expected_rows,sequential_excel_rows=True)


def parse_workbook(path,source,mapper):
    columns=['지역','망','측정소코드','측정소명','측정일시','PM25','주소']
    frame=pd.read_excel(path,engine='calamine',keep_default_na=False)
    if not set(columns)<=set(frame):raise ValueError('PM 원문의 필수 열을 확인하세요.')
    row_check=verify_excel_rows(path,len(frame));raw_count=len(frame)
    networks={str(k):int(v) for k,v in frame['망'].value_counts().items()}
    frame['source_row']=frame.index+2;frame=frame.loc[frame['망'].eq('도시대기'),columns+['source_row']].copy()
    frame['station_code']=frame['측정소코드'].astype(str).str.removesuffix('.0')
    stamps=frame['측정일시'].astype(str).str.removesuffix('.0')
    if not stamps.str.fullmatch(r'\d{10}').all():raise ValueError('PM 원문의 YYYYMMDDHH 시각을 확인하세요.')
    frame['date']=pd.to_datetime(stamps.str[:8],format='%Y%m%d');frame['end_hour']=stamps.str[-2:].astype(int)
    if not frame.end_hour.between(1,24).all() or not frame.date.dt.strftime('%Y-%m').eq(source['month']).all():
        raise ValueError('PM 종료시각01~24와 보관 월을 확인하세요.')
    if frame.duplicated(['station_code','date','end_hour']).any():raise ValueError('도시대기 측정소·날짜·종료시각이 중복되었습니다.')
    locations=frame[['지역','주소','station_code']].drop_duplicates()
    mapping={(a,b,c):mapper.resolve(a,b,c) for a,b,c in locations.itertuples(index=False,name=None)}
    frame['region']=[mapping[(a,b,c)] for a,b,c in frame[['지역','주소','station_code']].itertuples(index=False,name=None)]
    unmatched=int(frame.region.isna().sum());frame=frame.loc[frame.region.notna()].copy()
    moves=frame.groupby(['station_code','date']).region.transform('nunique').gt(1)
    move_rows=int(moves.sum());frame=frame.loc[~moves].copy()
    decoded=[cell(v) for v in frame.PM25]
    frame['pm25']=[v[0] for v in decoded];frame['raw_text']=[v[1] for v in decoded];frame['status']=[v[2] for v in decoded]
    frame['pm25']=pd.to_numeric(frame.pm25,errors='raise').astype(float)
    # Reconcile the official-day-style existing regional values before choosing a fixed cohort.
    station=frame.groupby(['region','station_code','date']).pm25.agg(['mean','count']).reset_index()
    station['pm25']=station['mean'].where(station['count'].ge(18))
    daily=station.groupby(['region','date']).agg(pm25=('pm25','mean'),station_count=('pm25','count'),
        reporting_stations=('station_code','count'),valid_hours=('count','sum')).reset_index().rename(columns={'region':'sgg_code'})
    rows=[]
    for (region,code,name,address,stamp),part in frame.groupby(['region','station_code','측정소명','주소','date'],sort=True,dropna=False):
        values=[None]*24;tokens=[None]*24;statuses=['row_not_present']*24;positions=[None]*24
        for h,v,t,s,pos in part[['end_hour','pm25','raw_text','status','source_row']].itertuples(index=False,name=None):
            values[int(h)-1]=None if pd.isna(v) else float(v);tokens[int(h)-1]=t;statuses[int(h)-1]=s;positions[int(h)-1]=int(pos)
        known=[v for v in values if v is not None]
        rows.append(dict(date=stamp.date().isoformat(),region=str(region),station_code=str(code),station_name=str(name),address=str(address),
            station_key=station_key(str(region),str(code),str(name),str(address)),valid_hours=len(known),published_zero_hours=sum(v==0 for v in known),
            day18_mean=math.fsum(known)/len(known) if len(known)>=18 else None,
            source_id=source['id'],source_sha256=source['sha256'],source_file=source['path'],source_sheet='Data',
            hourly_pm25=values,hourly_raw_text=tokens,hourly_status=statuses,source_rows=positions))
    profile=dict(source_id=source['id'],raw_rows=raw_count,network_rows=networks,urban_rows=len(frame),
        unmatched_urban_rows=unmatched,station_regional_move_rows=move_rows,urban_stations=int(frame.station_code.nunique()),
        regions=int(frame.region.nunique()),station_days=len(rows),missing_value_hours=int(frame.pm25.isna().sum()),
        published_zero_hours=int(frame.pm25.eq(0).sum()),status_counts={str(k):int(v) for k,v in frame.status.value_counts().items()},row_check=row_check)
    return rows,daily,profile


def revisions(repository=REPOSITORY):
    root=Path(repository);names=[FOLDER/'source_manifest.json',FOLDER/'validation.json',PANEL,*DEPENDENCIES.values()]
    names += [Path(v['path']) for v in DATASETS.values()]+[p for p,_ in HTTP_SOURCES.values()]
    names += [Path(f'clicomap/{part}/pm_clock.py') for part in ('data_access','planning','reporting')]
    return tuple(file_revision(root/p) for p in names)


def verified_archive(repository):
    root=Path(repository).resolve();manifest=json.loads((root/FOLDER/'source_manifest.json').read_text('utf-8'))
    validation=json.loads((root/FOLDER/'validation.json').read_text('utf-8'))
    expected={**{k:Path(v['path']) for k,v in DATASETS.items()},**{k:v[0] for k,v in HTTP_SOURCES.items()}}
    if (manifest.get('version')!=1 or validation.get('version')!=1 or manifest.get('hourly_data_new_download') is not False or
        manifest.get('acquisition_note')!=ACQUISITION_NOTE or manifest.get('publication_note')!=PUBLICATION_NOTE or
        validation.get('sources')!=manifest['sources'] or validation.get('dependencies')!=manifest['dependencies'] or
        validation.get('hour_definition')!=HOUR_DEFINITION or validation.get('hour_evidence')!=HOUR_EVIDENCE):
        raise ValueError('PM 시간 원장의 출처·시각 검수 계약을 확인하세요.')
    for group,paths in [(manifest['sources'],expected),(manifest['dependencies'],DEPENDENCIES)]:
        if len(group)!=len(paths) or {s['id'] for s in group}!=set(paths):raise ValueError('PM 보관 자료의 범위를 확인하세요.')
        for source in group:
            path=paths[source['id']]
            if source['path']!=path.as_posix() or digest(root/path)!=source['sha256'] or (root/path).stat().st_size!=source['bytes']:
                raise ValueError('PM 원문·의존 자료의 경로·해시·바이트가 다릅니다.')
    by_id={s['id']:s for s in manifest['sources']}
    for key,known in DATASETS.items():
        source=by_id[key]
        if (any(source.get(k)!=known[k] for k in ('path','month','sha256','bytes')) or source.get('acquisition')!='preexisting_local_archive' or
            source.get('request') is not None or source.get('retrieved_at') is not None):raise ValueError('재사용 PM 원문의 버전과 미확인 수집 이력을 구분하세요.')
        metadata=json.loads((root/DEPENDENCIES['monthly_metadata_'+key.removeprefix('airkorea_')]).read_text('utf-8'))
        if metadata['sha256']!=source['sha256']:raise ValueError('PM 원문과 기존 일별 처리 이력이 다릅니다.')
    for key,(path,url) in HTTP_SOURCES.items():
        source=by_id[key];parsed=urlsplit(source.get('url',''))
        final=urlsplit(source.get('final_url',''));retrieved=datetime.fromisoformat(source['retrieved_at'])
        if (source.get('url')!=url or source.get('method')!='GET' or source.get('status')!=200 or not source.get('retrieved_at') or
            retrieved.tzinfo is None or final.scheme!='https' or final.hostname!=parsed.hostname or final.username or final.password or
            parsed.scheme!='https' or parsed.hostname not in {'www.keco.or.kr','www.airkorea.or.kr'}):raise ValueError('공식 PM 정의 자료의 실제 수집 이력을 확인하세요.')
    if by_id['guideline_2024']['sha256']!=GUIDELINE_SHA:raise ValueError('검토한 시간 정의 지침 원문이 다릅니다.')
    if (validation.get('daily_reconciliation',{}).get('all_months_equal') is not True or validation['panel']['path']!=PANEL.as_posix() or
        digest(root/PANEL)!=validation['panel']['sha256']):raise ValueError('PM 시간 원장의 지문·기존 일별 값 대조를 확인하세요.')
    return manifest,validation


def load_pm_clock(region,repository=REPOSITORY):
    root=Path(repository);manifest,validation=verified_archive(root)
    frame=pd.read_parquet(root/PANEL)
    if (set(frame)!=set(FIELDS) or len(frame)!=validation['panel']['rows'] or frame.duplicated(['source_id','date','station_key']).any()):
        raise ValueError('PM 시간 원장의 열·행·고유 키가 다릅니다.')
    selected=frame.loc[frame.region.eq(region)]
    rows=json.loads(selected.to_json(orient='records',force_ascii=False,double_precision=15))
    for row in rows:
        row['valid_hours']=int(row['valid_hours']);row['published_zero_hours']=int(row['published_zero_hours'])
        row['source_rows']=[None if v is None else int(v) for v in row['source_rows']]
    day_hashes={stamp:hashlib.sha256(json.dumps(sorted((r for r in rows if r['date']==stamp),key=lambda r:(r['source_id'],r['station_key'])),
        ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest() for stamp in sorted({r['date'] for r in rows})}
    source=dict(version=1,evidence_stage='published_urban_hourly_pm_not_policy_effect',hour_definition=deepcopy(HOUR_DEFINITION),
        hour_evidence=deepcopy(HOUR_EVIDENCE),timezone_basis=TIMEZONE_BASIS,verified_sources=deepcopy(manifest['sources']),
        verified_dependencies=deepcopy(manifest['dependencies']),manifest_sha256=digest(root/FOLDER/'source_manifest.json'),
        validation_sha256=digest(root/FOLDER/'validation.json'),panel_sha256=validation['panel']['sha256'],
        region=region,region_day_sha256=day_hashes,source_row_limits={p['source_id']:p['raw_rows']+1 for p in validation['profiles']},
        hourly_data_new_download=False,raw_hourly_instrument_flags_available=False,
        acquisition_note=manifest['acquisition_note'],publication_note=manifest['publication_note'],
        code_sha256={f'clicomap/{part}/pm_clock.py':code_digest(root/f'clicomap/{part}/pm_clock.py') for part in ('data_access','planning','reporting')})
    return dict(version=1,region=region,rows=rows,source_version=source)
