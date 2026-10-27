"""Reproduce 24 original one-hour cells without changing the frozen daily panel."""
from pathlib import Path
from copy import deepcopy
import json,sys
import pandas as pd

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from clicomap.data_access.traffic_clock import FOLDER,BASE,PANEL,DEPENDENCIES,HOUR_DEFINITION,parse_workbook
from clicomap.data_access.replay_predictions import digest


def save(path,content):
    path.parent.mkdir(parents=True,exist_ok=True)
    if path.exists():
        if path.read_bytes()!=content:raise ValueError('동결 시간 검수 결과가 다릅니다: '+str(path))
    else:path.write_bytes(content)


def json_bytes(value):return (json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode('utf-8')


def main():
    original=json.loads((ROOT/BASE/'source_manifest.json').read_text('utf-8'))
    for source in original['sources']:
        path=ROOT/source['path']
        if digest(path)!=source['sha256'] or path.stat().st_size!=source['bytes']:raise ValueError('기존 원문 지문이 다릅니다.')
    dependencies=[dict(id=key,path=path.as_posix(),sha256=digest(ROOT/path),bytes=(ROOT/path).stat().st_size)
                  for key,path in DEPENDENCIES.items()]
    prior_review=json.loads((ROOT/DEPENDENCIES['base_validation']).read_text('utf-8'))
    if prior_review['panel']['sha256']!=digest(ROOT/DEPENDENCIES['base_daily_panel']):
        raise ValueError('기존 동결 전일 원장의 검수 지문이 다릅니다.')
    props=json.loads((ROOT/DEPENDENCIES['geography']).read_text('utf-8'))['features']
    codes={f['properties']['sgg_short_name']:f['properties']['sgg_code'] for f in props if f['properties']['sido_code']=='11'}
    rows=[];legends=[]
    for source in original['sources']:
        if source.get('observation_month'):
            cells,legend=parse_workbook(ROOT/source['path'],source,codes);rows.extend(cells);legends.append(legend)
    frame=pd.DataFrame(rows).sort_values(['date','station_key']).reset_index(drop=True)
    if frame.duplicated(['date','station_key']).any():raise ValueError('지점·방향·날짜 키가 중복되었습니다.')
    daily=pd.read_parquet(ROOT/DEPENDENCIES['base_daily_panel']).sort_values(['date','station_key']).reset_index(drop=True)
    if set(daily.columns)!=set(frame.columns)-{'hourly_counts'}:raise ValueError('기존 전일 원장 열이 다릅니다.')
    pd.testing.assert_frame_equal(frame[list(daily.columns)],daily,check_dtype=False)
    candidate=ROOT/'tmp/planning/traffic_hours/hour-cells-candidate.parquet'
    candidate.parent.mkdir(parents=True,exist_ok=True);frame.to_parquet(candidate,index=False)
    save(ROOT/PANEL,candidate.read_bytes())
    manifest=dict(version=1,review_recorded_on='2026-10-26',download_performed_for_this_archive=False,
        sources=deepcopy(original['sources']),dependencies=dependencies,
        note='기존 실제 다운로드 원본을 재사용함. 원래 수집 시각·요청·지문을 보존하며 신규 다운로드·최신성으로 주장하지 않음.')
    statistics=[]
    for source_id,part in frame.groupby('source_id',sort=True):
        vectors=part.hourly_counts.tolist()
        statistics.append(dict(source_id=source_id,rows=len(part),first=str(part.date.min()),last=str(part.date.max()),
            expected_hour_cells=len(part)*24,observed_hour_cells=sum(v is not None for cells in vectors for v in cells),
            missing_hour_cells=sum(v is None for cells in vectors for v in cells),
            published_zero_hour_cells=sum(v==0 for cells in vectors for v in cells if v is not None),
            all_day_zero_suspect_rows=int(part.all_zero_suspect.sum()),complete_day_rows=int(part.complete_day_count.notna().sum())))
    validation=dict(version=1,sources=deepcopy(manifest['sources']),dependencies=dependencies,
        hour_definition=deepcopy(HOUR_DEFINITION),legend_cells=legends,
        panel=dict(path=PANEL.as_posix(),sha256=digest(ROOT/PANEL),rows=len(frame),columns=list(frame.columns)),
        statistics=statistics,duplicate_station_dates=0,daily_reconciliation=dict(rows=len(daily),all_existing_columns_equal=True),
        grain='원문 지점·방향·구간·날짜 한 행의 24개 원문 시간 셀; 시간은 KST 시작시각0..23, 각1시간',
        missing='공란=null, 숫자0 보존.24시간 전부0은 기존 원장과 같은 의심값; 선택 시간대의0 판단은 별도 비교에 보존.',
        measured_boundary='검지기 지점 통과 대수. 고유 차량·구 전체 VKT·준수율·정책 효과 아님.')
    save(ROOT/FOLDER/'source_manifest.json',json_bytes(manifest));save(ROOT/FOLDER/'validation.json',json_bytes(validation))
    print(json.dumps(dict(rows=len(frame),daily_reconciliation_equal=True,statistics=statistics),ensure_ascii=False))


if __name__=='__main__':main()
