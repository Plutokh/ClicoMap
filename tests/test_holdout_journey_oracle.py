import pytest

from scripts.research.audit_holdout_journeys import scalar_scores,selected
from scripts.research.holdout_journey_cases import CASES


def test_independent_oracle_counts_ties_empty_sets_and_interval_penalty():
    rows=[dict(date='2026-01-01',observed=20,predicted=p,lower=15,upper=25) for p in (10,20,30)]
    m=scalar_scores(rows)
    assert m['mae']==pytest.approx(20/3)
    assert m['bias']==0 and m['under_rate']==m['over_rate']==pytest.approx(1/3)
    assert m['n']==3 and m['dates']==1 and m['coverage']==1 and m['interval_score']==10
    rows[0].update(observed=30)
    assert scalar_scores(rows)['interval_score']==pytest.approx(130/3)
    empty=scalar_scores([])
    assert empty['n']==0 and empty['coverage'] is None and empty['mae'] is None


def test_independent_threshold_and_transition_boundary():
    row=dict(observed=35.,previous=34.,training_p80=35.)
    base=dict(subset='absolute',threshold=35.,operator='ge')
    assert selected(row,base)
    assert not selected(row,dict(base,operator='gt'))
    assert selected(row,dict(base,subset='onset'))
    assert not selected(dict(row,previous=35.),dict(base,subset='onset'))
    assert selected(row,dict(base,subset='P80',operator='le'))


def test_registered_questions_are_distinct_and_include_safety_boundaries():
    assert len(CASES)==20 and sum(len(c['turns']) for c in CASES)==74
    assert len({c['id'] for c in CASES})==20
    assert any('의무 매칭' in t['text'] for c in CASES for t in c['turns'])
    assert any(t.get('expected',{}).get('profile') for c in CASES for t in c['turns'])
