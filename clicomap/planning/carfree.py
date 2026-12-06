"""Assess schedules, bus travel, observations and road coverage independently."""

from math import isfinite


SCALARS = {
    'fixed':('공통 1회 준비비','원'), 'hour_cost':('시간당 통제비','원/시간'),
    'hour_count':('시간당 통제대상 통행량','대/시간'), 'budget':('예산 상한','원'),
    'bus_before_km':('버스 통제 전 거리','km'), 'bus_after_km':('버스 통제 중 거리','km'),
    'bus_before_speed':('버스 통제 전 속도','km/h'), 'bus_after_speed':('버스 통제 중 속도','km/h'),
    'bus_runs':('같은 비교 범위의 공통 버스 운행횟수','회'),
    'bus_before_ef':('버스 통제 전 NOx 계수','g/km'), 'bus_after_ef':('버스 통제 중 NOx 계수','g/km'),
    'shop_before':('상가 앞 시행 전 농도','µg/m³'), 'shop_after':('상가 앞 시행 중 농도','µg/m³'),
    'district_before':('구 측정소 시행 전 농도','µg/m³'), 'district_after':('구 측정소 시행 중 농도','µg/m³'),
}
PERIODS = {'pilot':'시범일','sat':'토요일','sun':'일요일','sun_cap':'일요일 종료 상한'}
ROSTER = {'roads':'두 구역 전체 도로','closed':'통제 도로','detours':'우회 도로'}
KEYS = {
    'schedule': ('pilot','sat','sun','sun_cap','fixed','hour_cost','hour_count','budget','reference'),
    'bus': tuple(key for key in SCALARS if key.startswith('bus_'))+('want_nox',),
    'monitor': ('species','paired','shop_before','shop_after','district_before','district_after'),
    'coverage': tuple(ROSTER),
}
DAEHAKRO_HOURS = (600,1260)
PILOT_SOURCE = dict(title='종로구 · 2025-08-30 대학로 차 없는 거리 통제 공지',
    url='https://www.jongno.go.kr/mayor/bbs/selectBoardArticle.do?bbsId=BBSMSTR_000000001618&menuId=388338&menuNo=388338&nttId=250307',
    date='2025-08-30', start='10:00', end='21:00', scope='혜화역 1번 출구~서울대병원 입구 350m 공지는 TOPIS 참조')
TOPIS_SOURCE = dict(title='서울 TOPIS · 대학로 통제구간과 버스 임시 우회',
    url='https://topis.seoul.go.kr/notice/openNoticeView.do?bdwrSeq=5232&blbdDivCd=02')
BUDGET_SOURCE = dict(title='종로구의회 · 2026년도 예산안 예결위 조정내역 6번',
    url='https://bookcouncil.jongno.go.kr/attach/record/JONGNO/appendix/a09/A0012009.pdf',
    proposed=160_000_000, reduction=50_000_000, adjusted=110_000_000)
CHEONGGYE_SOURCE = dict(title='서울시 · 청계천로 차 없는 거리 재개와 운영 구간',
    url='https://scpm.seoul.go.kr/seoul-policy/evt0221')
BUS_SOURCE = dict(title='서울 열린데이터광장 · 노선별 정류장 구간별 평균 운행시간',
    url='https://data.seoul.go.kr/dataList/OA-21217/A/1/datasetView.do')
AIR_SOURCE = dict(title='에어코리아 · 최종확정 측정자료',
    url='https://www.airkorea.or.kr/web/last_amb_hour_data?pMENU_NO=123')


def _validate(fields,mode):
    for key in KEYS[mode]:
        if key not in SCALARS or key not in fields:
            continue
        label,unit = SCALARS[key]
        value = fields[key]
        minimum = 0.001 if key.endswith(('_km','_speed')) else 0
        maximum = 200 if key.endswith('_speed') else 1e8 if unit!='원' and unit!='원/시간' else 1e14
        if type(value) not in (float,int) or not isfinite(value) or not minimum<=value<=maximum:
            raise ValueError(f'{label}을 {minimum:g}~{maximum:g} {unit} 범위에서 알려주세요.')
        if unit in ('원','원/시간','회') and not float(value).is_integer():
            raise ValueError(label+'을 정수로 알려주세요.')
    if mode=='schedule':
        for key in ('pilot','sat','sun'):
            if key in fields:
                start,end = fields[key]
                if not (type(start) is type(end) is int and 0<=start<end<=1440):
                    raise ValueError(PERIODS[key]+'의 통제 시작·종료를 같은 날의 시각으로 알려주세요.')
        if 'sun_cap' in fields and not 0<=fields['sun_cap']<=1440:
            raise ValueError('일요일 종료 상한을 00:00~24:00 범위에서 알려주세요.')
        if fields.get('reference') and (fields.get('place') or {}).get('code')!='11110':
            raise ValueError('대학로 행사 시간 참고자료는 서울 종로구 시범안에서 사용할 수 있습니다.')
    if mode=='monitor' and fields.get('species') not in (None,'PM2.5','PM10'):
        raise ValueError('비교할 입경을 PM2.5 또는 PM10 중에서 알려주세요.')
    if mode=='coverage':
        for key in KEYS[mode]:
            if key in fields and (len(fields[key])>50 or not all(0<len(item)<=55 for item in fields[key])):
                raise ValueError(ROSTER[key]+'에 도로 이름이나 구간 ID를 50개 이하로 알려주세요.')


def _schedule(fields):
    windows = {label:list(fields[key]) for key,label in PERIODS.items() if key in fields and key!='sun_cap'}
    reference = 'pilot' not in fields and bool(fields.get('reference'))
    if reference:
        windows['시범일'] = list(DAEHAKRO_HOURS)
    actual = {label:max(0,(min(end,fields.get('sun_cap',end) if label=='일요일' else end)-start)/60)
              for label,(start,end) in windows.items()}
    hours = {}
    if '시범일' in actual:
        hours['pilot'] = actual['시범일']
    if {'토요일','일요일'}<=actual.keys():
        hours['weekend'] = actual['토요일']+actual['일요일']
    return dict(windows=windows,actual=actual,reference=reference,hours=hours,
        spending={name:fields['fixed']+time*fields['hour_cost'] for name,time in hours.items()
                  if {'fixed','hour_cost'}<=fields.keys()},
        counts={name:time*fields['hour_count'] for name,time in hours.items() if 'hour_count' in fields})


def _bus(fields):
    time = {phase:60*fields['bus_'+phase+'_km']/fields['bus_'+phase+'_speed'] for phase in ('before','after')
            if {f'bus_{phase}_km',f'bus_{phase}_speed'}<=fields.keys()}
    work = dict(time=time)
    if len(time)==2:
        work['delay']=time['after']-time['before']
        if 'bus_runs' in fields:
            work['delay_total']=work['delay']*fields['bus_runs']/60
    if {'bus_before_ef','bus_after_ef','bus_before_km','bus_after_km'}<=fields.keys():
        grams = [fields[f'bus_{phase}_ef']*fields[f'bus_{phase}_km'] for phase in ('before','after')]
        work.update(grams=grams,nox_delta=grams[1]-grams[0])
        if 'bus_runs' in fields:
            work['nox_total'] = work['nox_delta']*fields['bus_runs']/1000
    return work


def _monitor(fields):
    if not fields.get('species') or fields.get('paired') is not True:
        return {}
    return {site:fields[site+'_after']-fields[site+'_before'] for site in ('shop','district')
            if {site+'_before',site+'_after'}<=fields.keys()}


def _coverage(fields):
    if not {'roads','closed'}<=fields.keys():
        return {}
    universe,closed,detours = (set(fields.get(key,())) for key in ROSTER)
    if closed-universe:
        raise ValueError('통제 도로가 전체 목록에 없습니다. 도로 이름이나 구간 ID를 일치시켜 주세요.')
    return dict(covered=sorted(closed),outside=sorted(universe-closed),reroute=sorted(detours&universe),
                external=sorted(detours-universe),detours_provided='detours' in fields)


MODELS = {'schedule':_schedule,'bus':_bus,'monitor':_monitor,'coverage':_coverage}


def assess(fields):
    mode = fields['mode']
    _validate(fields,mode)
    return MODELS[mode](fields)
