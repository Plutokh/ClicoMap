"""Compare archived forecasts with one unchanged set of policy assumptions."""
from clicomap.planning.forecast_decision import flags, label as decision_label, score as alert_score
from clicomap.planning.regional_forecast_focus import METHODS

from . import forecast_action_rule_replay as archived
from .forecast_advance_commitment import ADVANCE, EARLY_PAYMENT, compare, explain_notice_edge
from .forecast_notice_review import DATED, EARLY, REGULAR
from . import forecast_notice_model_evidence as notice_evidence
from .forecast_notice_search import across_models
from .forecast_review import score
from .forecast_vote_replay import _saved_frames


def _identity(frame):
    return tuple(frame[['date', 'observed', 'latest_observation_date']].itertuples(index=False, name=None))


def _policy(row):
    evidence = {key: row[key] for key in ('high', 'ordinary', 'spent_krw')}
    if 'intervals' in row:
        evidence['minimum'] = row['intervals'][0][0] if row['intervals'] else None
    return evidence


def _budget_forecast_evidence(doc, frames, models, timings):
    """Score the exact shared archive used to test the budget scenarios."""
    decision = doc['decision']
    rows = []
    for horizon, matching in frames.items():
        for model in models:
            frame = matching[model]
            high, _, _ = flags(frame, decision)
            overall, event = score(frame, frame.date.notna()), score(frame, high)
            alert = alert_score(frame, decision)
            rows.append(dict(model=model, horizon=horizon, n=overall['n'], mae=overall['mae'], width=overall['width'],
                             interval_score=overall['interval_score'], event_n=event['n'], event_hits=event['hits'],
                             event_under_rate=event['under_rate'], misses=alert['fn'], false_alarms=alert['fp'],
                             cpu_ms=timings.get((model, horizon))))
    return dict(rows=rows, horizons=tuple(frames), threshold=decision_label(decision), rule=decision['rule'],
                window=(doc['start'], doc['end']), timing_scope=doc.get('cost', {}).get('scope'))


def _aligned_archives(doc, base, current):
    horizons = sorted(set(base['action_clocks'].values()) | ({1} if current['recheck'] else set()))
    models = archived.archived_clock_models(doc, horizons)
    if len(models) < 2:
        raise ValueError('같은 기간에 필요한 관측 시점의 자료가 보관된 예보가 두 개 이상 필요합니다.')
    frames = {horizon: _saved_frames(doc, models, horizon=horizon) for horizon in horizons}
    observed = tuple((row['date'], row['observed']) for row in base['variants'][archived.CUSTOM]['daily'])
    for matching in frames.values():
        reference = _identity(matching[models[0]])
        if (any(_identity(frame) != reference for frame in matching.values())
                or tuple((day.date().isoformat(), concentration) for day, concentration, _ in reference) != observed):
            raise ValueError('예보마다 평가 날짜·관측값·관측 시점이 일치해야 비교할 수 있습니다.')
    return models, frames, observed


def forecast_evidence(doc, base, current):
    models, frames, _ = _aligned_archives(doc, base, current)
    return _budget_forecast_evidence(doc, frames, models, archived._timings(doc))


def build(doc, base, current, *, pause_reference=None, notice_search=None, notice_budget=None, notice_edge=None, notice_case_amount=None, keep_notice_trace=False):
    models, frames, observed = _aligned_archives(doc, base, current)
    horizons = list(frames)
    moves = [{key: row[key] for key in ('source', 'target', 'account')} for row in current.get('payout_moves', ())]
    notices = current.get('notice_review', {}).get('notices', ())
    after_key = EARLY_PAYMENT if moves else ADVANCE
    timings = archived._timings(doc)
    rows = []
    evidence = {}
    search_reports = {}
    effective_models = {}
    implementation_records = {}
    for model in models:
        if set(base['action_models'].values()) == {model}:
            effective = base
            replayed = current
        else:
            effective = archived.review(doc, models=[model], required=1, rules=base['variants'][archived.CUSTOM]['rules'],
                                          plan=base['plan_id'], action_models=dict.fromkeys(base['actions'], model),
                                          action_clocks=base['action_clocks'], archive_horizons=horizons)
            replayed = compare(doc, effective, current['terms'], recheck=current['recheck'], amount=current['amount'],
                               target=current['target'] if notice_search is None else None,
                               max_ordinary=current['max_ordinary'] if notice_search is None else None, changes=current['changes'],
                               payout_moves=moves, pause_reference=pause_reference, notice=notices, notice_search=notice_search,
                               notice_budget=notice_budget, notice_case_amount=notice_case_amount,
                               keep_notice_trace=keep_notice_trace)
        if notice_search is not None:
            search_reports[model] = replayed['notice_search']
            effective_models[model] = effective
            continue
        implementation_records[model] = dict(base=effective, report={
            key: value for key, value in replayed.items() if key != 'model_review'})
        metrics = {}
        for horizon in horizons:
            frame = frames[horizon][model]
            high, _, _ = flags(frame, doc['decision'], 'point')
            metrics[horizon] = dict(score(frame, high), cpu_ms=timings.get((model, horizon)))
        extra = {}
        if notices:
            comparison = replayed['notice_review']
            revision = frames[1][model] if current['recheck'] else None
            proof = notice_evidence.match(effective, comparison['dated_rows'], revision)
            notice_evidence.append(evidence, proof, model)
            before, after = (comparison['stats'][method] for method in (EARLY, DATED))
            extra = dict(regular=comparison['stats'][REGULAR],
                         cancellation={key: comparison[key] for key in ('cancelled', 'retained', 'credited', 'pending')})
        elif pause_reference is not None:
            before, after = (replayed['pause_review'][side] for side in ('before', 'after'))
        else:
            before, after = (_policy(replayed['methods'][key]) for key in (ADVANCE, after_key))
        rows.append(dict(model=model, label=archived.short_model(model), before=before, after=after, metrics=metrics, **extra))
    omitted = [archived.short_model(model) for model in METHODS if model not in models
               and any(row['model'] == model and row['region'] == doc['region'] for row in doc['daily'])]
    if notice_search is not None:
        report = across_models(search_reports, omitted)
        report['model_inputs'] = effective_models
        if notice_budget is not None:
            report['forecast_evidence'] = _budget_forecast_evidence(doc, frames, models, timings)
        if notice_edge is not None:
            report['budget_edge'] = explain_notice_edge(doc, effective_models, current, report, notice_edge)
        return report
    return dict(rows=rows, horizons=horizons, omitted=omitted, payout_changed=bool(moves), pause_changed=pause_reference is not None,
                notices=notices, date_evidence=evidence, amount=current['amount'],
                event_days=current['methods'][ADVANCE]['observed_high_days'], target=current['target'],
                max_ordinary=current['max_ordinary'], archive_days=len(observed), implementation_records=implementation_records)
