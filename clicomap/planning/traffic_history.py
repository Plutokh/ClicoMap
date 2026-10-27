"""Fixed station-direction calendar comparisons, not causal policy evaluation."""
from copy import deepcopy
from datetime import date,timedelta
import math
import re
import hashlib
import json

LIMITATIONS=[
    '서울 TOPIS의 주소 기준 지점·방향별 공개 통과 대수입니다. 같은 차량이 여러 지점을 지날 수 있어 고유 차량 수·시군구 전체 통행량·VKT가 아닙니다.',
    '자료가 있는 각 비교 창에서 하루 이상24시간이 완비되고 지점명·방향·구간·좌표·주소 시군구가 일치하는 고정 지점 집합만 비교합니다. 나머지 지점은 제외하며 대표성은 검증되지 않았습니다.',
    '고정 지점 중 하나라도 당일24시간이 부족하면 합계는 미산출입니다. 부분 시간 합계나 지점 수가 다른 날을 전체 합계로 연결하지 않습니다. 전24시간0은 의심값으로 제외합니다.',
    '요일·휴일·설 연휴·기상·우회·외부 유입·동시 조치가 다릅니다. 전후 차이와 전주 같은 요일 차이는 정책 준수율·차량 주행감소·인과효과가 아닙니다.',
    '공고 운영시간과24시간 통과 대수·도시대기 일평균의 경계가 다릅니다. 차종·연료·연식별 구성, 지점-도로 길이와 차량군 경로는 미연결이며 배출·농도·건강·비용 계산의 기본값으로 쓰지 않습니다.',
    '확보한2024년1월·2025년1월만 연결합니다. 다른 날짜·지역은 미확보이며0이나 무통행을 뜻하지 않습니다. 원문 수치의 검지기 보정·현장 정확도는 독립 검증하지 않았습니다.',
]


def _valid(row):
    value=row.get('complete_day_count')
    return type(value) in (int,float) and math.isfinite(value) and value>0 and int(value)==value and row['valid_hours']==24 and not row['all_zero_suspect']


def compare(material,windows,region,event_date=None):
    if (not isinstance(material,dict) or material.get('version')!=1 or material.get('region')!=region or
        material.get('source_version',{}).get('evidence_stage')!='published_detector_counts_not_policy_effect'):
        raise ValueError('교통 관측의 지역·검수 범위를 확인하세요.')
    records=sorted(deepcopy(material['rows']),key=lambda r:(r['date'],r['station_key']));seen=set();meta={}
    for row in records:
        if (row.get('region')!=region or date.fromisoformat(row['date']).isoformat()!=row['date'] or
            row.get('calendar_weekday')!=date.fromisoformat(row['date']).weekday()):
            raise ValueError('교통 날짜·지역이 다릅니다.')
        key=(row['date'],row['station_key'])
        if key in seen:raise ValueError('교통 지점·방향·날짜가 중복되었습니다.')
        seen.add(key)
        if (not re.fullmatch('[a-f0-9]{64}',row['station_key']) or not re.fullmatch('[a-f0-9]{64}',row['source_sha256']) or
            type(row['valid_hours']) is not int or not 0<=row['valid_hours']<=24 or row['expected_hours']!=24 or
            type(row['all_zero_suspect']) is not bool):
            raise ValueError('교통 관측 완결성·출처를 확인하세요.')
        value=row.get('complete_day_count')
        if value is not None and not _valid(row):raise ValueError('불완전 교통 관측을 전일 합계로 쓸 수 없습니다.')
        if value is None and row['valid_hours']==24 and not row['all_zero_suspect']:
            raise ValueError('교통24시간 완비 표시와 합계가 다릅니다.')
        if row['all_zero_suspect'] and (row['valid_hours']!=24 or row['partial_hour_sum']!=0 or row['published_zero_hours']!=24):
            raise ValueError('교통 전시간0 표시와 원문 수치가 다릅니다.')
        identity={k:row[k] for k in ('station_id','station_name','direction','movement','region','district','latitude','longitude')}
        key_fields=[identity[k] for k in ('station_id','station_name','direction','movement','region','latitude','longitude')]
        if hashlib.sha256(json.dumps(key_fields,ensure_ascii=False).encode()).hexdigest()!=row['station_key']:
            raise ValueError('교통 지점명·방향·좌표와 지점 식별자가 다릅니다.')
        if row['station_key'] in meta and meta[row['station_key']]!=identity:
            raise ValueError('고정 교통 지점의 정의가 바뀌었습니다.')
        meta[row['station_key']]=identity
    parts=[];eligible=[];all_keys=set()
    for window in windows:
        part=[row for row in records if window['start']<=row['date']<=window['end']]
        parts.append(part);all_keys.update(row['station_key'] for row in part)
        if part:eligible.append({row['station_key'] for row in part if _valid(row)})
    cohort=sorted(set.intersection(*eligible)) if eligible else []
    rows=[];summaries=[]
    for window,part in zip(windows,parts):
        by_key={(row['date'],row['station_key']):row for row in part}
        period=[]
        for offset in range(window['expected_days']):
            day=date.fromisoformat(window['start'])+timedelta(days=offset);stamp=day.isoformat()
            matches=[by_key.get((stamp,key)) for key in cohort]
            valid=[row for row in matches if row is not None and _valid(row)]
            total=sum(row['complete_day_count'] for row in valid) if cohort and len(valid)==len(cohort) else None
            labels=sorted({row['reported_day_label'] for row in matches if row is not None})
            item=dict(window=window['id'],date=stamp,relative_day=offset+1,calendar_weekday=day.weekday(),
                reported_day_labels=labels,expected_sites=len(cohort),complete_sites=len(valid),
                fixed_panel_count=total,available_complete_site_sum=sum(row['complete_day_count'] for row in valid) if valid else None)
            rows.append(item);period.append(item)
        values=[r['fixed_panel_count'] for r in period if r['fixed_panel_count'] is not None]
        summaries.append(dict(window=window['id'],start=window['start'],end=window['end'],expected_days=window['expected_days'],
            source_rows=len(part),valid_days=len(values),fixed_panel_full_mean=sum(values)/len(values) if len(values)==window['expected_days'] else None,
            source_available=bool(part)))
    result=dict(version=1,region=region,evidence_stage='descriptive_fixed_detector_panel',
        matched_sites=len(cohort),candidate_sites=len(all_keys),excluded_sites=len(all_keys-set(cohort)),
        stations=[dict(station_key=k,**meta[k]) for k in cohort],windows=summaries,daily=rows,
        source_rows=sorted({(row['date'],row['station_key']):row for part in parts for row in part}.values(),key=lambda r:(r['date'],r['station_key'])),
        source_version=deepcopy(material['source_version']),policy_effect_validated=False,automatic_numeric_policy_input=False,
        actual_implementation_intensity=None,causal_policy_effect=None,limitations=deepcopy(LIMITATIONS))
    if event_date is not None:
        by_day={row['date']:row for row in rows if row['window']=='requested'};when=date.fromisoformat(event_date);periods=[]
        for name,offset,count in [('직전3일',-3,3),('공고일',0,1),('직후3일',1,3),('전주 같은 요일',-7,1)]:
            days=[when+timedelta(days=offset+i) for i in range(count)]
            chosen=[by_day.get(day.isoformat()) for day in days]
            values=[row['fixed_panel_count'] for row in chosen if row and row['fixed_panel_count'] is not None]
            periods.append(dict(period=name,start=days[0].isoformat(),end=days[-1].isoformat(),expected_days=count,valid_days=len(values),
                fixed_panel_full_mean=sum(values)/count if len(values)==count else None,
                calendar_weekdays=[d.weekday() for d in days],
                reported_day_labels=[by_day.get(d.isoformat(),{}).get('reported_day_labels',[]) for d in days]))
        before,event,after,prior=[p['fixed_panel_full_mean'] for p in periods]
        result['case_comparison']=dict(event_date=event_date,rows=periods,
            after_minus_before=None if before is None or after is None else after-before,
            event_minus_prior_week=None if event is None or prior is None else event-prior,
            weekday_mix_adjusted=False,holiday_adjusted=False,causal_policy_effect=None)
    return result
