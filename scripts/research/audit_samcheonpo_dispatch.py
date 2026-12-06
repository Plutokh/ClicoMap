"""Cross-check anonymous KPX output against the operator's named monthly totals."""

import argparse
from calendar import monthrange
from hashlib import sha256
import json
from pathlib import Path

import pandas as pd

from clicomap.data_access.samcheonpo_shutdown import BUNDLE
from scripts.research.build_boryeong_shutdown import digest
from scripts.research.build_samcheonpo_shutdown import monthly_generation


SLOTS_PER_DAY = 288
MONTHS = tuple(f'2018-{month:02d}' for month in range(2, 8))
ESTIMATION_MONTH = MONTHS[0]
ZERO_SCREEN_MONTHS = MONTHS[1:3]
VERIFICATION_MONTHS = MONTHS[3:5]
NET_SHARE = (.92, .97)
PEAK_RANGE_MW = (504, 560)
JULY_MAX_SHARE_DRIFT = .02
SOURCES = {
    'archive': 'https://www.kpx.or.kr/board.es?bid=0068&mid=a10109020400&nPage=10',
    'numeric_codes': 'https://kpx.or.kr/boardDownload.es?bid=0045&list_no=51484&seq=16119#page=90',
    'operator': 'https://www.koenergy.kr/kosep/gv/nf/dt/nfdt01/main.do?menuCd=FN0912020207',
}


def archive_days(path, month):
    data = pd.read_csv(path, encoding='cp949', skiprows=3, header=0, names=['time', 'code', 'mw'])
    labels = pd.Series(data['time'].unique())
    label = labels.str.replace('/', '-', regex=False)
    clocks = label.str.extract(r'^(\d{4}-\d\d-\d\d)(?: (오전|오후) (\d{1,2}):(\d\d):(\d\d))?$')
    day, meridiem, hour, minute, second = (clocks[column] for column in range(5))
    hour = hour.fillna('12').astype(int)
    minute = minute.fillna('00').astype(int)
    if (not day.str.startswith(month + '-').fillna(False).all() or not hour.between(1, 12).all()
            or not minute.between(0, 59).all() or minute.mod(5).ne(0).any()
            or second.fillna('00').ne('00').any() or data['mw'].isna().any()):
        raise ValueError(f'Unexpected timestamp or reading in {path.name}')
    slot = hour.mod(12).mul(12) + minute.floordiv(5) + meridiem.eq('오후').mul(144)
    data['date'] = data['time'].map(dict(zip(labels, day, strict=True)))
    data['slot'] = data['time'].map(dict(zip(labels, slot, strict=True)))
    if data.duplicated(['code', 'date', 'slot']).any():
        raise ValueError(f'Non-unique timestamp in {path.name}')
    readings = data.groupby(['code', 'date'])['mw'].agg(slots='size', total='sum', minimum='min', maximum='max')
    readings['net_sample_mwh'] = readings.pop('total') / 12
    return readings


def match_candidates(monthly, operator):
    early = monthly[ESTIMATION_MONTH]
    stopped = pd.concat([monthly[month][['minimum', 'maximum']] for month in ZERO_SCREEN_MONTHS], axis=1)
    screening = {
        unit: sorted(early.index[
            early['net_sample_mwh'].div(operator[ESTIMATION_MONTH][f'unit_{unit}_mwh']).between(*NET_SHARE)
            & early['maximum'].between(*PEAK_RANGE_MW)
            & stopped.reindex(early.index).eq(0).all(axis=1)
        ]) for unit in (1, 2)
    }
    candidates = [(a, b) for a in screening[1] for b in screening[2] if a != b]
    if len(candidates) != 1:
        raise ValueError(f'Output profiles have {len(candidates)} distinct assignments; retain the missing values')
    return screening, candidates[0]


def scores(daily, pairs, complete_dates):
    first, last = '2018-05-01', '2018-06-30'
    fields = ['without', 'fixed', 'wind_adjusted']
    same = daily.loc[daily['date'].between(first, last) & daily['date'].isin(complete_dates)].dropna(subset=['observed', *fields])
    aligned = pairs.loc[pairs['date'].between(first, last) & pairs['date'].isin(complete_dates)
                        & pairs['wind_source'].eq('era5') & pairs['exposure'].eq('target_downwind')]
    return {
        'daily_days': len(same),
        'daily_mae': {field: round(float(same[field].sub(same['observed']).abs().mean()), 6) for field in fields},
        'era5_downwind_days': len(aligned),
        'era5_downwind_slots': int(aligned['slots'].sum()),
        'era5_downwind_mae': {field: round(float(aligned[field].sub(aligned['observed']).abs().mean()), 6)
                              for field in ('without', 'adjusted')},
    }


def build(archives, monthly_path, output):
    operator = {record['month']: record for record in monthly_generation(monthly_path)}
    files = {month: archives / f'kpx-{month}.zip' for month in MONTHS}
    days = {month: archive_days(path, month) for month, path in files.items()}
    monthly = {month: frame.groupby(level='code').agg(net_sample_mwh=('net_sample_mwh', 'sum'),
                                                       minimum=('minimum', 'min'), maximum=('maximum', 'max'))
               for month, frame in days.items()}
    screening, codes = match_candidates(monthly, operator)
    units = []
    for unit, code in enumerate(codes, start=1):
        ledger = {month: float(monthly[month].loc[code, 'net_sample_mwh']) for month in MONTHS}
        shares = {month: ledger[month] / operator[month][f'unit_{unit}_mwh'] for month in (ESTIMATION_MONTH, MONTHS[-1])}
        if (any(monthly[month].loc[code, 'minimum'] != 0 or monthly[month].loc[code, 'maximum'] != 0
                for month in VERIFICATION_MONTHS) or abs(shares[MONTHS[-1]] - shares[ESTIMATION_MONTH]) > JULY_MAX_SHARE_DRIFT):
            raise ValueError(f'{code} did not match the reserved May–July output profile')
        units.append({'unit': unit, 'code': code, 'monthly_net_samples_mwh': {k: round(v, 2) for k, v in ledger.items()},
                      'net_to_operator_shares': {k: round(v, 5) for k, v in shares.items()}})

    rows = []
    for month in (*ZERO_SCREEN_MONTHS, *VERIFICATION_MONTHS):
        frame = days[month]
        for day in range(1, monthrange(2018, int(month[-2:]))[1] + 1):
            date = f'{month}-{day:02d}'
            row = {'date': date}
            for unit, code in enumerate(codes, start=1):
                readings = frame.loc[(code, date)]
                row[f'unit_{unit}_slots'] = int(readings['slots'])
                row[f'unit_{unit}_maximum_mw'] = float(readings['maximum'])
            rows.append(row)
    ledger = pd.DataFrame(rows)
    complete = ledger['unit_1_slots'].eq(SLOTS_PER_DAY) & ledger['unit_2_slots'].eq(SLOTS_PER_DAY)
    audit = scores(pd.read_csv(BUNDLE / 'daily.csv'), pd.read_csv(BUNDLE / 'pairs.csv'), ledger.loc[complete, 'date'])
    evidence = ledger.to_csv(index=False, lineterminator='\n').encode('utf-8')
    report = {
        'classification': 'inferred_anonymous_code_match_not_operator_daily_metering', 'sources': SOURCES,
        'screening_months': [ESTIMATION_MONTH, *ZERO_SCREEN_MONTHS], 'reserved_months': [*VERIFICATION_MONTHS, MONTHS[-1]],
        'criteria': {'february_net_share': list(NET_SHARE), 'february_peak_mw': list(PEAK_RANGE_MW),
                     'march_and_april_all_samples_zero': True, 'maximum_july_net_share_drift': JULY_MAX_SHARE_DRIFT},
        'candidate_codes_by_unit': screening, 'units': units, 'slots_per_day': SLOTS_PER_DAY,
        'policy_days': len(ledger), 'complete_policy_days': int(complete.sum()),
        'unverified_daily_stack_mass': True, 'holdout': audit,
        'input_sha256': {'operator_monthly': digest(monthly_path), **{month: digest(path) for month, path in files.items()}},
        'daily_proxy_sha256': sha256(evidence).hexdigest(),
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / 'dispatch-audit.csv').write_bytes(evidence)
    (output / 'dispatch-audit.json').write_bytes((json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2) + '\n').encode())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archives', type=Path)
    parser.add_argument('operator_monthly', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    build(args.archives, args.operator_monthly, args.output)
