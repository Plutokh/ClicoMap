"""Compare forecast skill and dispatch on one saved plan and trigger rule."""
import csv
from io import StringIO

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS, RESPONSE_RULES
from clicomap.planning.forecast_replay_changes import scenario_key
from clicomap.planning.regional_forecast_focus import METHODS

from .forecast_action_rule_replay import short_model
from .forecast_episode_response import build as episode_response
from .forecast_paired_uncertainty import build as differences, validate_pair


FORECAST_FIELD = {'point': 'predicted', 'upper': 'upper', 'lower': 'lower'}
STATUS = {'responded': '시행', 'rule': '발동 기준 미충족', 'calendar': '운영일 제외',
          'release': '지급 전 가용액 부족', 'budget': '가용 예산 부족', 'daily_limit': '발령일별 예산 한도 초과'}


def groups(replay, pair):
    first, second = validate_pair(pair)
    indexed = {}
    for row in replay['scenarios']:
        if row['model'] not in pair:
            continue
        key = scenario_key(row)
        if key in indexed:
            raise ValueError('같은 시행안·경보·예보의 기록이 중복됐습니다.')
        indexed[key] = row
    shared = []
    for (model, rule, plan), left in indexed.items():
        if model != first or (right := indexed.get((second, rule, plan))) is None:
            continue
        if any(left.get(field) != right.get(field) for field in ('release_profile', 'calendar_profile', 'plan')):
            raise ValueError('두 예보의 지급·운영 일정이 일치해야 합니다.')
        title = [left.get('plan', '저장된 시행안'), RESPONSE_RULES[rule]]
        if left.get('release_profile'):
            title.append('시작일 전액' if left['release_profile'] == 'upfront' else '지정 지급')
        if left.get('calendar_profile'):
            title.append('기간 내 매일' if left['calendar_profile'] == 'open' else '지정 운영일')
        shared.append(dict(title=' · '.join(title), rule=rule, plan=plan, alternatives=(left, right)))
    return shared


def _forecast_rows(doc, pair):
    horizon = doc['input_clock']['horizon']
    return [row for row in doc['daily'] if row['model'] in pair and row['horizon'] == horizon]


def _checked_days(doc, pair, group, archived):
    replay = doc['policy_replay']
    keys = [(name, group['rule'], group['plan']) for name in pair]
    ledgers = {key: {} for key in keys}
    for row in replay['daily']:
        if (key := scenario_key(row)) in ledgers:
            if row['date'] in ledgers[key]:
                raise ValueError('시행안의 일별 기록이 중복됐습니다.')
            ledgers[key][row['date']] = row
    a, b = (ledgers[key] for key in keys)
    if not a or a.keys() != b.keys():
        raise ValueError('두 예보의 모의 시행 기록에 같은 날짜가 필요합니다.')
    lookup = {(row['model'], row['date']): row for row in archived}
    if len(lookup) != len(archived) or any({day for model, day in lookup if model == name} != a.keys() for name in pair):
        raise ValueError('시행 기록과 같은 날짜의 보관 예보가 필요합니다.')
    used = FORECAST_FIELD[group['rule']]
    days = []
    for day in sorted(a):
        both = a[day], b[day]
        common = a[day]['observed'], a[day]['observed_event'], a[day]['latest_observation_date']
        for model, item in zip(pair, both, strict=True):
            forecast = lookup[model, day]
            actual = forecast['observed'], forecast['event'], forecast['latest_observation_date']
            if common != actual or (item['observed'], item['observed_event'], item['latest_observation_date']) != common:
                raise ValueError('시행 기록과 보관 예보의 관측·자료 시점이 일치하지 않습니다.')
            if forecast[used] != item['forecast']:
                raise ValueError('시행 판단에 적용한 예보 기준값이 보관 예보와 일치하지 않습니다.')
        days.append(dict(day=day, observed=common[0], high=common[1], latest=common[2], alternatives=both))
    return days


def _actions(row):
    return tuple(action for action, status in row.get('actions', {}).items() if status == 'responded')


def _changed(row):
    a, b = row['alternatives']
    return a['responded'] != b['responded'] or _actions(a) != _actions(b)


def cash_days(doc, pair, group):
    return _checked_days(doc, pair, group, _forecast_rows(doc, pair))


def build(doc, pair, index=0):
    replay = doc['policy_replay']
    available = groups(replay, pair)
    if type(index) is not int or not 0 <= index < len(available):
        raise ValueError('같은 시행안과 경보에서 계산한 예보 두 가지를 선택해 주세요.')
    group = available[index]
    archived = _forecast_rows(doc, pair)
    days = _checked_days(doc, pair, group, archived)
    budget = replay['request']['budget_krw']
    high = sum(row['high'] for row in days)
    timing = {item['model']: item['single_median_ms'] for item in doc['cost']['records']
              if item['horizon'] == doc['input_clock']['horizon']}
    cases, responses = [], {}
    for position, scenario in enumerate(group['alternatives']):
        method = scenario['model']
        responses[method] = {row['day'] for row in days if row['alternatives'][position]['responded']}
        served = sum(row['high'] and row['alternatives'][position]['responded'] for row in days)
        ordinary = sum(not row['high'] and row['alternatives'][position]['responded'] for row in days)
        spent = sum(row['alternatives'][position]['spent_krw'] for row in days)
        if ((len(days), high, served, ordinary, spent) != tuple(scenario[field] for field in
                ('days', 'observed_events', 'events_served', 'non_events_served', 'spent_krw')) or not 0 <= spent <= budget):
            raise ValueError('일별 시행 기록과 비교 일수 또는 예산이 일치하지 않습니다.')
        mae = sum(abs(row['predicted']-row['observed']) for row in archived if row['model'] == method) / len(days)
        cases.append(dict(model=method, name=short_model(method), served=served, ordinary=ordinary,
                          spending=spent, mae=mae, cpu_ms=timing.get(method)))
    changed = sorted((row for row in days if _changed(row)), key=lambda row: (not row['high'], row['day']))
    first_only, second_only = (
        sum(row['high'] and row['alternatives'][i]['responded'] and not row['alternatives'][1-i]['responded']
            for row in changed) for i in (0, 1))
    if first_only - second_only != cases[0]['served'] - cases[1]['served']:
        raise ValueError('달라진 날짜와 고농도 대응일 차이가 일치하지 않습니다.')
    evidence = differences(dict(doc, daily=[dict(row, selected=True) for row in archived], focus={'measure': 'error'}), pair)
    episodes = episode_response(doc, {row['day']: (row['observed'], row['high']) for row in days}, responses)
    return dict(group=group['title'], budget=budget, high=high, days=len(days), cases=cases, changed=changed, episodes=episodes,
                first_only=first_only, second_only=second_only, evidence=evidence)


def summary(report):
    a, b = report['cases']
    more, less = sorted((a, b), key=lambda row: -row['served'])
    lower, higher = sorted((a, b), key=lambda row: row['mae'])
    facts = (f'{report["group"]} · 총예산 {report["budget"]:,}원. 고농도 기준에 해당한 {report["high"]}일 중 '
             f'{a["name"]}은 {a["served"]}일, {b["name"]}은 {b["served"]}일에 모의 대응했습니다.')
    if more['served'] != less['served'] and lower['mae'] < higher['mae'] and lower['model'] != more['model']:
        facts += f' 평균오차는 {lower["name"]} 쪽이 작았고, 대응일은 {more["name"]} 쪽이 더 많았습니다.'
    return f'{facts} 결과에서 달라진 날짜와 당시 예보·가용액을 확인할 수 있습니다.'


def rows_for_dates(report):
    output = []
    for row in report['changed']:
        first, second = row['alternatives']
        cells = {}
        for index, record in enumerate((first, second)):
            label = '첫 방법' if index == 0 else '둘째 방법'
            actions = '·'.join(RESPONSE_ACTIONS[key] for key in _actions(record))
            cells[label] = actions or STATUS[record['reason']]
        output.append({'날짜': row['day'], '관측 농도': f'{row["observed"]:.1f}', **cells})
    return output


def export(report, context):
    stream = StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(['검토 범위', '같은 시행안', '총예산(원)', '날짜', '고농도 기준일', '관측 농도', '마지막 관측일',
                     '예보', '발동 기준 예보값', '시행 여부', '판정', '시행 조치', '당일 집행액(원)', '집행 전 가용액(원)'])
    for day in report['changed']:
        for case, row in zip(report['cases'], day['alternatives'], strict=True):
            before = row.get('available_krw', row['remaining_krw']) + row['spent_krw']
            writer.writerow([context, report['group'], report['budget'], day['day'], int(day['high']), day['observed'], day['latest'],
                             METHODS[case['model']], row['forecast'], int(row['responded']), STATUS[row['reason']],
                             '·'.join(RESPONSE_ACTIONS[key] for key in _actions(row)), row['spent_krw'], before])
    return stream.getvalue().encode('utf-8-sig')
