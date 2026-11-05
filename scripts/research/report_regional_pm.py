"""Independently replay six-region scores, then create a static research report."""
import argparse
from datetime import datetime, timezone
from html import escape
from html.parser import HTMLParser
import json
import math
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.research.compare_regional_pm import DIRECTORY, WORK, MODELS, protocol, digest, read, save, verify


def independent_scores(frame):
    rows = frame.to_dict('records')
    n = len(rows)
    if not n:
        return dict(n=0, dates=0, mae=None, rmse=None, bias=None, under_rate=None,
                    coverage=None, hits=0, width=None, interval_score=None)
    errors = [float(x['predicted'])-float(x['observed']) for x in rows]
    widths = [float(x['upper'])-float(x['lower']) for x in rows]
    hits = sum(x['lower'] <= x['observed'] <= x['upper'] for x in rows)
    penalties = [w+20*max(x['lower']-x['observed'], 0)+20*max(x['observed']-x['upper'], 0) for w, x in zip(widths, rows)]
    return dict(n=n, dates=len({x['date'] for x in rows}), mae=sum(abs(x) for x in errors)/n,
        rmse=math.sqrt(sum(x*x for x in errors)/n), bias=sum(errors)/n,
        under_rate=sum(x < 0 for x in errors)/n, coverage=hits/n, hits=hits,
        width=sum(widths)/n, interval_score=sum(penalties)/n)


def audit():
    p = protocol(); study = read(DIRECTORY / 'study.json')
    verify(DIRECTORY / 'protocol.json', study['protocol_sha256'])
    for name, expected in study['files'].items():
        verify(DIRECTORY / name, expected)
    for name, expected in read(DIRECTORY / 'preparation.json')['data_files'].items():
        verify(DIRECTORY / name, expected)
    # Full daily observations must exactly equal the verified cache selection.
    source = pd.read_parquet(ROOT / 'tmp/planning/quantile61/panel.parquet', columns=['sgg_code', 'date', 'pm25'])
    source = source.loc[source.sgg_code.isin(p['regions'])]
    daily = pd.read_parquet(DIRECTORY / 'pm-daily.parquet')
    pd.testing.assert_frame_equal(source.reset_index(drop=True), daily.reset_index(drop=True))
    lookup = daily.set_index(['sgg_code', 'date']).pm25
    raw = pd.read_parquet(DIRECTORY / 'raw-quantiles.parquet')
    ledger = pd.read_parquet(DIRECTORY / 'paired-forecasts.parquet')
    exported = pd.read_csv(DIRECTORY / 'paired-forecasts.csv', dtype={'region': str}, parse_dates=['date'])
    pd.testing.assert_frame_equal(ledger.assign(date=ledger.date.astype('datetime64[ns]')),
                                  exported.assign(date=exported.date.astype('datetime64[ns]')),
                                  check_dtype=False, rtol=1e-12, atol=1e-12)
    maximum = 0.
    for (region, date), part in ledger.groupby(['region', 'date']):
        assert part.observed.nunique() == 1 and part.previous.nunique() == 1
        assert part.observed.iloc[0] == lookup.loc[(region, date)]
        assert part.previous.iloc[0] == lookup.loc[(region, date-pd.Timedelta(days=1))]
    expected_rows = []
    for (region, model, horizon), group in raw.groupby(['region', 'model', 'horizon']):
        cal = group.loc[group.split.eq('calibration')]
        assert cal.date.between(*p['calibration']).all() and len(cal) >= 60
        errors = sorted(max(min(x.q05, x.q50, x.q95)-x.observed, x.observed-max(x.q05, x.q50, x.q95), 0.) for x in cal.itertuples())
        radius = errors[math.ceil((len(errors)+1)*.9)-1]
        adjustment = next(x for x in read(DIRECTORY / 'calibration.json') if (x['region'], x['model'], x['horizon']) == (region, model, int(horizon)))
        assert adjustment['padding'] == radius and adjustment['n'] == len(cal)
        for x in group.loc[group.split.eq('evaluation')].itertuples():
            expected_rows.append(dict(region=region, date=x.date, model=model, horizon=horizon,
                predicted=x.q50, lower=max(0., min(x.q05, x.q50, x.q95)-radius), upper=max(x.q05, x.q50, x.q95)+radius))
    fields = ['region', 'date', 'model', 'horizon']
    expected = pd.DataFrame(expected_rows).set_index(fields).sort_index()
    actual = ledger.loc[ledger.model.ne('selected_weather')].set_index(fields).sort_index()
    pd.testing.assert_index_equal(expected.index, actual.index)
    np.testing.assert_allclose(expected, actual[['predicted', 'lower', 'upper']], atol=1e-10, rtol=0)
    # Native inference / cheap prediction arrays must be the actual raw inputs.
    cheap = pd.read_parquet(WORK / 'cheap.parquet')
    for h in p['horizons']:
        frame = cheap.loc[cheap.horizon.eq(h)].reset_index(drop=True)
        for model, q in [('timestral_pm', np.maximum(0, np.load(WORK / f'timestral-native-h{h}.npy'))),
                         ('hgb_pm', frame[['q05', 'q50', 'q95']].to_numpy()),
                         ('ridge_pm', np.repeat(frame[['ridge']].to_numpy(), 3, axis=1)),
                         ('persistence', np.repeat(frame[['persistence']].to_numpy(), 3, axis=1))]:
            rows = raw.loc[raw.horizon.eq(h) & raw.model.eq(model)].reset_index(drop=True)
            pd.testing.assert_frame_equal(rows[['region', 'date']], frame[['region', 'date']])
            np.testing.assert_array_equal(q, rows[['q05', 'q50', 'q95']].to_numpy())
        context = np.load(WORK / f'contexts_h{h}.npy')
        for i, x in enumerate(frame.itertuples()):
            dates = pd.date_range(x.date-pd.Timedelta(days=h+95), x.date-pd.Timedelta(days=h))
            truth = lookup.loc[x.region].reindex(dates).to_numpy(np.float32)
            np.testing.assert_array_equal(context[i], truth)
    # Full frozen weather forecasts replay, not merely the new bundle copy.
    from scripts.research.compare_regional_pm import weather_reference
    old = weather_reference().set_index(['region', 'date']).sort_index()
    legacy = ledger.loc[ledger.model.eq('selected_weather')].set_index(['region', 'date']).sort_index()
    pd.testing.assert_frame_equal(old.loc[legacy.index, ['observed', 'predicted', 'lower', 'upper']], legacy[['observed', 'predicted', 'lower', 'upper']])
    # Independent scalar metric and alert arithmetic, all published subsets.
    recorded = pd.read_csv(DIRECTORY / 'scores.csv', dtype={'geography': str})
    for row in recorded.to_dict('records'):
        frame = ledger.loc[ledger.period.eq(row['period']) & ledger.horizon.eq(row['horizon']) & ledger.model.eq(row['model'])]
        if row['geography'] != 'SIX_CASES':
            frame = frame.loc[frame.region.eq(row['geography'])]
        if row['subset'] == 'high35':
            frame = frame.loc[frame.observed.gt(35)]
        elif row['subset'] == 'P80':
            frame = frame.loc[frame.observed.gt(frame.training_p80)]
        elif row['subset'] == 'onset35':
            frame = frame.loc[frame.observed.gt(35) & frame.previous.le(35)]
        for key, value in independent_scores(frame).items():
            if value is None:
                assert pd.isna(row[key])
            else:
                error = abs(value-row[key]); maximum = max(maximum, error); assert error < 1e-8, key
    alerts = read(DIRECTORY / 'alerts.json')
    for row in alerts:
        frame = ledger.loc[ledger.period.eq(row['period']) & ledger.horizon.eq(row['horizon']) & ledger.model.eq(row['model'])]
        if row['geography'] != 'SIX_CASES':
            frame = frame.loc[frame.region.eq(row['geography'])]
        tp = fn = fp = tn = onset_misses = 0
        for x in frame.itertuples():
            positive = x.observed > 35; alarm = (x.predicted if row['rule'] == 'point_gt35' else x.upper) > 35
            tp += int(positive and alarm); fn += int(positive and not alarm)
            fp += int(not positive and alarm); tn += int(not positive and not alarm)
            onset_misses += int(positive and x.previous <= 35 and not alarm)
        assert (row['tp'], row['fn'], row['fp'], row['tn'], row['onset_misses']) == (tp, fn, fp, tn, onset_misses)
    for group in read(DIRECTORY / 'decision-sensitivity.json'):
        choices = [r for r in alerts if all(r[k] == group[k] for k in ['geography', 'period', 'horizon'])]
        for point in group['sensitivity']:
            ratio = point['missed_to_false_alarm_cost_ratio']; values = [r['fp']+ratio*r['fn'] for r in choices]
            assert point['minimum_loss'] == min(values)
            assert {(r['model'], r['rule']) for r, v in zip(choices, values) if v == min(values)} == {(r['model'], r['rule']) for r in point['tied_options']}
    fit = read(DIRECTORY / 'fit.json')
    assert all(x['max_label'] <= p['train_end'] for x in fit['times'].values())
    return dict(regions=len(p['regions']), evaluation_pairs=len(legacy), calibration_pairs=int(raw.loc[raw.split.eq('calibration')].shape[0]/8),
        forecast_rows=len(ledger), raw_rows=len(raw), independently_checked_scores=len(recorded), independently_checked_alerts=len(alerts),
        maximum_scalar_difference=maximum, exact_context_calendar_replayed=True, frozen_weather_replayed=True,
        actual_llm_calls=0, default_changed=False, policy_causal_effect_validated=False)


def table(frame):
    return frame.to_html(index=False, border=0, float_format=lambda x: f'{x:.3f}', escape=True)


def build():
    receipt = audit(); p = protocol()
    scores = pd.read_csv(DIRECTORY / 'scores.csv', dtype={'geography': str})
    alerts = pd.DataFrame(read(DIRECTORY / 'alerts.json'))
    html = '<!doctype html><html lang="ko"><meta charset="utf-8"><title>국내6지역 PM2.5 예측·경보 검토</title><style>body{font:15px/1.7 system-ui;max-width:1380px;margin:32px auto;padding:0 24px;color:#193e43}table{border-collapse:collapse;font-size:13px}th,td{border:1px solid #cad8d8;padding:6px}section{overflow:auto;margin:24px 0}img{max-width:100%}.note{background:#edf4f3;padding:16px}</style>'
    html += '<h1>국내6지역 PM2.5 예측·경보 검토</h1><p>2026-11-05 · 울산 남구, 부산 강서구·남구, 당진, 여수, 태안. 산업·항만·발전 정책 맥락으로 먼저 고른 사례 지역이며 전국 대표 표본이 아닙니다.</p>'
    html += '<div class="note">학습2018–2024년6월 / 범위 보정2024년 하반기 / 평가2025년·2026년1–4월. 이전에도 살펴본 기간의 후향 검토이며 블라인드 검증이 아닙니다. 2026년 공개본의 최종 확정 여부·당시 공개 시각·Timestral 사전학습 중복은 미확인입니다. 정책 시행의 인과효과·건강편익이나 자동 발령 적합성을 검증하지 않았습니다.</div>'
    html += '<h2>읽는 방법</h2><p>시점1은 대상일T의 전날까지, 시점2는 이틀 전까지의 관측 사용입니다. 시점2는 추가 하루 자료 지연 가정입니다. 모든 방법은 동일 대상일로 비교하며 누락5건을 기록했습니다. PM 회귀는 이6지역의 과거 자료로 다시 학습한 연구 모형입니다. 기존 기상 선택 모형은 저장된 예측을 그대로 재생하며 시점1에만 있습니다. 기존 범위는 과거 잔차 반경, 다른4종 범위는 같은2024년 하반기의 지역·방법·시점별 CQR입니다.</p>'
    html += '<p>평균 오차만으로 자동 모델 교체를 결정하지 않습니다. 고농도는 관측35㎍/㎥ 초과이며, 시작일은 전날35이하·당일35초과입니다. 같은 날짜의 여러 지역 관측을 독립 사건으로 세지 않도록 날짜 수도 표시합니다. 명목90% 범위가 고농도일에도90%를 보장하는 것은 아닙니다.</p>'
    for geography, name in [('SIX_CASES', '6개 사례 지역 합계'), *p['regions'].items()]:
        html += '<h2>'+escape(name)+'</h2><section>'
        selected = scores.loc[scores.geography.eq(geography) & scores.subset.isin(['all', 'high35', 'onset35']),
            ['period', 'horizon', 'model', 'subset', 'n', 'dates', 'mae', 'bias', 'coverage', 'width', 'interval_score']]
        html += table(selected)+'</section><section><h3>경보 판단의 미탐·오탐</h3>'
        html += table(alerts.loc[alerts.geography.eq(geography), ['period', 'horizon', 'model', 'rule', 'tp', 'fn', 'fp', 'tn', 'high_dates', 'onset_dates', 'onset_misses', 'recall', 'precision']])+'</section>'
    html += '<h2>경보의 의미와 손실 민감도</h2><p>point_gt35는 점예측이35초과, upper_gt35는 상한이35초과인 단순 경보 규칙입니다. 상한 초과를 고농도 확률로 읽으면 안 됩니다. 미탐과 오탐을 줄이는 정도는 다릅니다. FP+비율×FN의 손실을 비율1·5·10·25·100에서 비교한 decision-sensitivity.json은 설명용 상대비용이며 실제 사업비·건강편익·정책 추천이 아닙니다. 지역·기간별 사건수가 적으면 판단이 불안정합니다.</p>'
    html += '<h2>계산시간</h2><p>CPU6스레드·균등 선택24질의·준비된 모델/입력 기준입니다. 로딩·자료검증·특징 생성·범위 보정·LLM·화면 시간은 제외합니다. 기존 기상 모형은 저장 예측을 사용하므로 이번 실행에서 추론 시간을 측정하지 않았습니다.</p>'
    costs = read(DIRECTORY / 'cost-cheap.json')['records']
    costs += [dict(model='timestral_pm', horizon=int(h), **x['cost']) for h, x in read(DIRECTORY / 'inference.json')['times'].items()]
    html += table(pd.DataFrame(costs)[['horizon', 'model', 'single_median_ms', 'single_p95_ms', 'batch_size', 'batch_median_ms']])
    html += '<h2>실제 관측과 예측</h2><p>사전에 정한 전체 평가 구간2026년1–4월을 표시합니다. 관측과 예측의 차이이며 사업의 감축효과가 아닙니다.</p><img src="observations-2026.png" alt="6지역2026년1–4월 관측과 예측"><h2>검증과 남은 작업</h2><p>원시 예측→과거 보정→점수·경보를 별도 산술로 재생했습니다. 지역별 외부 오염 유입·기상 변화·가스 전구물질·당시 이용 가능한 기상예보와 배출활동을 추가로 확보해야 급상승과 정책 반응을 다룰 수 있습니다. 이번 자료는 연구 보고서이며 대화 서비스의 지역 메뉴나 운영 모델을 변경하지 않았습니다.</p>'
    html += '<pre>'+escape(json.dumps(receipt, ensure_ascii=False, indent=2))+'</pre></html>'
    graph = read(DIRECTORY / 'plot-receipt.json')
    verify(DIRECTORY / 'paired-forecasts.parquet', graph['input_sha256'])
    verify(DIRECTORY / 'paired-forecasts.csv', graph['csv_sha256'])
    verify(DIRECTORY / 'observations-2026.png', graph['image_sha256'])
    verify(__file__, graph['producer_sha256'])
    with (DIRECTORY / 'review.html').open('x', encoding='utf-8', newline='\n') as stream:
        stream.write(html)
    save(DIRECTORY / 'independent-check.json', receipt)
    save(DIRECTORY / 'release-manifest.json', dict(created_at=datetime.now(timezone.utc).isoformat(),
        files={x.name: digest(x) for x in DIRECTORY.iterdir() if x.is_file() and x.name != 'release-manifest.json'},
        audit=receipt, reporter_sha256=digest(__file__)))
    print(receipt, flush=True)


def plot():
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    plt.rcParams['font.family'] = 'Malgun Gothic'
    plt.rcParams['axes.unicode_minus'] = False
    p = protocol(); data = pd.read_csv(DIRECTORY / 'paired-forecasts.csv', dtype={'region': str}, parse_dates=['date'])
    fig, axes = plt.subplots(3, 2, figsize=(15, 11), sharex=True, sharey=True)
    for (region, name), ax in zip(p['regions'].items(), axes.flat):
        part = data.loc[data.region.eq(region) & data.period.eq('2026_Jan_Apr') & data.horizon.eq(1)]
        ts = part.loc[part.model.eq('timestral_pm')].set_index('date').reindex(pd.date_range('2026-01-01', '2026-04-30'))
        hgb = part.loc[part.model.eq('hgb_pm')].set_index('date').reindex(ts.index)
        ax.fill_between(ts.index, ts.lower.to_numpy(float), ts.upper.to_numpy(float), color='#7199b4', alpha=.24, label='Timestral 보정 범위')
        ax.plot(ts.index, ts.observed, color='#173f40', lw=1.3, label='관측')
        ax.plot(ts.index, ts.predicted, color='#347bb5', lw=.9, label='Timestral')
        ax.plot(hgb.index, hgb.predicted, color='#ca7b2d', lw=.8, label='비선형 회귀')
        ax.axhline(35, color='#a44444', lw=.7, ls='--'); ax.set_title(name); ax.grid(alpha=.2)
        ax.tick_params(axis='x', rotation=25)
    axes[0, 0].legend(fontsize=8); fig.supylabel('PM2.5 (㎍/㎥)')
    fig.suptitle('2026년1–4월 · 전날까지 관측 사용 · 후향 예측과 실제 관측', fontsize=14)
    fig.tight_layout()
    target = DIRECTORY / 'observations-2026.png'
    if target.exists():
        raise FileExistsError('Preserve original figure')
    fig.savefig(target, dpi=140); plt.close(fig)
    import platform
    save(DIRECTORY / 'plot-receipt.json', dict(input_sha256=digest(DIRECTORY / 'paired-forecasts.parquet'),
        csv_sha256=digest(DIRECTORY / 'paired-forecasts.csv'),
        image_sha256=digest(target), producer_sha256=digest(__file__), python=platform.python_version(),
        matplotlib=matplotlib.__version__, pandas=pd.__version__, numpy=np.__version__,
        scope='Visualization only in installed plotting environment. Numeric validation is separately run in .venv-policy.'))


def check():
    manifest = read(DIRECTORY / 'release-manifest.json')
    for name, expected in manifest['files'].items():
        verify(DIRECTORY / name, expected)
    assert audit() == manifest['audit']
    class Structure(HTMLParser):
        sections = 0
        forbidden = []
        def handle_starttag(self, tag, attrs):
            if tag == 'section': self.sections += 1
            if tag in ['script', 'iframe']: self.forbidden.append(tag)
    parser = Structure(); parser.feed((DIRECTORY / 'review.html').read_text(encoding='utf-8'))
    assert parser.sections == 14 and not parser.forbidden
    print('PASS: six-region raw/calendar/CQR/score/alert and frozen-weather replay; archive/report structure', manifest['audit'], flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('stage', choices=['plot', 'build', 'check'])
    globals()[parser.parse_args().stage]()
