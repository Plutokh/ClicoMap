"""Reproduce the dated Seoul comparison and the Seosan time-alignment checks."""

import argparse
import json
from hashlib import file_digest
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from PIL import Image
import rdata

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from clicomap.data_access.paired_daily_pm25 import CASE_ID, SEOUL_CASE_ID, load_case


DAY = '2020-12-11'
REPORT_URL = 'https://airkorea.or.kr/portal/web/board/7/1326/?pMENU_NO=161&page=21'
PDF_URL = 'https://airkorea.or.kr/portal/jfile/readDownloadFile.do?fileId=999999991326&fileSeq=1'
PDF_SHA = '400c2b9123a0e1acd34b05544a9e952d80d96883caf051c6ca7cb0575e9150f6'
FIGURE_SHA = '2a5f6fa4949e585639ef23bc45e3e49939077fda11b33cef600b402d5d8b28e2'
AIRKOREA_SHA = 'fe45af1af741aeac3b1a0a97eb4a991eb459489b991e3fe858f7ec13b8e54c55'


def digest(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def _source_record(path, sha):
    if digest(path) != sha:
        raise ValueError(f'Unexpected SHA-256 for {path.name}')


def seoul_comparison(figure, pdf):
    _source_record(figure, FIGURE_SHA)
    _source_record(pdf, PDF_SHA)
    frame = pd.read_parquet(ROOT / 'data/pm_clock/2026-10-26-months/raw/airkorea_202012.parquet')
    sites = frame.loc[frame.date.eq(DAY) & frame.region.str.startswith('11')]
    hourly = np.stack(sites.hourly_pm25)
    if (hourly.shape != (25, 24) or sites.station_code.nunique() != 25 or sites.region.nunique() != 25
            or set(sites.source_sha256) != {AIRKOREA_SHA} or not np.isfinite(hourly).all()):
        raise ValueError('Expected 25 complete Seoul urban stations from the final AirKorea archive')
    observed = hourly.mean(axis=0)
    pixels = np.asarray(Image.open(figure).convert('RGB'), dtype=int)
    if pixels.shape != (252, 531, 3):
        raise ValueError('Unexpected figure geometry')
    # Fit the seven labeled chart grid lines. Capture the orange marker at the 24 printed hour positions.
    slope, intercept = np.polyfit([18, 52, 85, 118, 152, 185, 218], [90, 85, 80, 75, 70, 65, 60], 1)
    without = []
    for x in np.linspace(46, 512, 24).round().astype(int):
        r, g, b = pixels[:200, x-1:x+2].transpose(2, 0, 1)
        match = np.where((r > 172) & (r-g > 25) & (g-b > 23) & (r-b > 58))[0]
        if len(match) == 0 or np.ptp(match) > 13:
            raise ValueError(f'Unclear orange marker at x={x}')
        without.append(round(float(intercept + slope * np.median(match)), 1))
    differences = np.asarray(without) - observed
    if (round(float(observed.mean()), 1) != 74.8 or abs(np.mean(without)-76.3) > .2
            or abs(differences.min()-.2) > .2 or abs(differences.max()-6.2) > .2):
        raise ValueError('Recovered series do not reconcile with the published rounded summary')
    return dict(schema=1, case_id=SEOUL_CASE_ID, date=DAY, clock='Asia/Seoul · hour-ending 01–24',
                implementation_start='2020-12-01', implementation_end='2021-03-31',
                reported_day=dict(observed=74.8, estimated_without=76.3),
                reported_hour_range=[.2, 6.2],
                rows=[dict(hour=i, observed=float(value), estimated_without=estimated)
                      for i, (value, estimated) in enumerate(zip(observed, without, strict=True), 1)],
                source=dict(report=REPORT_URL, pdf=PDF_URL, pdf_sha256=PDF_SHA, pdf_page=6,
                            figure_sha256=FIGURE_SHA, observation_source_sha256=AIRKOREA_SHA,
                            cutoff='orange series digitized; no independent policy-on outputs in publication'),
                station_count=len(sites))


def seosan_review():
    manifest, rows = load_case()
    model = manifest['model']
    archive = ROOT / 'clicomap/data/raw/lassocmaq_pilot_v1/chungnam_industry_r00.rds'
    _source_record(archive, model['exports'][0]['sha256'])
    output = rdata.read_rds(archive)['pm']
    geo = ROOT / 'clicomap/data/processed/lassocmaq_pilot_v2/source_grid_index.csv'
    grid = pd.read_csv(geo)
    source_indices = grid.set_index('source_grid_id').export_grid_index_1based
    center_id = model['grid']['source_grid_id']
    col, row = map(int, center_id.split('_'))
    indices = [source_indices[f'{i}_{j}']-1 for i in range(col-1, col+2) for j in range(row-1, row+2)]
    center = source_indices[center_id]-1
    index = 12  # The previous convention labeled this slot January 13.
    verified_observation = rows[index]
    flat = output[center].T.reshape(-1)
    neighbors = output[indices, :, index].mean(axis=1)
    if verified_observation['hours'] != 24 or abs(output[center, :, index].mean() - verified_observation['base']) > 1e-7:
        raise ValueError('Seosan did not reproduce from the archived grid and observation')
    return dict(schema=1, case_id=CASE_ID, observation_date=verified_observation['day'].isoformat(),
                observed=verified_observation['observed'], observed_hours=verified_observation['hours'],
                model_slot=index+1, base=verified_observation['base'], policy=verified_observation['policy'],
                baseline_windows=[dict(offset=offset, mean=float(flat[index*24+offset:index*24+offset+24].mean()))
                                  for offset in (-9, 0, 9)],
                neighborhood=[float(neighbors.min()), float(neighbors.max())],
                trace_clock_verified=False, model_inventory_year=model['inventory_year'],
                geometry_index_sha256=digest(geo), parent_ledger_sha256=manifest['ledger_sha256'],
                source=dict(paper=model['paper'], code=model['code'], observation=manifest['observation']['url']))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--official-pdf', type=Path, required=True)
    parser.add_argument('--page-6-figure', type=Path, required=True, help='Embedded Im14.jpg extracted unchanged from page 6')
    parser.add_argument('--output', type=Path, default=ROOT/'data/paired_daily_pm25')
    args = parser.parse_args()
    results = ((SEOUL_CASE_ID, 'comparison.json', seoul_comparison(args.page_6_figure, args.official_pdf)),
               (CASE_ID, 'clock-review.json', seosan_review()))
    for case_id, filename, result in results:
        dest = args.output/case_id
        dest.mkdir(parents=True, exist_ok=True)
        (dest/filename).write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
