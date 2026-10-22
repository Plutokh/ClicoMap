import hashlib
import json
from pathlib import Path

import pandas as pd

BUNDLE=Path(__file__).resolve().parents[1]/'data/road_expansion/2026-10-22'


def test_dated_derived_evidence_matches_receipt():
    audit=json.loads((BUNDLE/'audit.json').read_text(encoding='utf-8'))
    for name,expected in audit['outputs'].items():
        assert hashlib.sha256((BUNDLE/name).read_bytes()).hexdigest()==expected,name
    assert audit['ts']['provinces']==17
    assert audit['historical_district']['year']==2019
    assert not audit['historical_district']['current_year_ready']


def test_activity_grain_units_and_zeros_remain_distinct():
    d=pd.read_csv(BUNDLE/'regional_activity.csv',keep_default_na=False)
    assert not d.duplicated(['year','region','use','dimension','vehicle_type','category','size','unit']).any()
    assert set(d.unit)=={'km/vehicle/day','thousand_km/year'}
    assert set(d.dimension)=={'fuel','type_size'}
    assert d.source_zero.sum()==336
    assert d.loc[d.region!='ALL','region'].nunique()==17
    assert d.aggregate_row.any() and (~d.aggregate_row).any()


def test_gap_register_does_not_promote_reference_to_case_validation():
    d=pd.read_csv(BUNDLE/'gap_progress.csv')
    assert not d.id.duplicated().any()
    assert (d.previous_status=='missing').sum()==14
    assert (d.current_status=='partial_public_reference').sum()==2
    assert (d.current_status=='partial_reviewed_implementation').sum()==1
    assert (d.current_status=='still_missing').sum()==11
    assert (d.current_status=='assumption_candidate').sum()==2
