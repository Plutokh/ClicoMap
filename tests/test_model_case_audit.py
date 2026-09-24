import pytest

from scripts.research.audit_model_real_cases import annual_call, inventory, policy


def test_observed_activity_changes_reference_before_policy_delta():
    estimate, reference = annual_call(100, 2013, 2015, 'NOx', [policy('NOx',20,.5)], 1.2)
    assert reference == pytest.approx(120)
    assert estimate == pytest.approx(108)
    # Policy delta -12 differs from the observed-before/after-style change +8.
    assert estimate-reference == pytest.approx(-12)
    assert estimate-100 == pytest.approx(8)


def test_dust_cannot_be_silently_scored_as_pm25():
    with pytest.raises(ValueError, match='Unsupported species'):
        inventory(10, 2013, 'total_dust')


@pytest.mark.parametrize('baseline,year,ratio',[(2015,2015,1),(2015,2013,1),(2013,2015,0)])
def test_invalid_historical_comparison_is_rejected(baseline,year,ratio):
    with pytest.raises(ValueError,match='Ordered years'):
        annual_call(100,baseline,year,'NOx',generation_ratio=ratio)
