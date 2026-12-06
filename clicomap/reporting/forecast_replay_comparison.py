"""Paired forecast evidence and response outcomes for one operating scenario."""
from clicomap.planning.forecast_decision import RESPONSE_RULES


CRITERIA = ('관측 기준일 대응은 많을수록, 기준 밖 대응·가정 집행액·기준일 구간점수·1건 CPU 추론시간은 작을수록 비교합니다. '
            '다섯 값이 모두 있는 방법끼리 비교하며 지표별 가중치는 두지 않습니다.')
INTERVAL_SCOPE = ('관측 기준일은 실제 관측이 질문의 농도 조건에 해당한 날입니다. '
                  '구간점수는 예측범위의 폭과 범위를 벗어난 정도를 함께 반영하며 낮을수록 좋습니다.')
TIMING_SCOPE = '별도 CPU 측정값입니다. 준비된 입력의 추론시간과 정책 집행비는 별도 항목입니다.'
HEADINGS = {'decision':'한눈에','accuracy':'오차·범위','runtime':'계산시간'}
STANDINGS = {'front':'지표마다 강점이 다름','dominated':'다른 방법이 다섯 기준에서 같거나 우세',
             'incomplete':'근거 일부 미확보','unpaired':'완전한 비교쌍 부족'}


def _scope(row,action_name):
    label = row.get('plan',action_name)
    if 'calendar_profile' in row:
        label += ' · '+('기간 내 매일' if row['calendar_profile']=='open' else '지정 운영일')
    if 'release_profile' in row:
        label += ' · '+('시작일 전액' if row['release_profile']=='upfront' else '지정 지급')
    return label+' · '+RESPONSE_RULES[row['rule']]


def _rank(cases,methods):
    vectors = {}
    for row in cases:
        method = methods[row['model']]
        interval = method['event_score']['interval_score']
        timing = method['timing']
        if interval is not None and timing is not None:
            vectors[row['model']] = (-row['served'],row['other_days'],row['spent_krw'],interval,timing['single_median_ms'])
    for row in cases:
        value = vectors.get(row['model'])
        if value is None:
            row['standing'] = 'incomplete'
        elif len(vectors)<2:
            row['standing'] = 'unpaired'
        else:
            dominated = any(other!=value and all(a<=b for a,b in zip(other,value,strict=True)) for other in vectors.values())
            row['standing'] = 'dominated' if dominated else 'front'


def build_comparison(replay, *, horizon, all_scores, event_scores, cost, action_name, view):
    """Group by identical plan and trigger rule, with one score set per method."""
    times = {record['model']:{key:record[key] for key in ('single_median_ms','single_p95_ms','batch_median_ms','batch_size')}
             for record in cost['records'] if record['horizon']==horizon}
    methods = {}
    groups = {}
    for row in replay['scenarios']:
        model = row['model']
        if model not in methods:
            score = event_scores[model]
            if (row['days'],row['observed_events'])!=(all_scores[model]['n'],score['n']):
                raise ValueError('운영 결과와 예보 점수를 계산한 날짜가 서로 다릅니다.')
            methods[model] = dict(label=row['label'],all_score=all_scores[model],event_score=score,timing=times.get(model))
        key = (row.get('plan_id'),row['rule'])
        if key not in groups:
            groups[key] = dict(plan_id=key[0],rule=key[1],scope=_scope(row,action_name),observed_days=row['days'],
                               event_days=row['observed_events'],cases=[])
        group=groups[key]
        if (group['observed_days'],group['event_days'])!=(row['days'],row['observed_events']):
            raise ValueError('같은 운영안을 비교한 예보들의 관측 날짜가 서로 다릅니다.')
        group['cases'].append(dict(model=model,served=row['events_served'],other_days=row['non_events_served'],
                                   spent_krw=row['spent_krw']))
    for group in groups.values():
        if len(methods)<2 or len(group['cases'])!=len(methods) or {row['model'] for row in group['cases']}!=set(methods):
            raise ValueError('같은 운영안과 경보에 대해 두 가지 이상의 공통 예보를 선택해 주세요.')
        _rank(group['cases'],methods)
    return dict(horizon=horizon,view=view,methods=methods,groups=list(groups.values()))


def summary_note(comparison):
    methods=comparison['methods']
    main=comparison['groups'][0]
    if comparison['view']=='runtime':
        times={info['label']:info['timing']['single_median_ms'] for info in methods.values() if info['timing']}
        if not times:
            return '이 자료 시점에서 선택한 예보의 CPU 추론시간은 미측정입니다.'
        best=min(times.values())
        leaders=', '.join(label for label,value in times.items() if value==best)
        return f'별도 CPU 측정에서 1건 중앙 추론시간은 {leaders}이 가장 짧았습니다 ({best:.3g}ms).'
    if comparison['view']=='accuracy':
        errors={info['label']:info['all_score']['mae'] for info in methods.values()}
        best=min(errors.values())
        leaders=', '.join(label for label,value in errors.items() if value==best)
        return f'전체 {main["observed_days"]}일의 평균절대오차는 {leaders}이 가장 작았습니다 ({best:.2f}µg/m³).'
    if main['event_days']==0:
        return '관측 기준에 해당한 날이 0일입니다. 전체 날짜의 예측 오차와 별도 CPU 추론시간을 비교할 수 있습니다.'
    best=max(row['served'] for row in main['cases'])
    if best==0:
        return f'관측 기준에 해당한 {main["event_days"]}일 가운데 모든 예보의 대응은 0일이었습니다.'
    leaders=', '.join(methods[row['model']]['label'] for row in main['cases'] if row['served']==best)
    return f'관측 기준에 해당한 {main["event_days"]}일 중 최다 대응은 {leaders} ({best}일)였습니다.'


def _number(value, precision=2):
    return '해당일 없음' if value is None else f'{value:,.{precision}f}'


def _coverage(score):
    return f"{score['hits']}/{score['n']} ({score['coverage']:.1%})" if score['n'] else '해당일 없음'


def comparison_rows(comparison, group, view):
    rows=[]
    for case in group['cases']:
        info=comparison['methods'][case['model']]
        event=info['event_score']; timing=info['timing']
        row={'예보 방법':info['label']}
        if view=='decision':
            row.update({'기준일 대응':f"{case['served']}/{group['event_days']}", '기준 밖 대응일':case['other_days'],
                        '가정 집행액(원)':case['spent_krw'], '기준일 구간점수':_number(event['interval_score']),
                        '1건 추론(ms)':_number(timing['single_median_ms'],3) if timing else '미측정',
                        '비교 상태':STANDINGS[case['standing']]})
        elif view=='accuracy':
            row.update({'전체 평균절대오차':_number(info['all_score']['mae']),
                        '전체 범위 포함':_coverage(info['all_score']), '기준일 평균절대오차':_number(event['mae']),
                        '기준일 포함':_coverage(event),
                        '기준일 평균 폭':_number(event['width']),'기준일 구간점수':_number(event['interval_score'])})
        else:
            row.update({'1건 중앙값(ms)':_number(timing['single_median_ms'],3) if timing else '미측정',
                        '1건 상위 5% 경계(ms)':_number(timing['single_p95_ms'],3) if timing else '미측정',
                        '24건 묶음 중앙값(ms)':_number(timing['batch_median_ms'],3) if timing else '미측정'})
        rows.append(row)
    return rows
