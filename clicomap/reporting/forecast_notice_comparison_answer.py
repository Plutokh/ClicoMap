"""Read a forecast comparison and the separately simulated response overlap."""
from .forecast_paired_uncertainty import METRICS
from .forecast_episode_response import summarize as episode_summary


CLOCK = {1: '전날', 2: '이틀 전'}
LABEL = {key: label for key, label, _ in METRICS}
MEASURES = {'mae': '낮음', 'coverage': '높음', 'interval': '낮음',
            'underprediction': '낮음'}


def answer(report, scope):
    if scope.get('view') == 'episodes':
        labels = {row['model']: row['name'] for row in report['cases']}
        return f'후보 {report["case"]}번 · 같은 예산 {report["budget"]:,}원\n\n' + episode_summary(report['episodes'], labels)
    left, right = report['cases']
    a, b = left['name'], right['name']
    overlap = report['response_overlap']
    facts = (f'후보 {report["case"]}번 · 예산 {report["budget"]:,}원. '
             f'고농도일 {report["high"]}일 중 {a} {left["served"]}일, {b} {right["served"]}일에 모의 대응했습니다.')
    if overlap['first_only'] or overlap['second_only']:
        facts += (f' 둘 다 대응한 날은 {overlap["both"]}일입니다. '
                  f'{a}만 대응한 날은 {overlap["first_only"]}일, {b}만 대응한 날은 {overlap["second_only"]}일입니다.')
    if left['spending'] != right['spending']:
        cheaper = left if left['spending'] < right['spending'] else right
        facts += f' 모의 순집행액은 {cheaper["name"]} 쪽이 {abs(left["spending"] - right["spending"]):,}원 적었습니다.'
    if scope.get('view') == 'dates':
        return f'{facts} 조치별 판정이나 비용이 달라진 기록 {len(report["changed"])}건을 열었습니다.'

    horizon = scope.get('skill_horizon')
    if horizon is not None and horizon not in report['skill']:
        supported = ' · '.join(CLOCK[key] for key in report['skill'])
        return f'이 시행안이 사용한 예보는 {supported} 기준입니다. {facts}'
    high = scope.get('skill_high', False)
    metric = scope.get('skill_metric', 'mae')
    sample = '고농도일' if high else '전체 관측일'
    precision = '예보 범위 포함률' if metric == 'coverage' else LABEL[metric]
    points, leaders, ambiguous = [], [], []
    for key, entry in report['skill'].items():
        if horizon is not None and key != horizon:
            continue
        score = next(row for row in entry['scores'][high]['evidence']['rows'] if row['metric'] == metric)
        change = score['change']
        if change is None:
            continue
        if round(change, 2) == 0:
            points.append(f'{CLOCK[key]} 예보는 표시 자릿수에서 두 값이 같았습니다')
            continue
        direction = MEASURES[metric]
        first_leads = change > 0 if direction == '높음' else change < 0
        leader = 0 if first_leads else 1
        comparison = '높았습니다' if direction == '높음' else '낮았습니다'
        points.append(f'{CLOCK[key]}에는 {report["cases"][leader]["name"]} 쪽이 '
                      f'{abs(change):.2f}{score["unit"]} {comparison}')
        leaders.append(leader)
        bounds = score['range']
        if bounds is None or bounds[0] <= 0 <= bounds[1]:
            ambiguous.append(CLOCK[key])
    if not points:
        return f'{facts}\n\n{sample}의 {precision}을 비교할 관측이 없습니다.'
    verdict = f'{sample}의 {precision}을 보면, ' + '. '.join(points) + '.'
    if len(set(leaders)) == 2:
        verdict += ' 예보를 낸 시점에 따라 순서가 달랐습니다.'
    elif len(leaders) == len(points) and left['served'] != right['served']:
        more = int(right['served'] > left['served'])
        verdict += (' 해당 예보의 모의 대응일도 더 많았습니다.' if leaders[0] == more else
                    ' 모의 대응일은 다른 예보에서 더 많았습니다.')
    if ambiguous:
        verdict += '\n\n**주의사항** ' + '·'.join(ambiguous) + ' 예보의 차이는 이 자료에서 확실히 구분하기 어렵습니다.'
    return f'{facts}\n\n{verdict}'
