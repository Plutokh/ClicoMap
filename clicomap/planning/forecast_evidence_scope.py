"""Coverage of locally held-out air-quality predictions and observations."""

from datetime import date

from clicomap.planning.forecast_review_focus import mask, validate


def inclusive_days(window):
    return (date.fromisoformat(window[1])-date.fromisoformat(window[0])).days+1


def intersection(a,b):
    start,end = max(a[0],b[0]),min(a[1],b[1])
    return [start,end] if start<=end else None


def coverage(frame, lineage, region, window, focus):
    """Count a matched sample without extrapolating dates or pooling semantic endpoints."""
    import pandas as pd

    focus = validate(focus)
    available = lineage['eligible_dates']
    requested = window or available
    if inclusive_days(requested)<=0:
        raise ValueError('평가할 종료일을 시작일 이후로 알려주세요.')
    eligible = intersection(requested,available)
    development = [lineage['head_train'][0],lineage['calibration_end']]
    requested_overlap = intersection(requested,development)
    local = frame.loc[frame.model.eq(focus['reference'])]
    if region!='SEOUL25':
        local = local.loc[local.region.eq(region)]
    region_count = int(local.region.nunique())
    overlap_days = inclusive_days(eligible) if eligible else 0
    missing_pairs = None
    if region_count and eligible:
        local = local.loc[local.date.between(*(pd.Timestamp(day) for day in eligible))]
        missing_pairs = overlap_days*region_count-len(local)
    else:
        local = local.iloc[:0]
    selected = local.loc[mask(local,focus)]
    return dict(requested=requested, using_entire_archive=window is None, eligible=eligible,
                requested_days=inclusive_days(requested),eligible_days=overlap_days,
                requested_development_days=inclusive_days(requested_overlap) if requested_overlap else 0,
                evaluated_development_pairs=int(local.date.le(pd.Timestamp(development[1])).sum()),
                region_count=region_count, paired_rows=len(local), selected_rows=len(selected),
                paired_dates=int(local.date.nunique()),selected_dates=int(selected.date.nunique()),missing_pairs=missing_pairs)
