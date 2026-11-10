"""Compare two archived forecast methods under one fixed notice and budget."""
import csv
from io import StringIO

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS, RESPONSE_RULES

from .forecast_action_rule_replay import short_model
from .forecast_advance_commitment import STATUS
from .forecast_episode_response import build as episode_response, response_dates
from .forecast_notice_day_evidence import candidate_replays
from .forecast_notice_model_evidence import append, match
from .forecast_notice_weight_dates import FIELDS
from .forecast_paired_uncertainty import build as score_pair, validate_pair


def _skill(doc, pair, horizon, observations):
    rows = [row for row in doc['daily'] if row['model'] in pair and row['horizon'] == horizon]
    for model in pair:
        values = {(row['region'], row['date']): (row['observed'], row['event'])
                  for row in rows if row['model'] == model}
        if values != {(doc['region'], day): value for day, value in observations.items()}:
            raise ValueError('정확도 비교에는 시행안과 동일한 날짜·지역의 관측이 필요합니다.')
    archived = dict(doc, input_clock={'horizon': horizon}, focus={'measure': 'error'})
    timing = {row['model']: row['single_median_ms'] for row in doc.get('cost', {}).get('records', ())
              if row['horizon'] == horizon and row['model'] in pair}
    scores = {}
    for only_high in (False, True):
        sample = [dict(row, selected=not only_high or row['event']) for row in rows]
        count = sum(row['selected'] for row in sample) // len(pair)
        mae = {model: sum(abs(row['predicted'] - row['observed']) for row in sample
                          if row['model'] == model and row['selected']) / count for model in pair} if count else {}
        scores[only_high] = dict(evidence=score_pair(dict(archived, daily=sample), pair, all_metrics=True), mae=mae)
    return dict(scores=scores, timing=timing)


def build(doc, current, report, case, pair):
    pair = validate_pair(pair)
    observations = report.get('observations')
    if not observations or sum(high for _, high in observations.values()) != report['high']:
        raise ValueError('비교에 사용한 관측일과 고농도일 자료를 확인해 주세요.')
    clocks = current['notice_day_context']['action_clocks']
    horizons = set(clocks.values()) | ({1} if current['recheck'] else set())
    skill = {horizon: _skill(doc, pair, horizon, observations) for horizon in sorted(horizons)}
    groups, cases, responses = {}, [], {}
    for model, comparison, ledger, revisions in candidate_replays(doc, current, report, case, pair):
        proof = match(comparison, ledger['rows'], revisions.get(model))
        if proof.keys() != {(day, action) for day in observations for action in clocks}:
            raise ValueError('공지일 후보의 시행일과 조치 원장을 모두 확인할 수 없습니다.')
        if any((item['observed'], item['observed_high']) != observations[day]
               for (day, _), item in proof.items()):
            raise ValueError('후보의 시행 원장과 예보에 쓰인 관측값이 다릅니다.')
        served = response_dates(proof)
        high = {day for day in served if observations[day][1]}
        if len(high) != ledger['high']:
            raise ValueError('고농도일 대응 일수와 날짜별 조치 원장이 일치하지 않습니다.')
        responses[model] = served
        append(groups, proof, model)
        cases.append(dict(model=model, name=short_model(model), served=ledger['high'], ordinary=ledger['ordinary'],
                          spending=ledger['spent_krw'], credited=ledger['refunded_krw'],
                          pending=ledger['pending_refund_krw']))
    changed = [(key, group) for key, group in groups.items()
               if len({tuple(item['ledger'].get(field) for field in FIELDS) for item in group['models']}) > 1]
    changed.sort(key=lambda entry: (not entry[1]['observed_high'], entry[0]))
    first, second = ({day for day in responses[model] if observations[day][1]} for model in pair)
    overlap = dict(both=len(first & second), first_only=len(first - second), second_only=len(second - first),
                   neither=report['high'] - len(first | second))
    return dict(case=case['index'], dates=case['dates'], notices=report['notices'], budget=report['budget'], response_overlap=overlap,
                high=report['high'], cases=cases, changed=changed, skill=skill, clocks=clocks,
                episodes=episode_response(doc, observations, responses),
                recheck=current['recheck'])


def export(report, context):
    stream = StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(['검토 범위', '공지 후보', '총예산(원)', '시행일', '조치', '관측 농도(µg/m³)', '고농도일', '예보',
                     '예보 관측 시점(일 전)', '확정일', '마지막 사용 관측일', '경보 방식', '확정 예보값(µg/m³)',
                     '재확인 관측일', '재확인 예보값(µg/m³)', '판정', '확정 전 가용액(원)', '예약금(원)',
                     '순집행액(원)', '공지 취소일', '환급 예정일', '환급 예정액(원)', '기간 내 입금액(원)'])
    for (day, action), group in report['changed']:
        for case, item in zip(report['cases'], group['models'], strict=True):
            row = item['ledger']
            writer.writerow([context, report['case'], report['budget'], day, RESPONSE_ACTIONS[action], group['observed'],
                             int(group['observed_high']), case['name'], report['clocks'][action], row['decision_day'], row['as_of'],
                             RESPONSE_RULES[group['field']], item['signal'], item['recheck_as_of'], item['recheck'],
                             STATUS[row['status']], row.get('decision_available_krw'), row['hold_krw'], row['spent_krw'],
                             row.get('cancelled_on'), row.get('refund_credit_day'), row.get('refund_krw', 0),
                             row.get('refund_credited_krw', 0)])
    return stream.getvalue().encode('utf-8-sig')
