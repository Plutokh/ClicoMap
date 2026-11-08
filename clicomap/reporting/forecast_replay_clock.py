"""Build a signed companion comparison with the exact same policy at both clocks."""
from clicomap.planning import forecast_decision
from clicomap.planning.forecast_clock_policy_comparison import compare,scenario_key
from .forecast_review import score


NOTICE = '당시 자료 공개 시각을 확인하지 못해 마지막 관측일을 가정한 과거 비교입니다.'


def available_models(replay):
    return list(dict.fromkeys(row['model'] for row in replay['scenarios'] if row['model']!='selected_weather'))


def build_clock_review(part, setting, event, replay, start, end, cost, calculate):
    """Reuse the selected clock's replay and evaluate only the other input clock."""
    models = available_models(replay)
    if not models:
        raise ValueError('기존 기상 선택 예보는 전날 자료의 기록만 있습니다. 두 자료 시점에 공통인 예보 방법을 선택해 주세요.')
    configured = {**replay['request'],'models':models}
    primary = {key:[row for row in replay[key] if row['model'] in models] for key in ('scenarios','daily')}
    primary['request'] = configured
    h = setting['horizon']
    other_clock = 3-h
    alternative = calculate(part,{**setting,'horizon':other_clock},event,configured,start,end)
    groups = compare({h:primary,other_clock:alternative})
    definitions = {scenario_key(row):row for row in primary['scenarios']}
    timing = {(row['model'],row['horizon']):row['single_median_ms'] for row in cost['records']}
    quality = {}
    for model in models:
        clocks = {}
        for horizon in (1,2):
            sample = part.loc[part.model.eq(model)&part.horizon.eq(horizon)]
            actual,_,_ = forecast_decision.flags(sample,event)
            clocks[str(horizon)] = dict(overall=score(sample,sample.observed.notna()),events=score(sample,actual),
                                       cpu_ms=timing.get((model,horizon)))
        quality[model]=clocks
    for group in groups:
        scenario = definitions[group['model'],group['rule'],group['plan']]
        group.update(label=scenario['label'],plan_label=scope(scenario))
        clocks = quality[group['model']]
        if any((group['days'],group['observed'])!=(e['overall']['n'],e['events']['n']) for e in clocks.values()):
            raise ValueError('시행안과 두 자료 시점의 정확도를 계산한 날짜가 일치하지 않습니다.')
    omitted = list(dict.fromkeys(row['label'] for row in replay['scenarios'] if row['model'] not in models))
    return dict(primary_horizon=h,groups=groups,quality=quality,omitted=omitted,other_daily=alternative['daily'])


def scope(row):
    name = row.get('plan','선택한 대응 조치')
    if 'release_profile' in row:
        name += ' · '+('시작일 전액' if row['release_profile']=='upfront' else '지정 지급')
    if 'calendar_profile' in row:
        name += ' · '+('기간 내 매일' if row['calendar_profile']=='open' else '지정 운영일')
    return name


def summarize(review):
    chosen=review['groups'][0]
    a,b=chosen['before']['events_served'],chosen['delayed']['events_served']
    label=f'{chosen["plan_label"]} · {chosen["label"]}'
    extra=' 전날 예보만 보유한 방법은 자료 시점 비교에서 제외했습니다.' if review['omitted'] else ''
    return (f'{label}에서 관측 기준 해당 {chosen["observed"]}일 중 전날 관측까지 쓰면 {a}일, '
            f'하루 지연 가정에서는 {b}일에 대응했습니다. '
            f'지연 시 새로 대응한 기준일 {chosen["gained"]}일, 놓친 기준일 {chosen["lost"]}일입니다.{extra}')


def report_rows(review):
    rows=[]
    for group in review['groups']:
        quality=review['quality'][group['model']]
        for h,key in (('1','before'),('2','delayed')):
            outcome=group[key]
            scores=quality[h]
            rows.append({'시행안':group['plan_label'],'예보':group['label'],'경보':forecast_decision.RESPONSE_RULES[group['rule']],
                '마지막 관측':'전날' if h=='1' else '이틀 전','기준일 대응':outcome['events_served'],
                '기준 밖 대응':outcome['non_events_served'],'집행액(원)':outcome['spent_krw'],
                '전체 평균절대오차':scores['overall']['mae'],'기준일 구간점수':scores['events']['interval_score'],
                '별도 CPU(ms)':scores['cpu_ms']})
    return rows
