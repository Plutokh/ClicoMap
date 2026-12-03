"""Change one action's information or booking date within a fixed notice candidate."""
import csv
from dataclasses import replace
from io import StringIO

from clicomap.planning.forecast_decision import RESPONSE_ACTIONS

from .forecast_action_rule_replay import CLOCK_LABELS, CUSTOM, archived_clock_models, short_model
from .forecast_advance_commitment import STATUS
from .forecast_episode_response import build as episode_response, response_dates, summarize as episode_summary
from .forecast_notice_day_evidence import candidate_replays, replay_case
from .forecast_notice_clock_day import collect, summarize as summarize_day
from .forecast_notice_model_evidence import match
from .forecast_notice_weight_dates import FIELDS


MODE_LABELS = {'observation': '예보의 관측 시점', 'commitment': '예약 확정일', 'both': '예보 관측과 예약 확정일'}


def counterfactual(clocks, terms, action, mode):
    clock, lead = clocks[action], terms[action].lead_days
    other_clock = 3-clock if mode == 'observation' else clock+int(mode == 'both')
    other_lead = lead+int(mode in ('commitment', 'both'))
    if other_clock > 2 or other_lead > 2:
        return dict(prompt='이 조치는 현재 기록에서 더 앞당길 수 없습니다. 전날·이틀 전 관측과 최대 이틀 전 확정까지 비교할 수 있습니다.')
    if other_clock < other_lead:
        prompt = (f'{CLOCK_LABELS[other_clock]} 예보는 시행 {other_lead}일 전 확정에 사용할 수 없습니다.')
        return dict(prompt=prompt, both=mode == 'commitment' and clock == 1)
    return dict(clocks={**clocks, action: other_clock},
                terms={**terms, action: replace(terms[action], lead_days=other_lead)},
                clock_before=clock, clock_after=other_clock, lead_before=lead, lead_after=other_lead)


def _proof(comparison, ledger, revisions, observations, model):
    variant = comparison['variants'][CUSTOM]
    original = {row['date']: (row['observed'], row['observed_event']) for row in variant['daily']}
    if original != observations or len(original) != len(variant['daily']):
        raise ValueError('시점 비교에는 두 시행안에 동일한 날짜별 관측이 필요합니다.')
    proof = match(comparison, ledger['rows'], revisions.get(model))
    if proof.keys() != {(day, action) for day in observations for action in comparison['actions']}:
        raise ValueError('시점 비교에서 두 시행안의 날짜별 조치 기록이 일치하지 않습니다.')
    return proof


def _change(row):
    ledger = row['ledger']
    return tuple(ledger.get(field) for field in FIELDS)


def _compact(ledger):
    return {key: ledger[key] for key in ('high', 'ordinary', 'spent_krw')}


def _meets(ledger, target):
    low, high = target
    return ((low is None or ledger['high'] >= low) and (high is None or ledger['ordinary'] <= high))


def build(doc, current, report, case, selected, action, mode, *, evidence_day=None):
    options = current['notice_day_context']
    change = counterfactual(options['action_clocks'], current['terms'], action, mode)
    if 'prompt' in change:
        return change
    horizons = set(change['clocks'].values()) | ({1} if current['recheck'] else set())
    eligible = set(archived_clock_models(doc, horizons))
    absent = [short_model(model) for model in selected if model not in eligible]
    if absent:
        return dict(prompt=f'{" · ".join(absent)}의 새 관측 시점 자료가 부족합니다. 비교할 예보를 다시 골라 주세요.',
                    options=tuple(row['model'] for row in case['forecasts'] if row['model'] in eligible))
    observations = report['observations']
    target = report['settings'].min_high, report['settings'].max_ordinary
    cases, changed, responses, runs = [], [], {}, {}
    baseline = candidate_replays(doc, current, report, case, selected, evidence_day=evidence_day)
    for model, before, base, revisions in baseline:
        after, alt, alt_revisions = replay_case(doc, current, report, case, dict.fromkeys(change['clocks'], model),
                                                change['clocks'], change['terms'], evidence_day=evidence_day)
        if before['budget_request'] != after['budget_request'] or alt['observed_high_days'] != report['high']:
            raise ValueError('두 시행안의 예산과 평가 기준이 일치하지 않습니다.')
        a = _proof(before, base, revisions, observations, model)
        b = _proof(after, alt, alt_revisions, observations, model)
        runs[model] = dict(before=dict(comparison=before, ledger=base, terms=current['terms']),
                           after=dict(comparison=after, ledger=alt, terms=change['terms']))
        responses[f'{model}:before'], responses[f'{model}:after'] = response_dates(a), response_dates(b)
        new_high = {day for day in responses[f'{model}:after'] if observations[day][1]}
        old_high = {day for day in responses[f'{model}:before'] if observations[day][1]}
        cases.append(dict(model=model, name=short_model(model), before=_compact(base), after=_compact(alt),
                          gained=len(new_high-old_high), lost=len(old_high-new_high),
                          meets_before=_meets(base,target), meets_after=_meets(alt,target)))
        if evidence_day:
            cases[-1]['day_records'] = collect(dict(before=a, after=b), evidence_day)
        for key, item in a.items():
            other = b[key]
            if _change(item) != _change(other):
                changed.append(dict(day=key[0], action=key[1], model=short_model(model), observed=item['observed'],
                                    high=item['observed_high'], before=item, after=other))
    changed.sort(key=lambda item: (not item['high'], item['day'], item['action'], item['model']))
    return dict(case=case['index'], budget=report['budget'], high=report['high'], action=action, mode=mode, models=cases,
                changed=changed, calculation_runs=runs, recheck=current['recheck'], has_target=any(value is not None for value in target),
                episodes=episode_response(doc, observations, responses),
                evidence_day=evidence_day, day_observed=observations[evidence_day][0] if evidence_day else None,
                **{key: value for key, value in change.items() if key not in ('clocks', 'terms')})


def describe(report):
    before = f'{CLOCK_LABELS[report["clock_before"]]} · 시행 {report["lead_before"]}일 전 확정'
    after = f'{CLOCK_LABELS[report["clock_after"]]} · 시행 {report["lead_after"]}일 전 확정'
    return before, after


def episode_labels(report, selected=None):
    if report.get('joint'):
        from .forecast_notice_joint_clock import labels

        variants = labels(report)
    else:
        variants = dict(before='기존안', after='시점 변경안')
    return {f'{model["model"]}:{key}': f'{model["name"]} · {label}'
            for model in report['models'] if selected is None or model['model'] == selected
            for key, label in variants.items()}


def summarize(report):
    if 'prompt' in report:
        return report['prompt']
    if report.get('evidence_day'):
        return summarize_day(report)
    if report.get('episode_view'):
        return (f'후보 {report["case"]}번 · 같은 예산 {report["budget"]:,}원\n\n'
                + episode_summary(report['episodes'], episode_labels(report)))
    if report.get('joint'):
        from .forecast_notice_joint_clock import summarize as summarize_joint

        return summarize_joint(report)
    before, after = describe(report)
    title = f'{report["case"]}번 후보 · {RESPONSE_ACTIONS[report["action"]]} · 같은 예산 {report["budget"]:,}원'
    rows = []
    for model in report['models']:
        a, b = model['before'], model['after']
        detail = (f'{model["name"]} 기준 고농도일 {a["high"]}→{b["high"]}일, 평상시 {a["ordinary"]}→{b["ordinary"]}일에 모의 대응했습니다. '
                  f'순집행액은 {a["spent_krw"]:,}원에서 {b["spent_krw"]:,}원으로 바뀌었습니다.')
        if model['gained'] and model['lost']:
            detail += f' 새로 대응한 고농도일은 {model["gained"]}일, 빠진 날은 {model["lost"]}일입니다.'
        if report['has_target']:
            detail += f' 변경 후 기존 대응 목표를 {"충족합니다" if model["meets_after"] else "충족하지 못합니다"}.'
        rows.append(detail)
    return f'{title}\n\n{before} → {after}\n\n' + '\n\n'.join(rows)


def export(report):
    text = StringIO(newline='')
    writer = csv.writer(text)
    writer.writerow(['공지 후보', '총예산(원)', '시행일', '변경 대상', '판정 조치', '예보', '관측(µg/m³)',
                     '고농도일', '조건', '확정일', '마지막 사용 관측', '예보 신호(µg/m³)', '판정', '예약금(원)',
                     '순집행액(원)', '환급 예정액(원)', '환급 입금액(원)'])
    for item in report['changed']:
        for side, label in (('before', '기존'), ('after', '비교')):
            row = item[side]['ledger']
            writer.writerow([report['case'], report['budget'], item['day'], RESPONSE_ACTIONS[report['action']],
                             RESPONSE_ACTIONS[item['action']], item['model'], item['observed'], int(item['high']), label,
                             row['decision_day'], row['as_of'], item[side]['signal'], STATUS[row['status']],
                             row['hold_krw'], row['spent_krw'], row['refund_krw'], row.get('refund_credited_krw', 0)])
    return text.getvalue().encode('utf-8-sig')
