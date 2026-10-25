"""Descriptive calendar and joint-observation support, never adjustment or confidence."""
from datetime import date,timedelta
from collections import Counter
import math

WEATHER=('wind_speed_mean_ms','pblh_m','precipitation_mm','temperature_2m_c')
LIMITATIONS=[
    '요일 구성과 PM·기상 동시 자료의 기술적 점검입니다. 비교 가능 판정·신뢰도 점수·기상보정·정책 인과효과가 아닙니다.',
    '요일 구성이 같아도 공휴일·기상·동시정책·외부유입·측정소 구성이 다를 수 있습니다. 달력 요일만으로 휴일을 확정하지 않습니다.',
    '기상 수치는 기존 품질조건을 통과한 자료만 재사용합니다. 재분석·관측 기반 공간 대용은 현장 실측이나 당시 발행 예보와 구분합니다.',
    'PM2.5와4개 기상이 동시에 있는 날은 자료 지원 범위를 뜻합니다. 날씨가 서로 같다는 뜻이나 정책효과 검증 표본수가 아닙니다.',
    '기상 유래는 일별 행의 기존 메타데이터입니다. 변수별 세부 출처는 공고 전후 기상 표와 원장에서도 확인해야 합니다.',
    '원문 교통 요일 표시는 제공된 날짜에만 셉니다. 시간대·차량군·지점의 관측 경계는 PM2.5·기상과 다르며 서로 결합한 배출량이 아닙니다.',
    '기상 평균 차이는 양쪽 전기간이 완비된 변수만 계산합니다. 결측을0으로 채우거나 PM2.5 변화의 원인 기여도로 사용하지 않습니다.',
]


def _date(text):
    parsed=date.fromisoformat(text)
    if parsed.isoformat()!=text:raise ValueError('비교 점검의 달력 날짜를 확인하세요.')
    return parsed


def diagnose(doc):
    windows=doc['windows'];by_window={w['id']:{} for w in windows}
    if len(by_window)!=len(windows) or 'requested' not in by_window:raise ValueError('비교 점검 창의 고유키를 확인하세요.')
    for row in doc['daily']:
        day=_date(row['date']);window=row['window']
        if window not in by_window or row['date'] in by_window[window]:raise ValueError('비교 점검 일별 자료가 중복됐습니다.')
        for field in ('pm25',*WEATHER):
            v=row[field]
            if v is not None and (type(v) not in (int,float) or not math.isfinite(v)):
                raise ValueError('비교 점검 관측은 유한한 숫자 또는 결측이어야 합니다.')
        by_window[window][row['date']]=row
    traffic={(r['window'],r['date']):r['reported_day_labels'] for r in doc.get('traffic_context',{}).get('daily',[])}
    speed={(r['window'],r['date']):r['reported_day_label'] for r in doc.get('speed_context',{}).get('daily',[])}
    periods=[]
    def period(identity,label,window,start,end):
        first,last=_date(start),_date(end);count=(last-first).days+1
        if not 1<=count<=366:raise ValueError('비교 점검 기간은1~366일입니다.')
        days=[(first+timedelta(days=i)).isoformat() for i in range(count)]
        if not set(days)<=set(by_window[window]):raise ValueError('비교 점검의 달력 행이 부족합니다.')
        rows=[by_window[window][d] for d in days];valid=[r for r in rows if r['pm25'] is not None]
        weather={}
        for field in WEATHER:
            values=[r[field] for r in rows if r[field] is not None]
            weather[field]=dict(valid_days=len(values),full_mean=None if len(values)!=count else math.fsum(values)/count)
        traffic_labels=Counter();speed_labels=Counter()
        for d in days:
            raw=traffic.get((window,d),[])
            if raw:traffic_labels['·'.join(raw)]+=1
            raw_speed=speed.get((window,d))
            if raw_speed is not None:speed_labels[raw_speed]+=1
        result=dict(id=identity,label=label,window=window,start=start,end=end,expected_days=count,
            pm_valid_days=len(valid),calendar_weekday_counts=[sum(_date(d).weekday()==n for d in days) for n in range(7)],
            pm_weekday_counts=[sum(_date(r['date']).weekday()==n for r in valid) for n in range(7)],
            joint_pm_all_weather_days=sum(r['pm25'] is not None and all(r[k] is not None for k in WEATHER) for r in rows),
            weather=weather,weather_sources=dict(sorted(Counter(r.get('source') or '근거 미표시' for r in rows if any(r[k] is not None for k in WEATHER)).items())),
            traffic_reported_day_labels=dict(sorted(traffic_labels.items())),speed_reported_day_labels=dict(sorted(speed_labels.items())))
        periods.append(result);return result
    for w in windows:
        n=(_date(w['end'])-_date(w['start'])).days+1
        if n!=w['expected_days'] or len(by_window[w['id']])!=n:raise ValueError('비교 점검 창의 달력 범위가 다릅니다.')
        period(w['id'],'조회기간' if w['id']=='requested' else '과거 같은 월일',w['id'],w['start'],w['end'])
    if doc.get('policy_case_comparison'):
        event=_date(doc['policy_case_comparison']['announcement']['date'])
        for key,label,offset,n in [('case-before','직전3일',-3,3),('case-event','공고일',0,1),('case-after','직후3일',1,3)]:
            first=event+timedelta(days=offset);period(key,label,'requested',first.isoformat(),(first+timedelta(days=n-1)).isoformat())
    index={p['id']:p for p in periods};comparisons=[]
    def comparison(left,right,label):
        a,b=index[left],index[right]
        def mix(first,total1,second,total2):
            return None if not total1 or not total2 else all(x*total2==y*total1 for x,y in zip(first,second))
        differences={}
        for field in WEATHER:
            v1,v2=a['weather'][field]['full_mean'],b['weather'][field]['full_mean']
            differences[field]=None if v1 is None or v2 is None else v2-v1
        comparisons.append(dict(left=left,right=right,label=label,
            calendar_weekday_mix_equal=mix(a['calendar_weekday_counts'],a['expected_days'],b['calendar_weekday_counts'],b['expected_days']),
            valid_pm_weekday_mix_equal=mix(a['pm_weekday_counts'],a['pm_valid_days'],b['pm_weekday_counts'],b['pm_valid_days']),
            full_weather_difference_right_minus_left=differences,weather_adjusted=False,causal_effect_validated=False))
    for w in windows:
        if w['id']!='requested':comparison(w['id'],'requested','조회기간 − 과거')
    if 'case-before' in index:comparison('case-before','case-after','직후3일 − 직전3일')
    return dict(version=1,method='descriptive_calendar_joint_support',periods=periods,comparisons=comparisons,
        weather_adjusted=False,confidence_score=None,causal_policy_effect=None,limitations=LIMITATIONS.copy())
