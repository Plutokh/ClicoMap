"""Public-source normalization must not invent clean labels from missing data."""
from copy import deepcopy
import pytest
import pandas as pd
from scripts.research.collect_seoul_daily_holdout import normalize, compare_overlap


def source():
    return {'list': [dict(msradm='서울시 평균'),
        dict(msradm='111261', msrstename='강남구', msrdate='2026-02-28',
            **{'day'+str(d): 0 if d == 1 else None if d == 2 else -999 if d == 3 else 12 for d in range(1, 29)})]}


def test_daily_calendar_zero_missing_and_negative_are_preserved_separately():
    rows = normalize(source(), 2026, 2, {'111261': '11680'})
    assert len(rows) == 28 and rows[-1]['date'] == '2026-02-28'
    assert rows[0]['pm25'] == 0 and rows[0]['quality'] == 'provisional_numeric'
    assert rows[1]['pm25'] is None and rows[1]['quality'] == 'source_missing'
    assert rows[2]['pm25'] is None and rows[2]['quality'] == 'source_negative'
    assert not any(r['final_confirmed'] for r in rows)
    data = source(); data['list'][1].pop('day5')
    omitted = normalize(data, 2026, 2, {'111261': '11680'})[4]
    assert omitted['pm25'] is None and omitted['quality'] == 'source_field_omitted'


@pytest.mark.parametrize('change', ['month', 'unknown', 'duplicate', 'missing_station', 'missing_mean', 'bad_value'])
def test_changed_source_shape_is_not_silently_accepted(change):
    data = deepcopy(source()); row = data['list'][1]
    if change == 'month': row['msrdate'] = '2026-03-31'
    if change == 'unknown': row['msradm'] = '111262'
    if change == 'duplicate': data['list'].append(deepcopy(row))
    if change == 'missing_station': data['list'].pop()
    if change == 'missing_mean': data['list'].pop(0)
    if change == 'bad_value': row['day4'] = True
    with pytest.raises(ValueError): normalize(data, 2026, 2, {'111261': '11680'})


def test_source_agreement_does_not_fill_missing_labels_or_include_fresh_months():
    provisional = pd.DataFrame(dict(sgg_code=['11680']*4, date=['2026-01-01','2026-01-02','2026-01-03','2026-05-01'], pm25=[12.,None,0.,999.]))
    confirmed = pd.DataFrame(dict(sgg_code=['11680']*4, date=provisional.date, pm25=[12.25,20.,None,1.]))
    stats, pairs = compare_overlap(provisional, confirmed)
    assert stats['paired'] == 1 and stats['mae'] == .25
    assert stats['source_missing'] == stats['confirmed_missing'] == 1
    assert stats['fresh_period_records'] == stats['fresh_period_observed'] == 1
    assert len(pairs) == 3 and pairs.pm25_seoul.isna().sum() == 1
