"""Tie each modeled notice decision to the archived signal and cash ledger."""
from .forecast_action_rule_replay import CUSTOM


_FIELD = {'point': 'predicted', 'upper': 'upper', 'lower': 'lower'}
_RECHECKED = {'cancelled', 'responded', 'service_release', 'service_budget', 'service_refund', 'service_release_refund'}


def match(comparison, ledger, recheck_frame=None):
    variant = comparison['variants'][CUSTOM]
    original = {row['date']: row for row in variant['daily']}
    revisions = {row.date.date().isoformat(): row for row in recheck_frame.itertuples(index=False)} if recheck_frame is not None else {}
    proof = {}
    for row in ledger:
        day, action = row['day'], row['action']
        source = original[day]
        as_of = source['action_observation_dates'][action]
        if as_of != row['as_of'] or source['observed_event'] != row['observed_high']:
            raise ValueError('날짜별 비교에 같은 관측일과 예보의 관측 시점이 필요합니다.')
        field = variant['rules'][action]
        revision = revisions.get(day) if row['status'] in _RECHECKED else None
        proof[day, action] = dict(observed=source['observed'], observed_high=row['observed_high'],
            field=field, trigger=comparison['action_triggers'][action], signal=source['action_forecasts'][action],
            initial_eligible=source['actions'][action] != 'rule',
            recheck=getattr(revision, _FIELD[field]) if revision is not None else None,
            recheck_as_of=revision.latest_observation_date if revision is not None else None, ledger=row)
    return proof


def append(evidence, proof, model):
    if evidence and evidence.keys() != proof.keys():
        raise ValueError('예보별 날짜와 조치가 일치해야 판정 근거를 비교할 수 있습니다.')
    for key, item in proof.items():
        common = {field: item[field] for field in ('observed', 'observed_high', 'field', 'trigger')}
        group = evidence.setdefault(key, {**common, 'models': []})
        if any(group[field] != value for field, value in common.items()):
            raise ValueError('예보별 실측값과 조치 기준을 확인해 주세요.')
        group['models'].append(dict(item, model=model))
