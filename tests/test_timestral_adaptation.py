import numpy as np
import pytest
from clicomap.research_validation.timestral_adaptation import sample_weights,fixed_center,metrics,eligible_checkpoint


def test_tail_weights_only_use_labels_within_explicit_supervised_split():
    np.testing.assert_equal(sample_weights([10,30,31],[30,30,30],3),[1,1,3])
    with pytest.raises(ValueError):sample_weights([10,np.nan],[30,30],3)
    with pytest.raises(ValueError):sample_weights([10],[30,30],3)


def test_recentring_cannot_change_the_original_point_and_preserves_asymmetry():
    q=np.array([[1,7,20],[0,10,20]],dtype=float);levels=[.05,.5,.95]
    recentered=fixed_center([15,3],q,levels)
    np.testing.assert_allclose(recentered,[[9,15,28],[0,3,13]])
    score=metrics([18,4],recentered,[16,16],levels)
    assert score['mae']==2 and score['high_hits']==1
    with pytest.raises(ValueError):fixed_center([15,3],q[:,::-1],levels)


def test_model_selection_rejects_coverage_hunting_and_large_point_error():
    original=dict(mae=10.,high_coverage=.8,interval_score=30.)
    assert eligible_checkpoint(dict(mae=10.4,high_coverage=.81,interval_score=29.),original)
    assert not eligible_checkpoint(dict(mae=10.,high_coverage=1.,interval_score=50.),original)
    assert not eligible_checkpoint(dict(mae=11.,high_coverage=.9,interval_score=20.),original)
    assert not eligible_checkpoint(dict(mae=9.,high_coverage=None,interval_score=20.),original)
