"""Fixed urban PM instruments at the announcement clock; no policy effect estimator."""
from copy import deepcopy
from datetime import date,timedelta
import hashlib,json,math,re

HOUR_DEFINITION=dict(timezone='Asia/Seoul',published_end_hours=list(range(1,25)),
    interval_start_offset_hours=-1,interval_end_exclusive=True,hours_per_day=24,
    quantity='published_urban_pm25_hour_concentration',unit='ug/m3',printed_day_label24_stays_on_printed_day=True)
HOUR_EVIDENCE=dict(source_id='guideline_2024',pdf_page=177,printed_page=169,
    section='별표6-1 대기측정망 데이터 통신규약 ③ 자료생성일시',
    rule='AirKorea/NAMIS의 한 시간 자료는 종료시각 표기; 02:00:00~02:59:59는03시 자료',
    daily_rule_pdf_page=31,daily_rule_printed_page=23,standard_daily_minimum_hours=18)
ADDITIONAL_HOUR_EVIDENCE=dict(source_id='guideline_2022',pdf_page=177,printed_page=171,
    rule='AirKorea/NAMIS 한 시간 자료의 종료시각 표기 예외;02:00:00~02:59:59는03시 자료')
IDENTITY_POLICY=dict(version=1,street_rule='first_two_tokens_parentheses_suffix_whitespace_strict_road_building_v1',
    required_reference='station_boundary_crosswalk_same_code_region_street',physical_history_verified=False,current_seoul_reference_is_historical=False)
MONTH_CATALOG_CONTRACT=dict(version=1,selection='approved_monthly_originals_not_directory_discovery',
    daily_reconciliation='exact_monthly_and_global_with_explicit_null_calendar',
    hour_evidence=dict(source_id='guideline_2016_part1',pdf_page=150,printed_page=142,
        rule='AirKorea/NAMIS 한 시간 자료의 종료시각 표기 예외;02:00:00~02:59:59는03시 자료'),
    physical_history_verified=False,automatic_numeric_policy_input=False)
LIMITATIONS=[
    '원문의 도시대기 측정소 코드·명칭·주소가 비교 창에서 일치하는 집합입니다. 실제 기기 교체·위치 불변·대표성을 독립 검증한 자료는 아닙니다.',
    'AirKorea의 종료시각 표기를 적용합니다.06:00~21:00은07~21시 원문이며, TOPIS의 시작시각06~20시와 같은 시각 범위입니다.24시는 원문 날짜의23:00~24:00입니다.',
    '선택 시간의 모든 고정 측정소·시간값이 완비된 경우만 평균을 냅니다. 이는 별도 분석 포함조건이며 공식15시간 유효성 기준을 만든 것이 아닙니다.',
    '기존 지역 일평균은18시간 이상 측정소의 등가 평균이며 날마다 참여 측정소가 달라질 수 있습니다. 새 고정 측정소·전24시간 완비 평균과 측정 경계가 다릅니다.',
    '유한 비음수 원문을 사용하고0과 공란·음수·비수치·미확보 행을 구분합니다.0은 원문 수치이며 현장 무오염이나 검출한계를 검증하지 않습니다. 원시 기기 상태 플래그는 별도 미확보입니다.',
    '도시대기 농도와 도로 지점 통과 대수는 서로 다른 공간의 측정입니다. 같은 날짜·시각의 자료일수는 동일 위치·상관관계·기상보정·정책 검증이나 신뢰도 점수가 아닙니다.',
    '그 밖 시간도 이월·우회·기상·동시 조치 등의 영향을 받습니다. 비처리 대조군으로 두거나 시간 범위가 다른 평균 차이를 정책 감축량으로 사용하지 않습니다.',
    '공고일은 실제 이행 확인 시점이 아닙니다. 고농도 상황에서 조치가 선택되며, 전일 조치·외부유입·휴일·실제 이행량을 확인해야 정책 인과효과를 평가할 수 있습니다.',
    '2024년1월·2025년1월 보관 원문을 재사용합니다. 다른 날짜·지역의 미확보를0으로 채우지 않습니다. 비용·건강편익·배출감축·투자수익의 자동 입력으로 사용하지 않습니다.']


def _hash(value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def _date(value):
    result=date.fromisoformat(value)
    if result.isoformat()!=value:raise ValueError('PM 시간 비교 날짜 형식을 확인하세요.')
    return result
def _mean(values):return math.fsum(values)/len(values) if values else None
def _close(a,b):return a is None and b is None or type(a) in (int,float) and type(b) in (int,float) and math.isclose(a,b,rel_tol=0,abs_tol=1e-10)
def _identity(row):return hashlib.sha256(json.dumps([row[k] for k in ('region','station_code','station_name','address')],ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def street_key(address):
    """No fuzzy matching: keep a full street and building number, strip label formatting."""
    parts=str(address).split('(')[0].strip().split(maxsplit=2)
    token=re.sub(r'\s+','',parts[2]) if len(parts)==3 else ''
    return token if re.fullmatch(r'.+(?:대로|로|길)\d+(?:-\d+)?',token) else ''


def _history_identity(version,rows):
    refs=version['station_address_reference'];current=version['current_seoul_reference']
    if (not isinstance(refs,list) or not isinstance(current,list) or
        len({(r['station_code'],r['address_key']) for r in refs})!=len(refs) or
        any(r['sgg_code']!=version['region'] for r in refs) or
        len({r['stationId'] for r in current})!=len(current)):
        raise ValueError('고정 지역의 주소 대조 근거 키를 확인하세요.')
    by_code={}
    for row in rows:by_code.setdefault(row['station_code'],{})[row['station_key']]=row
    groups={};excluded=[];assignment={}
    for code,identities in sorted(by_code.items()):
        part=list(identities.values());names={r['station_name'] for r in part};roads={street_key(r['address']) for r in part}
        reason=None;ref=None
        if len(part)==1:key=part[0]['station_key'];basis='exact_raw_address'
        elif len(names)!=1:reason='동일 코드 측정소 명칭 변경'
        elif len(roads)!=1 or '' in roads:reason='동일 코드의 도로명 주소 변경 또는 주소 형식 미확인'
        else:
            road=next(iter(roads))
            matching=[r for r in refs if r['station_code']==code and r['address_key']==road and street_key(r['주소'])==road]
            if len(matching)!=1:reason='코드·지역·도로명 주소가 같은 동결 대조 근거 미확보'
            else:
                ref=matching[0];key=_hash(['street_reference',version['region'],code,next(iter(names)),road]);basis='street_address_proxy'
        if reason:
            excluded.append(dict(station_code=code,station_keys=sorted(identities),reason=reason));continue
        entry={k:part[0][k] for k in ('region','station_code','station_name','address')}
        public=[r for r in current if r['stationId']==code and r['stationNm']==entry['station_name']]
        corroborated=[r for r in public if street_key('서울 '+r['stationAdr'])==street_key(entry['address'])]
        entry.update(station_key=key,comparison_key=key,raw_station_keys=sorted(identities),addresses=sorted({r['address'] for r in part}),
            identity_basis=basis,reference_address=None if ref is None else ref['주소'],
            reference_source_sha256=None if ref is None else ref['source_sha256'],
            current_seoul_address=None if not corroborated else corroborated[0]['stationAdr'],physical_history_verified=False)
        groups[key]=entry
        assignment.update({raw:key for raw in identities})
    index={}
    for row in rows:
        key=assignment.get(row['station_key'])
        if key is None:continue
        target=index.setdefault((row['date'],key),dict(hourly_pm25=[None]*24,source_rows=[None]*24))
        for h,pos in enumerate(row['source_rows']):
            if pos is None:continue
            if target['source_rows'][h] is not None:raise ValueError('주소 표기를 대조한 동일 측정소의 시간 행이 중복되었습니다.')
            target['source_rows'][h]=pos;target['hourly_pm25'][h]=row['hourly_pm25'][h]
    return by_code,groups,excluded,index


def _source(material,parent_source):
    version=material.get('source_version',{})
    if (material.get('version') not in (1,2) or version.get('version')!=material.get('version') or material.get('region')!=version.get('region') or
        version.get('hour_definition')!=HOUR_DEFINITION or version.get('hour_evidence')!=HOUR_EVIDENCE or
        version.get('evidence_stage')!='published_urban_hourly_pm_not_policy_effect' or
        version.get('hourly_data_new_download') is not False or version.get('raw_hourly_instrument_flags_available') is not False):
        raise ValueError('PM 원문·종료시각·측정 경계를 확인하세요.')
    if version['version']==2 and (version.get('identity_policy')!=IDENTITY_POLICY or
        version.get('additional_hour_evidence')!=ADDITIONAL_HOUR_EVIDENCE):
        raise ValueError('추가 연도의 시간·주소 대용 비교 조건이 다릅니다.')
    dependencies={r['id']:r for r in version['verified_dependencies']}
    if parent_source.get('sha256')!=dependencies['base_pm_daily']['sha256']:
        raise ValueError('PM 시간 원장과 기존 일평균 자료 버전이 다릅니다.')
    known={r['id']:r for r in version['verified_sources'] if 'month' in r}
    if len({r['month'] for r in known.values()})!=len(known):raise ValueError('PM 원문 월이 중복되었습니다.')
    catalog=version.get('month_catalog')
    if catalog is not None and (version['version']!=2 or catalog.get('contract')!=MONTH_CATALOG_CONTRACT or
        catalog.get('catalogued_months')!=sorted(r['month'] for r in known.values()) or
        any(not re.fullmatch(r'[a-f0-9]{64}',str(catalog.get(k,''))) for k in ('manifest_sha256','validation_sha256'))):
        raise ValueError('검수한 월별 PM 카탈로그·시간 근거·적용 월이 다릅니다.')
    index={};positions=set()
    for row in material['rows']:
        key=(row['date'],row['station_key']);source=known.get(row['source_id'])
        if (key in index or row['region']!=material['region'] or row['station_key']!=_identity(row) or source is None or
            row['date'][:7]!=source['month'] or row['source_sha256']!=source['sha256'] or row['source_file']!=source['path'] or row['source_sheet']!='Data'):
            raise ValueError('PM 원문 행의 지역·출처·측정소 고유 키가 다릅니다.')
        _date(row['date']);vectors=[row[k] for k in ('hourly_pm25','hourly_raw_text','hourly_status','source_rows')]
        if any(not isinstance(v,list) or len(v)!=24 for v in vectors):raise ValueError('PM24개 종료시각 원문을 확인하세요.')
        for value,token,status,pos in zip(*vectors):
            if pos is None:
                if value is not None or token is not None or status!='row_not_present':raise ValueError('미확보 PM 행과 값이 다릅니다.')
                continue
            if type(pos) is not int or not 2<=pos<=version['source_row_limits'][row['source_id']] or (row['source_id'],pos) in positions:
                raise ValueError('PM 원문 행 위치가 중복되거나 범위를 벗어났습니다.')
            positions.add((row['source_id'],pos))
            if token is not None and not isinstance(token,str):raise ValueError('PM 원문 해석값의 문자열을 확인하세요.')
            if status=='blank':ok=value is None and token is None
            elif status=='published_value':
                try:raw=float(token)
                except (TypeError,ValueError):raw=math.nan
                ok=type(value) in (int,float) and math.isfinite(value) and value>=0 and raw==value
            else:
                try:raw=float(token)
                except (TypeError,ValueError):raw=None
                ok=value is None and ((status=='negative_or_sentinel' and raw is not None and raw<0) or
                    (status=='nonfinite' and raw is not None and not math.isfinite(raw)) or
                    (status=='invalid_text' and raw is None and token is not None) or
                    (status=='invalid_boolean' and token in ('True','False')))
            if not ok:raise ValueError('PM 원문0·공란·이상자료와 사용값이 다릅니다.')
        values=[v for v in row['hourly_pm25'] if v is not None]
        if (type(row['valid_hours']) is not int or row['valid_hours']!=len(values) or row['published_zero_hours']!=sum(v==0 for v in values) or
            not _close(row['day18_mean'],_mean(values) if len(values)>=18 else None)):
            raise ValueError('PM 원문의 시간 수·기존18시간 기준 평균이 다릅니다.')
        index[key]=row
    return version,known,index


def _segment(index,stamp,keys,hours):
    values=[];complete=0;zeros=0
    for key in keys:
        row=index.get((stamp,key));cells=[] if row is None else [row['hourly_pm25'][h] for h in hours]
        use=[v for v in cells if v is not None];values+=use;zeros+=sum(v==0 for v in use)
        complete+=bool(hours and len(use)==len(hours))
    return dict(expected_hour_cells=len(keys)*len(hours),observed_hour_cells=len(values),complete_sites=complete,
        published_zero_hour_cells=zeros,mean=_mean(values) if hours and keys and complete==len(keys) else None)


def _period(rows,label,start,count,outside_applicable):
    part=[r for r in rows if start<=_date(r['date'])<start+timedelta(days=count)]
    result=dict(period=label,start=start.isoformat(),end=(start+timedelta(days=count-1)).isoformat(),expected_days=count)
    for prefix in ('clock','outside','full_day'):
        values=[r[prefix+'_mean'] for r in part if r[prefix+'_mean'] is not None]
        result[prefix+'_valid_days']=len(values)
        result[prefix+'_full_mean']=_mean(values) if len(values)==count else None
    result['outside_applicable']=outside_applicable
    return result


def compare(material,windows,announcement,parent_daily,parent_source,traffic=None):
    version,known,index=_source(material,parent_source);region=material['region']
    if not isinstance(announcement,dict):raise ValueError('선택한 실제 공고를 확인하세요.')
    start,end=announcement.get('start_hour'),announcement.get('end_hour');event=_date(announcement['date'])
    if type(start) is not int or type(end) is not int or not 0<=start<end<=24:raise ValueError('같은 날짜의 정시 공고 범위를 확인하세요.')
    bounds={};all_dates=set()
    for window in windows:
        a,b=_date(window['start']),_date(window['end'])
        if window['id'] in bounds or (b-a).days+1!=window['expected_days']:raise ValueError('PM 비교 기간의 날짜·일수를 확인하세요.')
        stamps=[(a+timedelta(days=i)).isoformat() for i in range(window['expected_days'])];bounds[window['id']]=stamps;all_dates.update(stamps)
    if bounds.get('requested')!=[(event+timedelta(days=i)).isoformat() for i in range(-7,8)]:raise ValueError('공고 전후15일 조회를 확인하세요.')
    source_rows=sorted((deepcopy(r) for r in index.values() if r['date'] in all_dates),key=lambda r:(r['date'],r['source_id'],r['station_key']))
    for stamp in all_dates:
        rows=sorted((r for r in source_rows if r['date']==stamp),key=lambda r:(r['source_id'],r['station_key']))
        expected=version['region_day_sha256'].get(stamp)
        if expected is not None and _hash(rows)!=expected or expected is None and rows:
            raise ValueError('조회 날짜의 PM 원문 행이 누락되거나 바뀌었습니다.')
    parent={(r['window'],r['date']):r for r in parent_daily}
    available_months={s['month'] for s in known.values()}
    # Reconcile all published urban stations before applying the stricter fixed-cohort analysis.
    for window,stamps in bounds.items():
        for stamp in stamps:
            if stamp[:7] not in available_months:continue
            row=parent.get((window,stamp))
            if row is None:raise ValueError('기존 PM 일별 조회와 시간 원장의 날짜 연결이 끊어졌습니다.')
            per_station={}
            for raw in source_rows:
                if raw['date']!=stamp:continue
                hours=per_station.setdefault(raw['station_code'],{})
                for h,value in enumerate(raw['hourly_pm25']):
                    if raw['source_rows'][h] is None:continue
                    if h in hours:raise ValueError('동일 측정소·날짜·시간이 중복 집계되었습니다.')
                    hours[h]=value
            station_means=[]
            for cells in per_station.values():
                valid=[v for v in cells.values() if v is not None]
                if len(valid)>=18:station_means.append(_mean(valid))
            if not _close(row['pm25'],_mean(station_means)) or row['station_count'] is not None and row['station_count']!=len(station_means):
                raise ValueError('원문18시간 재집계와 기존 지역 일평균·측정소 수가 다릅니다.')
            if per_station and row.get('source_sha256')!=next(s['sha256'] for s in known.values() if s['month']==stamp[:7]):
                raise ValueError('동일 날짜 PM 일별 관측과 시간 원문 출처가 다릅니다.')
    relevant=[wid for wid,stamps in bounds.items() if any(s[:7] in available_months for s in stamps)]
    fixed=[];excluded=[]
    history=version['version']==2;groups={}
    if history:
        by_code,groups,excluded,index=_history_identity(version,source_rows)
        for key,group in sorted(groups.items()):
            if any(not any(stamp in bounds[wid] and len([v for v in r['hourly_pm25'] if v is not None])>=18 for (stamp,k),r in index.items() if k==key) for wid in relevant):
                excluded.append(dict(station_code=group['station_code'],station_keys=group['raw_station_keys'],reason='한 비교 창의18시간 유효 일평균 원문 미확보'))
            else:fixed.append(key)
    else:
        by_code={}
        for row in source_rows:by_code.setdefault(row['station_code'],set()).add(row['station_key'])
        for code,identities in sorted(by_code.items()):
            reason=None
            if len(identities)!=1:reason='동일 코드의 원문 명칭·주소 변경'
            else:
                key=next(iter(identities))
                if any(not any(r['station_key']==key and r['date'] in bounds[wid] and r['day18_mean'] is not None for r in source_rows) for wid in relevant):
                    reason='한 비교 창의18시간 유효 일평균 원문 미확보'
            if reason:excluded.append(dict(station_code=code,station_keys=sorted(identities),reason=reason))
            else:fixed.append(next(iter(identities)))
    fixed.sort();clock=list(range(start,end));outside=[h for h in range(24) if h not in clock]
    road={};road_signature=None
    if traffic is not None:
        expected=dict(id=announcement['id'],date=announcement['date'],start_hour=start,end_hour=end)
        if (traffic.get('region')!=region or traffic.get('reference_announcement')!=expected or traffic.get('clock_start_hours')!=clock or
            [(w['window'],w['start'],w['end']) for w in traffic['windows']]!=[(w['id'],w['start'],w['end']) for w in windows]):
            raise ValueError('PM과 교통의 공고·지역·시간 범위가 다릅니다.')
        road={(r['window'],r['date']):r for r in traffic['daily']};road_signature=_hash(traffic['source_version'])
        if len(road)!=len(traffic['daily']):raise ValueError('같은 시각 교통 일별 키가 중복되었습니다.')
    daily=[];summaries=[]
    for window in windows:
        wid=window['id'];part=[]
        for n,stamp in enumerate(bounds[wid],1):
            result=dict(window=wid,date=stamp,relative_day=n,calendar_weekday=_date(stamp).weekday(),expected_sites=len(fixed))
            for label,hours in [('clock',clock),('outside',outside),('full_day',list(range(24)))]:
                result.update({label+'_'+k:v for k,v in _segment(index,stamp,fixed,hours).items()})
            existing=parent.get((wid,stamp))
            if existing is None:raise ValueError('PM 일별 달력과 기존 조회 범위가 다릅니다.')
            result['existing_regional_day18_mean']=existing['pm25']
            if traffic is not None and (wid,stamp) not in road:raise ValueError('동일 날짜의 교통 조회 연결이 끊어졌습니다.')
            result['traffic_clock_total']=None if traffic is None else road[(wid,stamp)]['clock_total']
            result['same_clock_both_observed']=result['clock_mean'] is not None and result['traffic_clock_total'] is not None
            part.append(result)
        summary=_period(part,'',_date(window['start']),window['expected_days'],bool(outside));summary.pop('period')
        summary.update(window=wid,source_available=any(s[:7] in available_months for s in bounds[wid]),
            same_clock_both_days=sum(r['same_clock_both_observed'] for r in part),traffic_comparison_available=traffic is not None)
        if history:
            summary['national_months_available']=summary['source_available']
            summary['region_hour_rows']=sum(r['date'] in bounds[wid] for r in source_rows)
            summary['source_available']=summary['region_hour_rows']>0
            summary['traffic_comparison_available']=traffic is not None and next(r for r in traffic['windows'] if r['window']==wid)['source_available']
        summaries.append(summary);daily+=part
    requested=[r for r in daily if r['window']=='requested']
    periods=[_period(requested,label,event+timedelta(days=offset),count,bool(outside)) for label,offset,count in
        [('직전3일',-3,3),('공고일',0,1),('직후3일',1,3),('전주 같은 요일',-7,1)]]
    before,at,after,prior=periods
    difference=lambda a,b:None if a is None or b is None else a-b
    result=dict(version=1,region=region,reference_announcement=dict(id=announcement['id'],date=announcement['date'],start_hour=start,end_hour=end),
        hour_definition=deepcopy(HOUR_DEFINITION),hour_evidence=deepcopy(HOUR_EVIDENCE),timezone_basis=version['timezone_basis'],
        selected_published_end_hours=[h+1 for h in clock],clock_start_hours=clock,outside_start_hours=outside,outside_applicable=bool(outside),
        source_version=deepcopy(version),parent_observations_source=deepcopy(parent_source),traffic_clock_source_signature=road_signature,
        candidate_stations=len(by_code),matched_sites=len(fixed),fixed_station_keys=fixed,excluded_stations=excluded,
        fixed_stations=([deepcopy(groups[key]) for key in fixed] if history else [{k:next(r for r in source_rows if r['station_key']==key)[k] for k in ('station_key','station_code','station_name','address','region')} for key in fixed]),
        source_rows=source_rows,windows=summaries,daily=daily,
        case_comparison=dict(rows=periods,clock_after_minus_before=difference(after['clock_full_mean'],before['clock_full_mean']),
            clock_event_minus_prior_week=difference(at['clock_full_mean'],prior['clock_full_mean']),causal_policy_effect=None),
        automatic_numeric_policy_input=False,policy_effect_validated=False,limitations=deepcopy(LIMITATIONS))
    if history:
        result.update(version=2,identity_policy=deepcopy(IDENTITY_POLICY),additional_hour_evidence=deepcopy(ADDITIONAL_HOUR_EVIDENCE),
            fixed_comparison_keys=fixed,fixed_stations=[deepcopy(groups[k]) for k in fixed],
            fixed_station_keys=sorted(k for key in fixed for k in groups[key]['raw_station_keys']),
            address_alias_sites=sum(groups[k]['identity_basis']=='street_address_proxy' for k in fixed))
        result['limitations'][0]='동일 지역·코드·명칭·도로명 주소를 대조합니다. 원문 주소 표기가 다른 경우 동결 주소 원장과 맞춘 대용 연결로 표시하며 실제 위치·기기 불변은 미검증입니다.'
        result['limitations'][-1]='2022~2025년1월 보관 원문을 재사용합니다. 원문 없는 월·지역·날짜를0으로 채우지 않으며 비용·건강·배출감축·투자수익의 자동 입력으로 쓰지 않습니다.'
        result['limitations'].append('현재 서울 공식 목록은 코드·도로명 주소의 추가 대조 근거이며 과거 이전·기기 교체 이력이 아닙니다. 설치년도를 연속성 증거로 사용하지 않습니다.')
    if version.get('month_catalog') is not None:
        coverage=[]
        for summary in summaries:
            stamps=bounds[summary['window']];months=sorted({s[:7] for s in stamps})
            summary['required_months']=months;summary['missing_months']=[m for m in months if m not in available_months]
            summary['national_months_complete']=not summary['missing_months']
            for month in months:
                source=next((s for s in known.values() if s['month']==month),None)
                raw=[r for r in source_rows if r['date'] in stamps and r['date'].startswith(month)]
                coverage.append(dict(window=summary['window'],month=month,expected_days=sum(s.startswith(month) for s in stamps),
                    national_source_available=source is not None,source_id=None if source is None else source['id'],
                    source_file=None if source is None else source['path'],source_sha256=None if source is None else source['sha256'],
                    region_observed_days=len({r['date'] for r in raw}),region_station_days=len(raw),
                    region_source_hour_rows=sum(p is not None for r in raw for p in r['source_rows']),
                    valid_pm_hour_cells=sum(v is not None for r in raw for v in r['hourly_pm25']),
                    published_zero_hour_cells=sum(v==0 for r in raw for v in r['hourly_pm25'] if v is not None),
                    clock_complete_days=sum(r['window']==summary['window'] and r['date'].startswith(month) and r['clock_mean'] is not None for r in daily)))
        result['monthly_coverage']=coverage
        result['limitations'][-2]='검수한 월별 원문 카탈로그를 재사용합니다. 조회 창에 필요한 월과 지역 관측을 따로 확인하며 미확보·공란을0으로 채우지 않습니다. 비용·건강·배출감축·투자수익의 자동 입력으로 쓰지 않습니다.'
        result['limitations'].append('2016지침 제1권 PDF150쪽·인쇄142쪽에도 AirKorea/NAMIS 종료시각 예외가 있습니다. 지침은 시간 표기의 문서 근거이며 각 과거 측정기의 시각·가동·위치 이력을 검증하지 않습니다.')
    return result


def checked_context(context,windows,announcement,parent_daily,parent_source,traffic=None):
    material=dict(version=context.get('version',1),region=context['region'],rows=deepcopy(context['source_rows']),source_version=deepcopy(context['source_version']))
    if context!=compare(material,windows,announcement,parent_daily,parent_source,traffic):
        raise ValueError('PM 시간대 기록의 원문·고정 측정소·자료 완결성·해석 경계가 다릅니다.')
    return context
