"""Pick a replayable CAPSS subtotal snapshot for one area and source boundary."""

import pandas as pd

from clicomap.planning.integrated_policy import json_records
from clicomap.scenarios.emission_inventory import SPECIES


def select_reference(resources, region, sectors, year=None, *, as_of_year=None):
    capss, joint = resources.get('capss'), resources.get('joint')
    required = {'sgg_code','year','sector'}

    def local(frame):
        if frame is None or not required <= set(frame):
            return pd.DataFrame(columns=sorted(required))
        rows = frame.loc[frame.sgg_code.astype(str).eq(region)&frame.sector.isin(sectors)]
        if 'is_interpolated' in rows:
            rows = rows.loc[~rows.is_interpolated.eq(True)]
        return rows

    full = local(joint['inventory']) if joint is not None else local(None)
    basic = local(capss)
    years = sorted({int(value) for frame in (full,basic) for value in frame.year.dropna().unique()})
    if year is None:
        year = max((value for value in years if as_of_year is None or value<=as_of_year),default=None)
    selected = full.loc[full.year.eq(year)]
    version = joint['version'] if not selected.empty else resources.get('versions',{}).get(f'capss_inventory_{year}',{})
    if selected.empty:
        selected = basic.loc[basic.year.eq(year)]
    cols = [key for key in selected if key in required or key in SPECIES.values() or
            key.endswith(('_blank_cells','_reported_cells','_zero_cells')) or
            key in ('source_file','source_sha256','source_region','source_rows')]
    return dict(year=year,years=years,baseline=json_records(selected[cols]),version=version)


def select_group_reference(resources, codes, sectors, year=None, *, as_of_year=None):
    """Use one edition for every district; prefer detail when it covers the group."""
    if len(set(codes))!=len(codes):
        raise ValueError('같은 지역의 배출자료를 두 번 합산할 수 없습니다.')
    by_year = {}
    if codes:
        for cohort in (dict(resources,capss=None),dict(resources,joint=None)):
            options = [set(select_reference(cohort,code,sectors)['years']) for code in codes]
            for candidate in set.intersection(*options):
                if as_of_year is None or candidate<=as_of_year:
                    by_year.setdefault(candidate,cohort)
    years = sorted(by_year)
    chosen = year if year is not None else max(years,default=None)
    snapshots = [select_reference(by_year[chosen],code,sectors,chosen) for code in codes] if chosen in by_year else []
    return dict(year=chosen,years=years,source=snapshots)
