"""Historical episode evidence from observations and an existing dispatch ledger."""
import csv
from datetime import date, timedelta
from io import StringIO


DAY = timedelta(days=1)
MEASURES = {'first': '첫날 대응', 'within_two': '이틀 안 대응', 'continued': '지속일 대응'}
STATES = {'first': '시작일', 'continued': '지속일', 'unknown': '전날 관측 미확인'}


def response_dates(proof):
    return {day for (day, _), item in proof.items() if item['ledger']['status'] == 'responded'}


def build(doc, observations, responded):
    if doc.get('decision', {}).get('operator') in ('lt', 'le'):
        return dict(issue='현재 비교는 농도 미만·이하를 기준으로 삼고 있습니다. 고농도 흐름은 초과·이상 기준으로 확인해 주세요.')
    archived = {}
    for row in doc['daily']:
        day = row['date']
        onset = row.get('onset')
        if row['region'] != doc['region'] or day not in observations or onset is None:
            continue
        if (row['observed'], row['event']) != observations[day] or archived.setdefault(day, onset) != onset:
            return dict(issue='저장된 예보와 시행 원장의 시작일 근거가 일치하지 않습니다.')
    observed = {date.fromisoformat(day): (value, event, archived.get(day))
                for day, (value, event) in observations.items()}
    served = {key: {date.fromisoformat(day) for day in days} for key, days in responded.items()}
    totals = dict.fromkeys(MEASURES, 0)
    cases = {key: dict.fromkeys(MEASURES, 0) for key in served}
    unknown, rows = 0, []
    for day, (value, event, onset) in sorted(observed.items()):
        previous = observed.get(day-DAY)
        known = not previous[1] if previous is not None else None
        if onset is not None and ((onset and not event) or (event and known is not None and onset != known)):
            return dict(issue='저장된 시작일 판정과 전날 관측 기준이 일치하지 않습니다.')
        if not event:
            continue
        start = known if onset is None else onset
        state = 'first' if start is True else 'continued' if start is False else 'unknown'
        tomorrow = day+DAY
        after = observed.get(tomorrow) if start else None
        if state == 'unknown':
            unknown += 1
        else:
            totals[state] += 1
        if after is not None:
            totals['within_two'] += 1
        arms = {}
        for key, days in served.items():
            here = day in days
            next_hit = after is not None and after[1] and tomorrow in days
            if state != 'unknown':
                cases[key][state] += here
            within = (here or next_hit) if after is not None else None
            if within:
                cases[key]['within_two'] += 1
            arms[key] = dict(served=here, within=within, next_hit=bool(next_hit))
        rows.append(dict(day=day.isoformat(), state=state, observed=value, arms=arms,
                         next_day=tomorrow.isoformat() if after is not None else None,
                         next_observed=after[0] if after is not None else None,
                         next_high=after[1] if after is not None else None))
    return dict(totals=totals, cases=cases, rows=rows, unknown=unknown)


def note(result):
    text = '모의 대응 / 관측 건수 순입니다. 이틀 안 대응은 시작일 또는 고농도가 이어진 다음 날에 한 번이라도 시행한 경우입니다.'
    omitted = result['totals']['first']-result['totals']['within_two']
    if omitted:
        text += f' 다음 날 기록이 없는 시작 {omitted}건은 이틀 안 집계에서 뺐습니다.'
    if result['unknown']:
        text += f' 전날 관측을 확인할 수 없는 고농도일 {result["unknown"]}일은 시작·지속 집계에서 뺐습니다.'
    return text


def summarize(result, labels):
    if 'issue' in result:
        return result['issue']
    totals = result['totals']
    text = f'관측에서 시작 {totals["first"]}건과 지속 {totals["continued"]}일을 확인했습니다.'
    lines = []
    for key, label in labels.items():
        counts = result['cases'][key]
        stats = ', '.join(f'{name} {counts[metric]}/{totals[metric]}{"일" if metric=="continued" else "건"}'
                          for metric, name in MEASURES.items() if totals[metric])
        if stats:
            lines.append(f'- {label} · {stats}')
    if lines:
        text += '\n\n' + '\n'.join(lines)
    return f'{text}\n\n{note(result)}'


def export(result, labels, context, budget):
    buffer = StringIO(newline='')
    writer = csv.writer(buffer)
    writer.writerow(['검토 범위', '총예산(원)', '예보·변경안', '날짜', '관측 분류', '관측(µg/m³)', '당일 시행',
                     '다음 날짜', '다음 날 관측(µg/m³)', '다음 날 고농도', '다음 고농도일 시행', '이틀 안 대응'])
    for row in result['rows']:
        for key, name in labels.items():
            values = row['arms'][key]
            writer.writerow([context, budget, name, row['day'], STATES[row['state']], row['observed'], int(values['served']),
                             row['next_day'], row['next_observed'],
                             '' if row['next_high'] is None else int(row['next_high']),
                             '' if row['next_high'] is not True else int(values['next_hit']),
                             '' if values['within'] is None else int(values['within'])])
    return buffer.getvalue().encode('utf-8-sig')
