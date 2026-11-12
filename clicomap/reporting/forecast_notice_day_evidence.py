"""Reproduce the archived decisions of a fixed-budget notice candidate."""
from dataclasses import replace

from . import forecast_action_rule_replay as archived
from .forecast_advance_commitment import _funding_runner, _services
from .forecast_notice_funding_review import extend_request
from .forecast_notice_model_evidence import append, match
from .forecast_notice_weight_dates import compact
from .forecast_vote_replay import _saved_frames


def replay_case(doc, result, report, case, models, clocks, terms, *, evidence_day=None):
    options = result['notice_day_context']
    recheck = result['recheck']
    unique = tuple(dict.fromkeys(models.values()))
    horizons = sorted(set(clocks.values()) | ({1} if recheck else set()))
    notices = tuple(replace(notice, announced=value)
                    for notice, value in zip(report['notices'], case['dates'], strict=True))
    budget = report['budget']
    comparison = archived.review(doc, models=list(unique), required=1, rules=options['rules'], plan=options['plan'],
                                 action_models=models, action_clocks=clocks, archive_horizons=horizons)
    request = extend_request(comparison['budget_request'], result['amount'], budget)
    costs = {row['action']: row['daily_cost_krw'] for row in request['actions']}
    services = _services(doc, comparison, recheck=recheck)
    run = _funding_runner(request, services, terms, costs, result['changes'], notices, result.get('payout_moves', ()))
    ledger = run(budget, evidence_day=evidence_day)
    return comparison, ledger, _saved_frames(doc, unique, horizon=1) if recheck else {}


def candidate_replays(doc, result, report, case, pair=None, *, evidence_day=None):
    options = result['notice_day_context']
    clocks = options['action_clocks']
    forecasts = {row['model']: row for row in case['forecasts']}
    if pair is not None and not set(pair) <= forecasts.keys():
        raise ValueError('이 공지일 후보에서 계산된 예보를 선택해 주세요.')
    for model in forecasts if pair is None else pair:
        forecast = forecasts[model]
        models = dict.fromkeys(clocks, model) if model else options['action_models']
        comparison, ledger, revisions = replay_case(doc, result, report, case, models, clocks, result['terms'],
                                                   evidence_day=evidence_day)
        counts = ledger['high'], ledger['ordinary'], ledger['spent_krw']
        expected = report['high'] - forecast['missed'], forecast['ordinary'], forecast['spending']
        if (counts != expected or ledger['observed_high_days'] != report['high']
                or 'trace' in forecast and compact(ledger) != forecast['trace']):
            raise ValueError('선택한 후보의 일별 기록이 같은 예산의 비교 결과와 일치하지 않습니다.')
        yield model, comparison, ledger, revisions


def compare(doc, result, report, case, day, pair=None):
    clocks = result['notice_day_context']['action_clocks']
    evidence = {}
    for model, comparison, ledger, revisions in candidate_replays(doc, result, report, case, pair, evidence_day=day):
        models = comparison['variants'][archived.CUSTOM]['action_models']
        day_rows = [row for row in ledger['rows'] if row['day'] == day]
        if len(day_rows) != len(clocks):
            raise ValueError('선택한 날짜의 조치별 판단을 불러오지 못했습니다.')
        proof = {}
        for row in day_rows:
            source = models[row['action']]
            item = match(comparison, (row,), revisions.get(source))
            item[day, row['action']]['model_label'] = archived.short_model(source)
            proof.update(item)
        if any((row['observed'], row['observed_high']) != report['observations'][day] for row in proof.values()):
            raise ValueError('선택한 날짜의 관측 자료가 후보 비교에 사용한 자료와 다릅니다.')
        append(evidence, proof, model)
    return evidence
