"""Compare selected effects and costs in a saved integrated policy assessment."""
import csv
from io import StringIO

from clicomap.scenarios.emission_inventory import SPECIES


COSTS = {'net': ('net_present_cost_million', '순현재비용'), 'gross': ('gross_cost_million', '총지출')}
STATUS = {'frontier': '절충 후보', 'dominated': '다른 대안이 우세', 'pending': '자료 확인 필요', 'excluded': '제약 미충족'}


def _dominates(a, b):
    return a != b and all(left >= right for left, right in zip(a, b, strict=True))


def build(doc, pollutants, basis, priority=None):
    if (not pollutants or len(set(pollutants)) != len(pollutants) or not set(pollutants) <= SPECIES.keys()
            or basis not in COSTS or priority is not None and priority not in (*pollutants, 'cost')):
        raise ValueError('비교할 배출물질과 비용 기준을 확인해 주세요.')
    cost_key, cost_label = COSTS[basis]
    evidence = {(row['candidate_id'], row['pollutant']): (row['basis'], row['source']) for row in doc['species_ledger']}
    rows, profiles = [], {}
    for candidate in doc['candidates']:
        if candidate['id'] == 'baseline':
            continue
        checks = {**candidate['target_status'], '총지출 예산': candidate['budget_status']}
        failures = [label for label, status in checks.items() if status == 'fail']
        unknown = [label + (' 목표' if label in SPECIES else '') for label, status in checks.items() if status == 'unknown']
        amounts = {item: candidate['reductions'][item] for item in pollutants}
        cost = candidate[cost_key]
        missing = [*unknown, *(item + ' 배출 감축량' for item, value in amounts.items() if value is None)]
        if cost is None:
            missing.append(cost_label)
        status = 'excluded' if failures else 'pending' if missing else 'frontier'
        index = len(rows) + 1
        rows.append(dict(index=index, name=candidate['name'], amounts=amounts, cost=cost, status=status,
                         issues=failures if failures else missing, evidence={item: evidence[candidate['id'], item] for item in pollutants},
                         better=[]))
        if status == 'frontier':
            profiles[index] = (*amounts.values(), -cost)
    frontier = [index for index, profile in profiles.items() if not any(_dominates(other, profile) for other in profiles.values())]
    for index, profile in profiles.items():
        better = [i for i in frontier if _dominates(profiles[i], profile)]
        if better:
            rows[index - 1].update(status='dominated', better=better)
    best = []
    if frontier and priority is not None:
        def target(index):
            row = rows[index - 1]
            return -row['cost'] if priority == 'cost' else row['amounts'][priority]

        frontier.sort(key=target, reverse=True)
        best = [index for index in frontier if target(index) == target(frontier[0])]
    return dict(rows=rows, frontier=frontier, best=best, pollutants=list(pollutants), cost_label=cost_label,
                pending=sum(row['status'] == 'pending' for row in rows), priority=priority)


def export(doc, report):
    stream = StringIO(newline='')
    writer = csv.writer(stream)
    request = doc['request']
    writer.writerow(['계산 기록', '지역', '가격 기준 연도', '후보', '판정', '대체 후보 번호', '자료·제약 확인', '물질',
                     '순감축량(t)', '배출 근거 구분', '배출 근거', '비용 기준', '비용(백만원)'])
    for row in report['rows']:
        for index, (pollutant, value) in enumerate(row['amounts'].items()):
            writer.writerow([doc['seal'], request['region_name'], request['price_year'], row['name'], STATUS[row['status']],
                             ' / '.join(map(str, row['better'])), ' / '.join(row['issues']), pollutant, value,
                             *row['evidence'][pollutant], report['cost_label'] if index == 0 else '',
                             row['cost'] if index == 0 else ''])
    return stream.getvalue().encode('utf-8-sig')
