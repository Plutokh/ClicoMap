"""Compare changing two timings separately and together under the same funding."""
import csv
from io import StringIO

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS

from .forecast_action_rule_replay import archived_clock_models, short_model
from .forecast_advance_commitment import STATUS
from .forecast_episode_response import build as episode_response, response_dates
from .forecast_notice_clock import _change, _compact, _meets, _proof, counterfactual
from .forecast_notice_day_evidence import candidate_replays, replay_case
from .forecast_notice_clock_day import collect


SCENARIOS = ('base', 'first', 'second', 'joint')


def labels(report):
    first, second = (RESPONSE_ACTIONS[action] for action in report['actions'])
    return dict(base='기존', first=f'{first}만', second=f'{second}만', joint='두 조치 함께')


def interaction(values):
    before, first, second, both = (values[key] for key in SCENARIOS)
    return {key: both[key] - first[key] - second[key] + before[key] for key in before}


def _changes(current, pair, mode):
    clocks = current['notice_day_context']['action_clocks']
    terms = current['terms']
    alternatives = {action: counterfactual(clocks, terms, action, mode) for action in pair}
    blocked = {action: value for action, value in alternatives.items() if 'prompt' in value}
    if blocked:
        notes = [f'{RESPONSE_ACTIONS[action]} · {value["prompt"]}' for action, value in blocked.items()]
        can_move_both = mode == 'commitment' and all(
            'prompt' not in counterfactual(clocks, terms, action, 'both') for action in pair)
        return dict(prompt=' '.join(notes), both=can_move_both)
    variants = {}
    for key, changed in zip(SCENARIOS[1:], ((pair[0],), (pair[1],), pair), strict=True):
        new_clock = {**clocks, **{action: alternatives[action]['clock_after'] for action in changed}}
        new_terms = {**terms, **{action: alternatives[action]['terms'][action] for action in changed}}
        variants[key] = new_clock, new_terms
    timings = {action: {key: value for key, value in alternative.items() if key not in ('clocks', 'terms')}
               for action, alternative in alternatives.items()}
    return dict(variants=variants, timings=timings)


def build(doc, current, report, case, selected, pair, mode, *, evidence_day=None):
    change = _changes(current, pair, mode)
    if 'prompt' in change:
        return change
    variants = change['variants']
    horizons = {clock for clocks, _ in variants.values() for clock in clocks.values()}
    if current['recheck']:
        horizons.add(1)
    eligible = set(archived_clock_models(doc, horizons))
    absent = [short_model(model) for model in selected if model not in eligible]
    if absent:
        return dict(prompt=f'{" · ".join(absent)}의 관측 시점 자료가 부족합니다. 비교할 예보를 다시 골라 주세요.',
                    options=tuple(row['model'] for row in case['forecasts'] if row['model'] in eligible))
    observations = report['observations']
    target = report['settings'].min_high, report['settings'].max_ordinary
    models, responses, runs = [], {}, {}
    baseline_runs = candidate_replays(doc, current, report, case, selected, evidence_day=evidence_day)
    for model, comparison, baseline, revisions in baseline_runs:
        ledgers = {'base': baseline}
        proof = {'base': _proof(comparison, baseline, revisions, observations, model)}
        runs[model] = dict(base=dict(comparison=comparison, ledger=baseline, terms=current['terms']))
        for scenario, (clocks, terms) in variants.items():
            other, ledger, revised = replay_case(doc, current, report, case, dict.fromkeys(clocks, model), clocks, terms,
                                                 evidence_day=evidence_day)
            if other['budget_request'] != comparison['budget_request'] or ledger['observed_high_days'] != report['high']:
                raise ValueError('두 조치 비교에는 같은 예산과 날짜별 관측이 필요합니다.')
            ledgers[scenario] = ledger
            runs[model][scenario] = dict(comparison=other, ledger=ledger, terms=terms)
            proof[scenario] = _proof(other, ledger, revised, observations, model)
        summary = {key: _compact(ledger) for key, ledger in ledgers.items()}
        responses.update({f'{model}:{key}': response_dates(values) for key, values in proof.items()})
        goals = {key: _meets(ledger, target) for key, ledger in ledgers.items()}
        changed = []
        for (day, action), first in proof['base'].items():
            records = {key: table[day, action] for key, table in proof.items()}
            if len({_change(row) for row in records.values()}) > 1:
                changed.append(dict(day=day, action=action, observed=first['observed'], high=first['observed_high'],
                                    scenarios=records))
        changed.sort(key=lambda row: (not row['high'], row['day'], row['action']))
        models.append(dict(model=model, name=short_model(model), scenarios=summary, goals=goals,
                           interaction=interaction(summary), changed=changed))
        if evidence_day:
            models[-1]['day_records'] = collect(proof, evidence_day)
    return dict(joint=True, actions=pair, mode=mode, case=case['index'], budget=report['budget'], models=models,
                timings=change['timings'], calculation_runs=runs, high=report['high'], has_target=any(value is not None for value in target),
                recheck=current['recheck'], evidence_day=evidence_day, episodes=episode_response(doc, observations, responses),
                day_observed=observations[evidence_day][0] if evidence_day else None)


def summarize(report):
    names = labels(report)
    lines = []
    for item in report['models']:
        values = item['scenarios']
        high = ' · '.join(f'{names[key]} {values[key]["high"]}일' for key in SCENARIOS)
        delta = item['interaction']
        line = f'{item["name"]} 기준 고농도일 모의 대응은 {high}입니다. 함께 바꾼 안의 순집행액은 {values["joint"]["spent_krw"]:,}원입니다.'
        if any(delta.values()):
            line += (f' 각각의 변화량을 더해 예상한 것과 비교하면, 함께 바꾼 결과는 '
                     f'고농도 대응 {delta["high"]:+d}일, 평상시 대응 {delta["ordinary"]:+d}일, '
                     f'순집행액 {delta["spent_krw"]:+,}원 차이가 납니다.')
        if report['has_target']:
            line += f' 함께 바꾼 안은 기존 목표를 {"충족합니다" if item["goals"]["joint"] else "충족하지 못합니다"}.'
        lines.append(line)
    return f'{report["case"]}번 후보 · 같은 예산 {report["budget"]:,}원\n\n' + '\n\n'.join(lines)


def export(report):
    buffer = StringIO(newline='')
    out = csv.writer(buffer)
    names = labels(report)
    out.writerow(['공지 후보', '총예산(원)', '예보', '범위', '시점 변경안', '고농도 대응일', '평상시 대응일', '목표 충족',
                  '시행일', '조치', '관측(µg/m³)', '확정일', '마지막 사용 관측', '예보(µg/m³)', '판정',
                  '예약금(원)', '순집행액(원)', '환급 예정액(원)', '환급 입금액(원)'])
    for model in report['models']:
        prefix = [report['case'], report['budget'], model['name']]
        for key in SCENARIOS:
            value = model['scenarios'][key]
            meets = int(model['goals'][key]) if report['has_target'] else ''
            out.writerow([*prefix, '요약', names[key], value['high'], value['ordinary'], meets, *(['']*8), value['spent_krw'], '', ''])
        delta = model['interaction']
        out.writerow([*prefix, '요약', '동시 적용과 개별 변화 합의 차이', delta['high'], delta['ordinary'], '', *(['']*8),
                      delta['spent_krw'], '', ''])
        for day in model['changed']:
            for key in SCENARIOS:
                record = day['scenarios'][key]
                row = record['ledger']
                out.writerow([*prefix, '일별', names[key], '', '', '', day['day'], RESPONSE_ACTIONS[day['action']], day['observed'],
                              row['decision_day'], row['as_of'], record['signal'], STATUS[row['status']], row['hold_krw'],
                              row['spent_krw'], row['refund_krw'], row.get('refund_credited_krw', 0)])
    return buffer.getvalue().encode('utf-8-sig')
