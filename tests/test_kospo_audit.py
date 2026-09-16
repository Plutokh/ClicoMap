import numpy as np
import pandas as pd
import pytest
from clicomap.pipeline.kospo_audit import COLUMNS, normalize, unit_coverage, annual_reported


def frame(rows):
    return pd.DataFrame(rows, columns=COLUMNS)


def test_measurement_semantics_preserve_raw_and_quarantine_conflicts():
    x=normalize(frame([['한국남부발전㈜신인천빛드림본부','3','2023-01',0,2,154]]),'hash')
    assert x.set_index('pollutant').loc['SOx','value_status']=='unmeasured_by_published_scope'
    assert x.set_index('pollutant').loc['total_dust','value_status']=='positive_conflicts_with_published_scope'
    assert x.reported_value_kg.sum()==156
    assert x.reviewed_value_kg.count()==1
    assert not x.policy_effect_eligible.any()


def test_all_zero_is_not_confirmed_outage():
    x=normalize(frame([['한국남부발전㈜하동빛드림본부','1','2020-01',0,0,0]]),'hash')
    assert x.value_status.eq('zero_cause_unconfirmed').all()
    assert x.reviewed_value_kg.isna().all()


def test_alphanumeric_and_auxiliary_labels_are_distinct():
    x=normalize(frame([['한국남부발전㈜삼척빛드림본부',u,'2020-01',1,2,3] for u in ['1A','1B']]+
                      [['한국남부발전㈜남제주빛드림본부(복합)',u,'2020-01',0,2,0] for u in ['1','11','2','21']]),'hash')
    assert x.reported_unit_key.nunique()==6
    assert x.physical_unit_id.isna().all()


def test_gap_is_within_span_not_before_first_record():
    x=normalize(frame([['한국남부발전㈜하동빛드림본부','1',m,1,2,3] for m in ['2020-02','2020-04']]),'hash')
    c,g=unit_coverage(x)
    assert g.month.tolist()==['2020-03']
    assert c.observed_months.iloc[0]==2
    assert c.within_span_months.iloc[0]==3


def test_annual_unresolved_zero_never_becomes_complete_sum():
    rows=[['한국남부발전㈜하동빛드림본부','1',f'2020-{m:02}',0 if m==1 else 1,2,3] for m in range(1,13)]
    a=annual_reported(normalize(frame(rows),'hash')).set_index('pollutant')
    assert a.loc['SOx','reported_sum_kg']==11
    assert np.isnan(a.loc['SOx','complete_reviewed_sum_kg'])
    assert a.loc['NOx','complete_reviewed_sum_kg']==24


@pytest.mark.parametrize('bad',[-1,float('inf'),float('nan')])
def test_invalid_value_fails(bad):
    with pytest.raises(ValueError):normalize(frame([['한국남부발전㈜하동빛드림본부','1','2020-01',bad,2,3]]),'hash')


def test_duplicate_fails():
    row=['한국남부발전㈜하동빛드림본부','1','2020-01',1,2,3]
    with pytest.raises(ValueError):normalize(frame([row,row]),'hash')


def test_month_does_not_accept_daily_or_invalid_labels():
    for month in ['2020-01-01','2020-13']:
        with pytest.raises(ValueError):normalize(frame([['한국남부발전㈜하동빛드림본부','1',month,1,2,3]]),'hash')
