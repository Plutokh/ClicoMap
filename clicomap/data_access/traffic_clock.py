"""Reused original hourly detector cells; distinct from the frozen daily panel."""
from copy import deepcopy
from datetime import datetime
from pathlib import Path
import hashlib,json,math,re
from urllib.parse import urlsplit
import pandas as pd
from .paths import REPOSITORY
from .replay_predictions import digest,code_digest
from clicomap.utils.file_revision import file_revision

FOLDER=Path('data/traffic_clock/2026-10-26')
BASE=Path('data/traffic_history/2026-10-25')
PANEL=FOLDER/'raw/hour-cells.parquet'
SOURCE_PATHS={
    'topis_volume_2025_catalogue':BASE/'raw/topis_volume_2025_catalogue.json',
    'topis_volume_202501':BASE/'raw/topis_volume_202501.xlsx',
    'topis_volume_202401':Path('clicomap/data/raw/road_expansion_2026-10-22/topis_volume_202401.xlsx')}
DEPENDENCIES={
    'base_manifest':BASE/'source_manifest.json','base_validation':BASE/'validation-v2.json',
    'base_daily_panel':BASE/'raw/daily-v2.parquet','geography':Path('clicomap/data/static/sgg.geojson')}
HOUR_DEFINITION=dict(timezone='Asia/Seoul',start_hours=list(range(24)),end_exclusive=True,
    first_excel_hour_column=7,cell_duration_hours=1,quantity='published_detector_passages_in_one_hour')
TIMEZONE_BASIS='서울 현지 시각을 KST로 해석. 원문 범례에 UTC 오프셋은 명시되어 있지 않음.'
FIELDS=('date','region','district','station_id','station_name','direction','movement','latitude','longitude',
    'address','station_key','reported_day_label','calendar_weekday','valid_hours','expected_hours',
    'published_zero_hours','all_zero_suspect','partial_hour_sum','complete_day_count',
    'source_id','source_sha256','source_file','source_sheet','source_row','hourly_counts')


def _counts(values):
    result=[]
    for value in values:
        if value is None:
            result.append(None);continue
        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<0 or int(value)!=value:
            raise ValueError('시간별 원문 통과 대수는 비음수 정수 또는 공란이어야 합니다.')
        result.append(int(value))
    if len(result)!=24:raise ValueError('원문24개 시간 셀을 확인하세요.')
    return result


def parse_workbook(path,source,codes):
    import openpyxl
    workbook=openpyxl.load_workbook(path,read_only=True,data_only=True)
    try:return _parse_workbook(workbook,source,codes)
    finally:workbook.close()


def _parse_workbook(workbook,source,codes):
    legend=list(workbook['범례'].values)
    norm=lambda value:''.join(str(value or '').split())
    hour_rows=[(i,list(row)) for i,row in enumerate(legend,1)
               if len(row)>=4 and norm(row[0])=='시간대' and norm(row[2])=='0시' and norm(row[3])=='0시~1시']
    count_rows=[(i,list(row)) for i,row in enumerate(legend,1)
                if len(row)>=4 and norm(row[0])=='교통량' and norm(row[1])=='1시간교통량' and norm(row[3])=='809대/시']
    if len(hour_rows)!=1 or len(count_rows)!=1:raise ValueError('원문 범례의 시작시각·1시간 교통량 단위를 확인하세요.')
    candidates=[s for s in workbook if s.max_column==30 and next(s.iter_rows(values_only=True))[0]=='일자']
    if len(candidates)!=1:raise ValueError('지점·방향별 시간 원문 시트를 확인하세요.')
    sheet=candidates[0]
    if list(next(sheet.values)[6:])!=[f'{h}시' for h in range(24)]:raise ValueError('시간 열의 순서가 다릅니다.')
    locations={}
    for row in workbook['수집지점 주소 및 좌표'].iter_rows(min_row=2,values_only=True):
        if row[0] is None:continue
        if str(row[0]) in locations:raise ValueError('원문 지점 주소가 중복되었습니다.')
        locations[str(row[0])]=row
    rows=[]
    for index,row in enumerate(sheet.iter_rows(min_row=2,values_only=True),2):
        if row[0] is None:continue
        day=datetime.strptime(str(int(row[0])),'%Y%m%d').date()
        if day.strftime('%Y-%m')!=source['observation_month']:raise ValueError('원문 월과 날짜가 다릅니다.')
        loc=locations.get(str(row[3]))
        if loc is None:raise ValueError('원문 지점의 주소·좌표를 찾지 못했습니다.')
        address=str(loc[5] or '');found=re.search(r'(\S+구)',address);district=found.group(1) if found else ''
        region=codes.get(district,'') if re.match(r'^서울(?:특별시|시)?(?:[\s,]|$)',address) else ''
        counts=_counts(row[6:30]);values=[v for v in counts if v is not None]
        zero=len(values)==24 and sum(values)==0
        identity=[str(row[3]),str(row[2]),str(row[4]),str(row[5]),region,loc[3],loc[4]]
        rows.append(dict(date=day.isoformat(),region=region,district=district,station_id=str(row[3]),
            station_name=str(row[2]),direction=str(row[4]),movement=str(row[5]),latitude=loc[3],longitude=loc[4],
            address=address,station_key=hashlib.sha256(json.dumps(identity,ensure_ascii=False).encode()).hexdigest(),
            reported_day_label=str(row[1]),calendar_weekday=day.weekday(),valid_hours=len(values),expected_hours=24,
            published_zero_hours=sum(v==0 for v in values),all_zero_suspect=zero,
            partial_hour_sum=sum(values) if values else None,
            complete_day_count=sum(values) if len(values)==24 and not zero else None,
            source_id=source['id'],source_sha256=source['sha256'],source_file=source['path'],
            source_sheet=sheet.title,source_row=index,hourly_counts=counts))
    return rows,dict(source_id=source['id'],sheet='범례',hour_definition_row=hour_rows[0][0],
        hour_label_column=3,hour_interval_column=4,hour_raw=hour_rows[0][1][2],interval_raw=hour_rows[0][1][3],
        quantity_row=count_rows[0][0],quantity_raw=count_rows[0][1][3])


def revisions(repository=REPOSITORY):
    root=Path(repository)
    names=[FOLDER/'source_manifest.json',FOLDER/'validation.json',PANEL,*SOURCE_PATHS.values(),*DEPENDENCIES.values()]
    names += [Path(f'clicomap/{part}/traffic_clock.py') for part in ('data_access','planning','reporting')]
    return tuple(file_revision(root/name) for name in names)


def verified_archive(repository):
    root=Path(repository).resolve();folder=root/FOLDER
    manifest=json.loads((folder/'source_manifest.json').read_text('utf-8'))
    validation=json.loads((folder/'validation.json').read_text('utf-8'))
    if (manifest.get('version')!=1 or validation.get('version')!=1 or
        manifest.get('download_performed_for_this_archive') is not False or
        validation.get('sources')!=manifest['sources'] or validation.get('dependencies')!=manifest['dependencies'] or
        validation.get('hour_definition')!=HOUR_DEFINITION):raise ValueError('시간 셀 원장의 검수 계약을 확인하세요.')
    for group,expected in ((manifest['sources'],SOURCE_PATHS),(manifest['dependencies'],DEPENDENCIES)):
        if len(group)!=len(expected) or {r['id'] for r in group}!=set(expected):raise ValueError('재사용 원문 목록이 다릅니다.')
        for source in group:
            target=root/expected[source['id']]
            if (source['path']!=expected[source['id']].as_posix() or digest(target)!=source['sha256'] or
                target.stat().st_size!=source['bytes']):raise ValueError('재사용 시간 원문·근거의 해시가 다릅니다.')
    original=json.loads((root/DEPENDENCIES['base_manifest']).read_text('utf-8'))
    if manifest['sources']!=original['sources']:raise ValueError('기존 원문 요청·수집 시각이 바뀌었습니다.')
    prior_review=json.loads((root/DEPENDENCIES['base_validation']).read_text('utf-8'))
    if prior_review['panel']['sha256']!=next(s['sha256'] for s in manifest['dependencies'] if s['id']=='base_daily_panel'):
        raise ValueError('기존 전일 원장의 검수 지문이 다릅니다.')
    for source in manifest['sources']:
        url=urlsplit(source['url'])
        if url.scheme!='https' or url.hostname!='topis.seoul.go.kr' or source.get('method')!='POST' or source.get('status')!='downloaded':
            raise ValueError('시간 원문의 공식 출처·요청 범위를 확인하세요.')
    target=root/PANEL
    if validation['panel'].get('path')!=PANEL.as_posix() or digest(target)!=validation['panel']['sha256']:
        raise ValueError('시간 셀 원장이 검수 지문과 다릅니다.')
    return manifest,validation


def load_clock(region,repository=REPOSITORY):
    if not isinstance(region,str) or not re.fullmatch(r'\d{5}',region):raise ValueError('시간 관측의 시군구를 확인하세요.')
    if not region.startswith('11'):return None
    root=Path(repository).resolve();manifest,validation=verified_archive(root)
    frame=pd.read_parquet(root/PANEL)
    if set(frame.columns)!=set(FIELDS) or len(frame)!=validation['panel']['rows'] or frame.duplicated(['date','station_key']).any():
        raise ValueError('시간 셀 원장의 열·행·지점 날짜 키가 다릅니다.')
    selected=frame.loc[frame.region.eq(region)]
    rows=json.loads(selected.to_json(orient='records',force_ascii=False,double_precision=15))
    for row in rows:row['hourly_counts']=_counts(row['hourly_counts'])
    source=dict(version=1,evidence_stage='published_detector_hour_cells_not_policy_effect',
        hour_definition=deepcopy(HOUR_DEFINITION),timezone_basis=TIMEZONE_BASIS,verified_sources=deepcopy(manifest['sources']),
        verified_dependencies=deepcopy(manifest['dependencies']),legend_cells=deepcopy(validation['legend_cells']),
        manifest_sha256=digest(root/FOLDER/'source_manifest.json'),validation_sha256=digest(root/FOLDER/'validation.json'),
        panel_sha256=validation['panel']['sha256'],download_performed_for_this_archive=False,
        code_sha256={f'clicomap/{part}/traffic_clock.py':code_digest(root/f'clicomap/{part}/traffic_clock.py')
                     for part in ('data_access','planning','reporting')})
    return dict(version=1,region=region,rows=rows,source_version=source)
