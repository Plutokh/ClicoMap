"""Explicit nonnegative projection for a squared-error regression comparator.

This is part of the model specification, not selective metric-time cleanup.
Raw negative predictions must be counted in its evaluation reports.
"""
import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor


class NonnegativeSquaredBoosting(HistGradientBoostingRegressor):
    def predict_raw(self, x):
        return super().predict(x)

    def predict(self, x):
        return np.maximum(self.predict_raw(x), 0.)
