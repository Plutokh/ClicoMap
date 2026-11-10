"""Build an answer-free next-day forecast packet and score recorded replies offline."""
import argparse
from hashlib import sha256
import json
from math import isfinite, fsum
from pathlib import Path
import sys

import pandas as pd


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from clicomap.research_validation.observation_lag import pm_context


SOURCE = ROOT/'data/regional_forecast_service/2026-11-05'
DATES = ('2026-01-15', '2026-02-15', '2026-03-15', '2026-04-15')
MODELS = ('timestral_pm', 'persistence')
INSTRUCTIONS = ('PM2.5 일평균 농도(µg/m³)의 96일 시계열입니다. 배열은 오래된 날부터 정렬했고 null은 결측입니다. '
                '배열의 마지막 날 다음 날을, 주어진 배열만 사용해 예측하세요. 검색·외부 도구·날짜 추정 없이 '
                'JSON 객체 하나를 반환하세요. 키는 case_id이고 값은 0 이상의 예상 농도 숫자입니다. '
                '모든 case_id를 포함하고, 답을 내지 않으면 값에 null을 쓰세요.')


def _read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def _json(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+'\n').encode()


def prepare():
    files = _read(SOURCE/'release-manifest.json')['files']
    names = ('protocol.json', 'pm-daily.parquet', 'paired-forecasts.parquet')
    for name in names:
        if sha256((SOURCE/name).read_bytes()).hexdigest() != files[name]:
            raise ValueError(f'Archived input mismatch: {name}')
    protocol = _read(SOURCE/'protocol.json')
    observed = pd.read_parquet(SOURCE/'pm-daily.parquet')
    forecasts = pd.read_parquet(SOURCE/'paired-forecasts.parquet')
    forecasts = forecasts.loc[forecasts.horizon.eq(1) & forecasts.period.eq('2026_Jan_Apr')]
    forecasts = forecasts.set_index(['region', 'date', 'model'])
    if not forecasts.index.is_unique:
        raise ValueError('Duplicate archived forecast cases')
    prompt, truth = [], {}
    for region in sorted(protocol['regions']):
        series = observed.loc[observed.sgg_code.eq(region)].set_index('date').pm25.sort_index()
        for day in map(pd.Timestamp, DATES):
            case = f'PM-{len(prompt)+1:02}'
            window = pm_context(series, day, lead=1, window=96).astype('float32')
            prompt.append(dict(case_id=case, pm25=[None if pd.isna(value) else float(value) for value in window]))
            actual = float(series.loc[day])
            local = {}
            for model in MODELS:
                item = forecasts.loc[region, day, model]
                if not isfinite(actual) or abs(actual-item.observed) > 1e-9:
                    raise ValueError(f'Archived observations differ for {case}')
                local[model] = float(item.predicted)
            truth[case] = dict(region=region, date=day.date().isoformat(), observed=actual, local=local)
    return dict(instructions=INSTRUCTIONS, cases=prompt), dict(sources={name: files[name] for name in names}, cases=truth)


def metrics(truth, predictions, keys):
    pairs = [(truth[key]['observed'], predictions[key]) for key in keys]
    errors = [guess-actual for actual, guess in pairs]
    high = [(actual, guess) for actual, guess in pairs if actual > 35]
    return dict(cases=len(pairs), mae=fsum(abs(value) for value in errors)/len(errors) if errors else None,
                bias=fsum(errors)/len(errors) if errors else None,
                high_days=len(high), high_missed=sum(guess <= 35 for _, guess in high),
                ordinary_false_alarms=sum(actual <= 35 < guess for actual, guess in pairs))


def compare(truth, prompt_sha256, replies=None):
    rows = truth['cases']
    methods = {model: {key: row['local'][model] for key, row in rows.items()} for model in MODELS}
    metadata = {}
    for provider, receipt in (replies or {}).items():
        if provider in methods or not receipt['model'].strip() or receipt['prompt_sha256'] != prompt_sha256:
            raise ValueError('External replies must identify the model and exact prompt packet')
        values = receipt['predictions']
        if set(values) != set(rows):
            raise ValueError('Record every case ID, using null for abstentions or failed replies')
        if any(value is not None and (type(value) not in (float, int) or not isfinite(value) or value < 0) for value in values.values()):
            raise ValueError('Predictions must be finite nonnegative numbers or null')
        methods[provider] = values
        metadata[provider] = receipt['model']
    matched = [key for key in rows if all(values[key] is not None for values in methods.values())]
    return dict(expected_cases=len(rows), matched_cases=len(matched), prompt_sha256=prompt_sha256, external_models=metadata,
                results={model: dict(answered=sum(value is not None for value in values.values()),
                                     matched=metrics(rows, values, matched)) for model, values in methods.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--replies', type=Path)
    args = parser.parse_args()
    prompt, truth = prepare()
    packet = _json(prompt)
    digest = sha256(packet).hexdigest()
    report = compare(truth, digest, _read(args.replies) if args.replies else None)
    args.output.mkdir(parents=True, exist_ok=False)
    for name, content in [('prompt.json', packet), ('scoring-key.json', _json(truth)), ('comparison.json', _json(report))]:
        (args.output/name).write_bytes(content)
    print(json.dumps(report, ensure_ascii=False))


if __name__ == '__main__':
    main()
