"""Reproduce PM hour vectors and reconcile the unchanged >=18-hour daily records."""
from pathlib import Path
from copy import deepcopy
import json,sys
import pandas as pd

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from clicomap.data_access.pm_clock import FOLDER,PANEL,DATASETS,DEPENDENCIES,HOUR_DEFINITION,HOUR_EVIDENCE,parse_workbook
from clicomap.data_access.replay_predictions import digest
from clicomap.pipeline.common import RegionMapper
from collect_pm_clock_sources import save,json_bytes


def main():
    manifest=json.loads((ROOT/FOLDER/'source_manifest.json').read_text('utf-8'))
    for source in manifest['sources']+manifest['dependencies']:
        p=ROOT/source['path']
        if digest(p)!=source['sha256'] or p.stat().st_size!=source['bytes']:raise ValueError('PM 원문·의존 자료 지문이 다릅니다.')
    mapper=RegionMapper(station_crosswalk=pd.read_parquet(ROOT/DEPENDENCIES['station_crosswalk']))
    base=pd.read_parquet(ROOT/DEPENDENCIES['base_pm_daily']);profiles=[];rows=[];reconciliations=[]
    keys=['sgg_code','date'];columns=keys+['pm25','station_count','reporting_stations','valid_hours']
    for source in manifest['sources']:
        if source['id'] not in DATASETS:continue
        vectors,daily,profile=parse_workbook(ROOT/source['path'],source,mapper);rows+=vectors;profiles.append(profile)
        stamp=source['month'].replace('-','')
        old=pd.read_parquet(ROOT/DEPENDENCIES['monthly_daily_'+stamp])
        a=daily[columns].sort_values(keys).reset_index(drop=True);b=old[columns].sort_values(keys).reset_index(drop=True)
        pd.testing.assert_frame_equal(a,b,check_dtype=False,check_exact=True)
        selected=base.loc[base.date.dt.strftime('%Y-%m').eq(source['month'])]
        c=selected[columns].sort_values(keys).reset_index(drop=True)
        pd.testing.assert_frame_equal(a,c,check_dtype=False,check_exact=True)
        if not selected.source_sha256.eq(source['sha256']).all() or not old.source_sha256.eq(source['sha256']).all():
            raise ValueError('PM 재집계와 기존 관측의 원본 출처가 다릅니다.')
        reconciliations.append(dict(source_id=source['id'],monthly_rows=len(a),base_series_rows=len(c),exact_numeric_values_equal=True))
        print(json.dumps(profile,ensure_ascii=False),flush=True)
    frame=pd.DataFrame(rows).sort_values(['region','date','station_key','source_id']).reset_index(drop=True)
    if frame.duplicated(['source_id','date','station_key']).any():raise ValueError('PM 시간 원장 키가 중복되었습니다.')
    candidate=ROOT/'tmp/planning/pm_clock/hour-cells-candidate.parquet';candidate.parent.mkdir(parents=True,exist_ok=True)
    frame.to_parquet(candidate,index=False);save(ROOT/PANEL,candidate.read_bytes())
    validation=dict(version=1,sources=deepcopy(manifest['sources']),dependencies=deepcopy(manifest['dependencies']),
        hour_definition=deepcopy(HOUR_DEFINITION),hour_evidence=deepcopy(HOUR_EVIDENCE),
        panel=dict(path=PANEL.as_posix(),sha256=digest(ROOT/PANEL),rows=len(frame),columns=list(frame)),profiles=profiles,
        daily_reconciliation=dict(all_months_equal=True,rows=reconciliations),
        raw_text_basis='reader_decoded_cell_value_not_literal_XML_lexeme',
        spatial_boundary='원문 주소·측정소 코드의 도시대기. 도로 검지기와 동일 위치나 인구가중 노출이 아님.',
        clock_completeness='모든 고정 측정소의 선택시간 전체가 유효한 경우만 평균.18시간 일평균 규칙과 별도인 분석 포함조건.',
        raw_numeric_rule='유한 비음수만 사용. 원문0은 보존하며 공란·음수·비수치와 구분. 현장 기기플래그는 별도 미확보.')
    save(ROOT/FOLDER/'validation.json',json_bytes(validation));print(json.dumps(dict(rows=len(frame),all_months_equal=True),ensure_ascii=False))


if __name__=='__main__':main()
