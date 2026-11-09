"""Check which target dates have the same saved forecast and observation inputs."""
from itertools import groupby

import pandas as pd


def label(span):
    start, end = span
    return start if start == end else f'{start}–{end}'


def _spans(expected, common):
    covered, missing = [], []
    for is_covered, group in groupby(expected, common.__contains__):
        days = tuple(group)
        span = days[0].date().isoformat(), days[-1].date().isoformat()
        (covered if is_covered else missing).append(span)
    return covered, missing


class ReplayCoverageGap(ValueError):
    def __init__(self, expected, common):
        self.covered, self.missing = _spans(expected, common)
        self.days = len(expected)
        self.common_days = len(common)
        shown = ', '.join(map(label, self.missing[:4]))
        extra = f' 외 {len(self.missing)-4}개 구간' if len(self.missing) > 4 else ''
        super().__init__(f'요청한 {self.days}일 중 예보와 관측이 공통으로 있는 날은 {self.common_days}일입니다. '
                         f'빠진 {self.days-self.common_days}일은 {shown}{extra}입니다.')


def require_common_days(part, start, end, pairs):
    expected = pd.date_range(start, end)
    common = set(expected)
    for horizon, model in pairs:
        rows = part.loc[part.horizon.eq(horizon) & part.model.eq(model)]
        if rows.date.duplicated().any():
            raise ValueError('같은 예보와 관측 시점의 날짜가 보관 자료에 중복되어 있습니다.')
        complete = rows[['observed', 'predicted', 'lower', 'upper']].notna().all(axis=1)
        common.intersection_update(rows.loc[complete, 'date'])
    if len(common) != len(expected):
        raise ReplayCoverageGap(expected, common)
