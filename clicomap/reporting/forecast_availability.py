"""Reproducible archive clock evidence and separately supplied receipt times."""

from copy import deepcopy
from datetime import date, timedelta

from clicomap.data_access.paths import DataPaths
from clicomap.planning.documents import fingerprint
from clicomap.planning.forecast_availability import TIME_LABELS, assess, show_time


KIND='forecast_availability'
ARCHIVE_TABLE='보관 전망의 날짜·입력'
CLOCK_TABLE='발표와 자료 입수 시각'
EVIDENCE_TABLE='판정 근거'
METHOD='보관 전망의 달력 날짜와 실제 공개·입수 시각은 별도라는 전제에서 같은 시간대의 시각 차이를 계산합니다.'
SOURCES=(
    dict(title='에어코리아 · 최종확정 시간 자료',url='https://airkorea.or.kr/web/last_amb_hour_data?pMENU_NO=123',
         basis='확정 전에는 실시간 조회. 보관 날짜만으로 당시 제공된 자료 버전을 확인할 수 없습니다.'),
    dict(title='ECMWF · ERA5 자료 공개 지연',url='https://confluence.ecmwf.int/spaces/CKB/pages/76414402/ERA5%2Bdata%2Bdocumentation',
         basis='ERA5T는 일반적으로 약 5일 뒤 제공됩니다. 이 일반 일정은 개별 자료의 입수 시각이 아닙니다.'),
)
LIMITS=(
    '보관 전망은 후향 분석입니다. 기준일, 관측일, 대상일과 자료의 실제 공표·입수·모형 실행 시각은 서로 다른 기록입니다.',
    '입수 가능은 입력한 기록에서 그 자료가 발표 시각까지 도착했다는 뜻입니다. 실제로 모형에 넣은 버전은 실행 입력 목록과 자료 지문이 있어야 확인할 수 있습니다.',
    '집계일을 입력하면 한국 날짜가 끝나는 다음 날 00:00을 별도 기준으로 봅니다. 그 전에 입수한 값이 있어도 같은 날 전체를 포함한 일평균은 만들 수 없습니다.',
    '공식 발령과 항만 근로자의 시간대별 현장 노출은 별도 자료가 필요합니다.',
)


def archive_source(fields):
    region=fields.get('region')
    target=fields.get('target_date')
    if not (region and target):
        return dict(state='scope_required')
    try:
        from clicomap.data_access.pm_outlook import load_outlook

        forecasts,_,evaluation=load_outlook(DataPaths.from_environment())
        subset=forecasts.loc[forecasts.region.eq(region['code'])]
        match=subset.loc[subset.date.eq(target)]
        if len(match)!=1:
            return dict(state='no_matching_row',first=subset.date.min().date().isoformat() if len(subset) else None,
                        last=subset.date.max().date().isoformat() if len(subset) else None)
        row=match.iloc[0]
        import pandas as pd

        observed=float(row.observed) if pd.notna(row.observed) else None
        return dict(state='matched',region=region['code'],target_date=target,cutoff=(date.fromisoformat(target)-timedelta(days=1)).isoformat(),
                    prior=float(row.previous),center=float(row.center),observed=observed,
                    forecast_sha256=evaluation['files']['forecast_days.parquet'],
                    protocol_version=evaluation['protocol']['version'],versions_verified=False)
    except (OSError,ValueError,KeyError,TypeError):
        return dict(state='archive_unavailable')


def status(row):
    return '발표까지 입수' if row['available_by_issue'] else '발표 뒤 입수'


def clock_note(row):
    if row['before_observation_end'] is True:
        return '집계일 전체가 끝나기 전 · 완결 일평균으로 쓸 수 없음'
    if row['before_observation_end'] is False:
        return '집계일 종료 이후'
    return '이 자료가 집계한 관측일 미지정'


def _summary(work,archive):
    if rows:=work['comparisons']:
        parts=[f"{TIME_LABELS[row['key']]}는 {abs(row['minutes']):,}분 {'전' if row['minutes']<0 else '후'}" if row['minutes'] else
               f"{TIME_LABELS[row['key']]}는 발표와 같은 시각" for row in rows]
        ending=' 입력한 시각의 대조이며 실제 사용 버전은 실행 원장이 필요합니다.'
        if work['issue_before_observation_end']:
            ending=' 발표 시각에는 지정한 집계일이 끝나기 전이어서 그 날의 완결 일평균은 사용할 수 없습니다.'+ending
        return '발표 시각을 기준으로 보면 '+' · '.join(parts)+'입니다.'+ending
    if archive['state']=='matched':
        return (f"보관 전망은 {archive['cutoff']} 일평균 {archive['prior']:.2f}µg/m³를 입력한 후향 계산입니다. "
                '원장에 실제 발표·입수 시분과 당시의 잠정·확정 버전이 없어 당시 사용 가능 여부를 확인할 수 없습니다.')
    return '관측이 발표 전에 들어왔는지 확인하려면 예보 발표 시각과 같은 관측 자료의 잠정·확정 입수 시각이 필요합니다.'


def build(fields,question,*,archive=None):
    archive=archive_source(fields) if archive is None else archive
    work=assess(fields)
    tables={ARCHIVE_TABLE:[],CLOCK_TABLE:[],EVIDENCE_TABLE:[]}
    inputs=[]
    for key,label in (('region','지역'),('target_date','예보 대상일'),('observation_date','시각 비교 대상의 관측 집계일')):
        if key in fields:
            value=fields[key]['name'] if key=='region' else fields[key]
            inputs.append(dict(label=label,value=value,unit='',basis='사용자 입력',source='대화 원문'))
    for key,item in fields.get('times',{}).items():
        basis='사용자가 제시한 시각'+(' · 시간대 미지정은 KST로 해석' if item['assumed_kst'] else ' · KST로 변환')
        inputs.append(dict(label=TIME_LABELS[key],value=show_time(item['at']),unit='',basis=basis,source=item['quote']))
    if archive['state']=='matched':
        tables[ARCHIVE_TABLE]=[
            {'역할':'전망에 적용된 마지막 관측일','날짜':archive['cutoff'],'PM2.5(µg/m³)':archive['prior'],'시간 근거':'입력 관측의 달력일 · 당시 입수 시분 미기록'},
            {'역할':'보관 전망의 중심값','날짜':archive['target_date'],'PM2.5(µg/m³)':archive['center'],'시간 근거':'대상일 · 당시 발표 기록 없음'},
            {'역할':'대상일 관측 · 평가용','날짜':archive['target_date'],'PM2.5(µg/m³)':archive['observed'],'시간 근거':'전망 입력에 포함되지 않음'},
        ]
    elif archive['state']=='no_matching_row':
        tables[ARCHIVE_TABLE]=[{'역할':'같은 지역·대상일의 전망 행 미보유','날짜':fields.get('target_date'),'PM2.5(µg/m³)':None,
                                '시간 근거':f"보유 범위 {archive['first']}~{archive['last']}" if archive['first'] else '같은 지역의 원장 없음'}]
    metrics=[]
    times=fields.get('times',{})
    for row in work['comparisons']:
        name=TIME_LABELS[row['key']]
        tables[CLOCK_TABLE].append({'자료':name,'입수(KST)':show_time(times[row['key']]['at']),
                                    '발표 대비 차이(분)':row['minutes'],'시각 기준 판정':status(row),'집계일 기준':clock_note(row)})
        metrics.append(dict(label=name+' · 발표 대비',unit='분',value=row['minutes'],basis='사용자가 제시한 같은 시계의 시각 대조'))
    tables[EVIDENCE_TABLE]=[{'자료':item['title'],'확인 범위':item['basis']} for item in SOURCES]+[
        {'자료':'실제 전망 실행 입력','확인 범위':'작업 실행 시각과 사용 자료별 ID·버전·수신 내역이 필요합니다.'}]
    if archive['state']=='matched':
        tables[EVIDENCE_TABLE].insert(0,{'자료':'보관 전망 행의 버전·지문',
                                        '확인 범위':archive['protocol_version']+' · SHA-256 '+archive['forecast_sha256']})
    doc=dict(version='forecast-availability-v1',method=METHOD,work=work,archive=deepcopy(archive),source_snapshot={'sources':list(SOURCES)})
    result=dict(kind=KIND,title='예보 당시 자료 이용 가능성',summary=_summary(work,archive),inputs=inputs,metrics=metrics,rows=[],tables=tables,
                limitations=list(LIMITS),document=doc,adapter_request=dict(fields=deepcopy(fields),question=question))
    result['seal']=fingerprint(result)
    return result


def validate_result(result):
    request=result['adapter_request']
    if result!=build(request['fields'],request['question']):
        raise ValueError('발표·입수 시각 또는 보관 전망 행을 다시 확인해 주세요.')
