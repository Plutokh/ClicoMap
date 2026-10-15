"""Independently reaggregate late/early PM from the original event workbooks."""
import json
import re
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import geopandas as gpd
import numpy as np
import pandas as pd
from clicomap.data_access.paths import DataPaths,REPOSITORY
from clicomap.data_access.event_replay import nearby_regions
from clicomap.data_access.policy_history import load_catalog
from clicomap.data_access.replay_predictions import digest,code_digest
from clicomap.pipeline.common import RegionMapper


def main():
    paths=DataPaths.from_environment()
    quality=json.loads((paths.processed/'model_improvement/intraday_quality.json').read_text(encoding='utf-8'))
    crosswalk=paths.processed/'station_boundary_crosswalk.parquet'
    mapper=RegionMapper(station_crosswalk=pd.read_parquet(crosswalk))
    geo=gpd.read_file(paths.boundary)
    codes=nearby_regions(geo,'11110').sgg_code.tolist()
    target_dates=sorted({d for event in load_catalog()['events'] for d in pd.date_range(
        pd.Timestamp(event['date'])-pd.Timedelta(days=7),pd.Timestamp(event['date'])+pd.Timedelta(days=7))})
    source_dates={d-pd.Timedelta(days=1) for d in target_dates}
    months={(d.year,d.month) for d in source_dates}
    parts=[];sources=[]
    for source in quality['sources']:
        path=REPOSITORY/source['source_file']
        match=re.search(r'(\d{4})년\s*(\d+)월',path.name)
        if not match or (int(match[1]),int(match[2])) not in months:continue
        before=digest(path)
        if before!=source['sha256']:raise ValueError('Original workbook changed')
        raw=pd.read_excel(path,engine='calamine',usecols=['지역','망','측정소코드','측정일시','PM25','주소'])
        raw=raw.loc[raw['망'].eq('도시대기')].copy()
        stamp=raw['측정일시'].astype(str).str.removesuffix('.0')
        raw['day']=pd.to_datetime(stamp.str[:8],format='%Y%m%d')
        raw['hour']=stamp.str[-2:].astype(int)
        raw=raw.loc[raw.day.isin(source_dates)].copy()
        raw['station']=raw['측정소코드'].astype(str).str.removesuffix('.0')
        mapping={tuple(row):mapper.resolve(*row) for row in raw[['지역','주소','station']].drop_duplicates().itertuples(index=False,name=None)}
        raw['sgg_code']=[mapping[tuple(row)] for row in raw[['지역','주소','station']].itertuples(index=False,name=None)]
        raw=raw.loc[raw.sgg_code.isin(codes)].copy()
        raw['value']=pd.to_numeric(raw.PM25,errors='coerce').where(lambda x:np.isfinite(x)&x.ge(0))
        rows=[]
        for (code,station,day),local in raw.groupby(['sgg_code','station','day']):
            count=local.value.notna().sum()
            early=local.loc[local.hour.le(6),'value'].dropna()
            late=local.loc[local.hour.ge(19),'value'].dropna()
            rows.append(dict(sgg_code=code,date=day+pd.Timedelta(days=1),
                early=float(early.mean()) if count>=18 and len(early)>=4 else np.nan,
                late=float(late.mean()) if count>=18 and len(late)>=4 else np.nan,
                maximum=float(local.value.max()) if count>=18 else np.nan))
        parts.append(pd.DataFrame(rows))
        if digest(path)!=before:raise ValueError('Workbook changed during audit')
        sources.append(dict(path=source['source_file'],sha256=before))
    aggregated=pd.concat(parts,ignore_index=True).groupby(['sgg_code','date'])[['early','late','maximum']].mean().reset_index()
    aggregated['change']=aggregated.late-aggregated.early
    ledger_path=paths.processed/'model_improvement/intraday_historic_lagged.parquet'
    original=pd.read_parquet(ledger_path)
    original=original.loc[original.sgg_code.isin(codes)&original.date.isin(target_dates)]
    joined=original.merge(aggregated,on=['sgg_code','date'],how='outer',validate='one_to_one',indicator=True)
    assert joined._merge.eq('both').all()
    errors={}
    for source,now in [('state_pm_early6_lag1','early'),('state_pm_late6_lag1','late'),
        ('state_pm_max_hour_lag1','maximum'),('state_pm_late_minus_early_lag1','change')]:
        assert joined[source].isna().eq(joined[now].isna()).all()
        error=float((joined[source]-joined[now]).abs().max())
        assert error<=1e-10
        errors[source]=error
    report=dict(region_days=len(joined),regions=codes,source_books=sources,max_abs_difference=errors,
        ledger_sha256=digest(ledger_path),station_crosswalk_sha256=digest(crosswalk),
        source_code_sha256={str(Path(__file__).relative_to(REPOSITORY)).replace('\\','/'):code_digest(Path(__file__))},
        scope='Independent arithmetic on source hours; station geography reuses the frozen RegionMapper.',
        hour_convention='Printed AirKorea KST 01-06 / 19-24; >=18 valid PM hours per station day, >=4 per segment.')
    output=REPOSITORY/'tmp/planning/model-revision/raw_intraday_check.json'
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':main()
