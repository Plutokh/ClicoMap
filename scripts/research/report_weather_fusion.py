"""Freeze inspectable forecast evidence and independently recheck reported scores.

No fitting, new inference, model selection, or changes to the demo defaults.
Large raw GFS/station files stay local; their public URLs and receipts are sealed
by the collector. The portable replay retains targets, quantiles and fit receipts.
"""
import argparse
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import shutil
import sys

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
DIRECTORY = ROOT / 'data/weather_fusion/2026-11-05'
WORK = ROOT / 'tmp/planning/weather_fusion80'


def digest(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def save(path, value):
    with path.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write('\n')


def independent_metrics(frame):
    """Written against the exported ledger, without the scoring implementation."""
    n = len(frame)
    if n == 0:
        return dict(n=0, dates=0, mae=None, rmse=None, bias=None,
                    under_rate=None, coverage=None, hits=0, width=None, interval_score=None)
    y, point, low, high = (frame[c].to_numpy(float) for c in ('observed', 'predicted', 'lower', 'upper'))
    error = point - y
    hit = (y >= low) & (y <= high)
    penalty = np.where(y < low, low - y, np.where(y > high, y - high, 0.))
    return dict(n=n, dates=int(frame.date.nunique()), mae=float(np.mean(np.abs(error))),
                rmse=float(np.mean(error**2)**.5), bias=float(error.mean()),
                under_rate=float(np.mean(point < y)), coverage=float(np.mean(hit)),
                hits=int(hit.sum()), width=float(np.mean(high-low)),
                interval_score=float(np.mean(high-low+20*penalty)))


def paired_subset(frame, subset):
    if subset == 'all':
        return frame
    if subset == 'P80':
        return frame.loc[frame.observed > frame.training_p80]
    high = frame.observed > 35
    if subset == 'onset35':
        high &= frame.previous <= 35
    elif subset != 'over35':
        raise ValueError('Unknown subset')
    return frame.loc[high]


def check_values(left, right):
    for key, expected in right.items():
        actual = left[key]
        if expected is None:
            if actual is not None:
                raise ValueError('Empty subset is not a measured percentage: '+key)
        elif not np.isclose(actual, expected, atol=1e-9, rtol=1e-12):
            raise ValueError('Independent calculation differs: '+key)


def verify_replay():
    p = read(DIRECTORY/'protocol.json')
    study = read(DIRECTORY/'study.json')
    selected = read(DIRECTORY/'selection.json')
    cal = read(DIRECTORY/'calibration.json')
    replay = DIRECTORY/'replay'
    prep = read(replay/'pm_preparation.json')
    protocol_hash = digest(DIRECTORY/'protocol.json')
    if any(x['protocol_sha256'] != protocol_hash for x in (study, selected, cal)):
        raise ValueError('Protocol identity differs')
    if cal['selection_sha256'] != digest(DIRECTORY/'selection.json') or study['calibration_sha256'] != digest(DIRECTORY/'calibration.json'):
        raise ValueError('Selection/calibration lineage differs')
    ledger = pd.read_parquet(DIRECTORY/'paired_forecasts.parquet')
    if ledger[['period', 'interval_kind', 'model', 'region', 'date']].duplicated().any():
        raise ValueError('Duplicate forecast identity')
    pads = {(r['model'], r['region']): r['padding'] for r in cal['rows']}
    calibrated = {}
    for split in ['calibration', *p['evaluation']['periods'], 'diagnostic']:
        keys = pd.read_parquet(replay/split/'keys.parquet')
        if digest(replay/split/'keys.parquet') != prep['files'][split+'/keys.parquet']:
            raise ValueError('Target identity/observation bytes changed')
        keys['date'] = pd.to_datetime(keys.date)
        for name in p['models']:
            if name == 'persistence':
                quantiles = np.repeat(keys.previous.to_numpy(float)[:, None], 3, axis=1)
            else:
                receipt = read(replay/(name+'_prediction.json'))
                path = replay/split/(name+'_quantiles.npy')
                if digest(path) != receipt['files'][split+'/'+path.name]:
                    raise ValueError('Archived quantile bytes differ')
                levels = receipt['levels']
                indices = [next(i for i, v in enumerate(levels) if abs(v-target) < 1e-9) for target in (.05, .5, .95)]
                quantiles = np.maximum(0, np.load(path)[:, indices].astype(float))
            low, point, high = quantiles.min(1), quantiles[:, 1], quantiles.max(1)
            if split == 'calibration':
                for region, group in keys.groupby('region'):
                    idx = group.index.to_numpy()
                    residual = sorted(max(0., lo-y, y-hi) for y, lo, hi in zip(group.observed, low[idx], high[idx]))
                    rank = int(np.ceil((len(group)+1)*.9))
                    if len(group) < 60:
                        raise ValueError('Insufficient calibration days')
                    calibrated[(name, region)] = residual[rank-1]
                continue
            for kind in ('raw', 'cqr'):
                part = ledger.loc[(ledger.period == split) & (ledger.model == name) & (ledger.interval_kind == kind)]
                if not part[['region', 'date']].reset_index(drop=True).equals(keys[['region', 'date']].reset_index(drop=True)):
                    raise ValueError('Target order/identity differs')
                amount = np.array([pads[name, region] for region in keys.region]) if kind == 'cqr' else np.zeros(len(keys))
                for column, expected in [('observed', keys.observed), ('predicted', point), ('lower', np.maximum(0, low-amount)), ('upper', high+amount)]:
                    if not np.allclose(part[column], expected, atol=1e-10, rtol=0):
                        raise ValueError('Replay forecast differs: '+column)
    if calibrated != pads:
        raise ValueError('Independent calibration rank differs')
    for stat in study['metrics']:
        frame = ledger.loc[(ledger.period == stat['period']) & (ledger.model == stat['model']) & (ledger.interval_kind == stat['interval_kind'])]
        check_values(stat, independent_metrics(paired_subset(frame, stat['subset'])))
    return dict(metrics=len(study['metrics']), pairs_per_method=int(len(ledger)/len(p['models'])/2),
                independent_calibration_ranks=len(pads), no_model_promotion=study['no_model_promotion'])


def archive():
    destination = DIRECTORY/'replay'
    if destination.exists():
        raise FileExistsError('Preserve replay inputs')
    files = [*WORK.glob('*.json'), WORK/'future_features.parquet', WORK/'station_history.parquet',
             *WORK.glob('*/keys.parquet'), *WORK.glob('*/*_quantiles.npy')]
    for path in files:
        target = destination/path.relative_to(WORK)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    print('Archived', len(files), 'target/quantile/provenance files; raw inputs and pickles stay local', flush=True)


def fmt(value, percent=False):
    if value is None:
        return '해당 관측 없음'
    return f'{value:.1%}' if percent else f'{value:.2f}'


def table(rows):
    if not rows:
        return ''
    keys = list(rows[0])
    return '<table><thead><tr>'+''.join('<th>'+escape(k)+'</th>' for k in keys)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+escape(str(r[k]))+'</td>' for k in keys)+'</tr>' for r in rows)+'</tbody></table>'


def report():
    checked = verify_replay()
    p = read(DIRECTORY/'protocol.json')
    study = read(DIRECTORY/'study.json')
    chosen = read(DIRECTORY/'selection.json')['decision']['model']
    bootstrap = read(DIRECTORY/'bootstrap.json')
    runtime = [read(DIRECTORY/('runtime_'+name+'.json')) for name in ('native', 'cheap')]
    headline = []
    for period in p['evaluation']['periods']:
        for name in ('timestral_pm', chosen):
            all_score = next(x for x in study['metrics'] if (x['period'], x['interval_kind'], x['model'], x['subset']) == (period, 'cqr', name, 'all'))
            high = next(x for x in study['metrics'] if (x['period'], x['interval_kind'], x['model'], x['subset']) == (period, 'cqr', name, 'over35'))
            headline.append({'기간': period, '방법': name, '지역·일 / 날짜': f"{all_score['n']} / {all_score['dates']}",
                             '평균절대오차 µg/m³': fmt(all_score['mae']), '전체 포함률': fmt(all_score['coverage'], True),
                             '35 초과 포함 / 관측': f"{high['hits']} / {high['n']} ({high['dates']}일)",
                             '범위 평균 폭': fmt(all_score['width']), '구간 점수 ↓': fmt(all_score['interval_score'])})
    failed = []
    for period in p['evaluation']['periods']:
        item = next(x for x in study['metrics'] if (x['period'], x['interval_kind'], x['model'], x['subset']) == (period, 'cqr', chosen, 'over35'))
        if item['dates'] < 5:
            failed.append(period+': 고농도 날짜 부족')
        else:
            bounds = bootstrap[period]['metrics']
            if bounds['high_coverage']['ci95'][0] < 0 or bounds['interval_score']['ci95'][1] >= 0:
                failed.append(period+': 포함률과 구간 점수의 공동 개선 근거 부족')
    summary = dict(selected_on_2024H1=chosen, promotion=False, promotion_failures=failed, independent_verification=checked,
                   original_protocol_unchanged=True, primary_model_count=len(p['models']), headline=headline,
                   scope='Retrospective conditional forecast, not blind/pretraining-certified/live/causal policy validation')
    save(DIRECTORY/'review.json', summary)
    body = '<h1>복합 질문 검토와 학습 밖 PM2.5 예측 비교</h1><p>2026-11-05 · 결과에 맞춰 날짜·모델·기준을 바꾸지 않은 기상 예보 결합 실험</p>'
    body += '<p class="alert">기상 결합은 일부 평균오차를 줄였지만 고농도 범위 포함률이 모든 기간에서 개선되지는 않았습니다. 기본 모델은 교체하지 않았습니다. 예측 정확도와 정책 감축·농도 반응·건강편익의 인과적 정확도는 별도입니다.</p>'
    body += '<h2>사용자 질문 흐름</h2><p>기존 30개 흐름·110개 발화와 목적별 12개 흐름·42개 발화를 등록했습니다. 월별 예산 증감, 설치·운영 중단, 서로 떨어진 설치 월, 효과 지연, 참여율, 기존 자산, 교부·이월·불용, 지역·기간 재확인, 고농도·급상승 질문을 검토합니다. 마지막 검토는 151/152 발화가 등록 기대에 맞았으며, 기존 자산이 있는 정책의 지연 변경 1건은 적용 범위를 재확인합니다. 실제 LLM API의 정확도 검사로 해석하지 않습니다.</p>'
    body += '<p><a href="../../question_focus_audit/2026-11-05/final.html">목적별 질문·답변 12개 흐름</a> · <a href="../../question_audit/2026-11-05/review.html">복합 정책·예측 질문 30개 흐름</a> · <a href="../../question_audit/2026-11-05/accuracy.csv">기존 화면 모델의 전체 보유 기간 점수</a></p>'
    ui = read(DIRECTORY/'ui-flow.json')
    body += '<h3>현재 화면에서 직접 실행한 후속 질문</h3><p>AI 해석을 끈 별도 검토 탭에서 아래 세 문장을 연속 입력했습니다. 지역과 고농도 조건이 유지되고 결과 탭으로 이동했습니다. 화면의 관측 수·오차·포함 건수를 원본 예측·관측에서 별도로 재계산해 대조했습니다. 아래는 기존 데모의 보정 중심 모델이며 이번 신규 기상 결합 모델의 배포 결과가 아닙니다.</p>'
    body += table([{'질문':r['text'], '계산 기간':r['start']+'~'+r['end'], '관측 조건':r['subset'], '지역·일':r['metrics']['n'], 'MAE':fmt(r['metrics']['mae']), '편향':fmt(r['metrics']['bias']), '범위 포함':str(r['metrics']['hits'])+'/'+str(r['metrics']['n'])} for r in ui['turns']])
    body += '<img src="representative-ui.png" alt="고농도 기준과 기간 변경을 유지한 검토 결과" style="width:100%;height:auto"><p><a href="ui-flow.json">화면·원자료 대조 기록</a></p>'
    body += '<h2>모델 개발에 사용하지 않은 기간의 실제 관측</h2><p>이번 추가 실험은 Ridge·비선형 분위수 회귀를 2023년 91개 날짜에서 학습하고, 2024년 상반기 23개 날짜로 후보를 선택했습니다. 구간은 하반기 92개 날짜 중 구별 84일 이상으로 보정했습니다. Timestral 28M 가중치는 변경하지 않았습니다. 2025년 45일·2026년 38일, 총 2,024개 지역·일을 12개 방법으로 짝지어 채점했습니다. 이미 관측을 살펴본 기간의 후향 검토이며 Timestral 사전학습과의 중복은 미확인입니다.</p>'
    body += '<p>아래 참조는 PM 과거값만 넣은 Timestral과 2024년 상반기에서 선택한 기상 결합 Timestral입니다. 기존 데모의 기상 선택 중심·출력부 학습·가스 회귀와 같은 모델이라는 뜻은 아닙니다. 범위는 각각 90% 목표의 과거 보정값이며 고농도 조건부 포함률을 보장하지 않습니다.</p>'+table(headline)
    body += '<h2>사전에 분리한 급상승 사례</h2><p>2026-05-02 강남구 실제 47µg/m³. 13개 기존 검토 날짜는 위 평가에서 제외해 진단으로만 표시했습니다. 아래 12개 방법 모두 이 관측을 범위에 포함하지 못했습니다. 기상 결합 모델은 중심 20.89, 범위 10.42–45.20µg/m³입니다. 이 날짜를 보고 맞춘 재학습 결과가 아닙니다.</p>'
    ledger = pd.read_parquet(DIRECTORY/'paired_forecasts.parquet')
    event = ledger.loc[(ledger.period == 'diagnostic') & (ledger.interval_kind == 'cqr') & (ledger.date == pd.Timestamp('2026-05-02')) & (ledger.region == '11680')]
    body += table([{'방법':r.model, '관측':fmt(r.observed), '중심':fmt(r.predicted), '하한':fmt(r.lower), '상한':fmt(r.upper)} for r in event.itertuples()])
    body += '<h2>실제 예보 입력과 남은 자료 가정</h2><p>289개 날짜의 GFS 1°·0.25° 격자에서 기압·기온·이슬점·10m 바람 성분·경계층 높이 3,468개 메시지를 확보했습니다. 예측일 전날 06UTC 기점, 예측일 00KST 이전 파일, 09KST 유효 예보만 사용했습니다. 현재 관측을 미래 예보로 바꾸어 넣지 않았습니다. 서울 부근 단일 격자를 공유하며 구별 국지 기상 관측은 아닙니다. 풍속×경계층 높이는 예측 대용지표이며 실제 연직 평균 환기량이나 대기화학 모델이 아닙니다.</p>'
    body += '<p>2026년 4월 이후 GHCNh 출처·품질 표기 변화로 기존 승인 조건을 충족하는 과거 기상값이 크게 줄었습니다. 빈 품질 표시를 양호로 간주하거나 바람 결측을 0으로 채우지 않았습니다. 늦은 2026년 입력의 과거 기상값 약 89%가 미승인/결측입니다. 이 변화가 있는 상태의 성능으로 해석해야 합니다. PM·기상 관측의 실제 공개 시각, 예보 파일의 현지 수신 시각은 미확인입니다. 별도 48시간 지연 실험은 과거 기상만 가리고 PM 공개 지연까지 검증한 것은 아닙니다.</p>'
    body += '<h2>계산 비용</h2><p>동일 CPU 6스레드, 고정 24개 날짜, 예열 2회·반복 3회. 준비된 모델과 입력의 예측 시간입니다. 자료 수집·검증·특징 생성·최초 로딩·LLM·화면 시간을 제외하므로 사용자 대기시간으로 부르지 않습니다.</p>'
    body += table([{'방법':r['model'], '대상':r['mode'], '측정 수':r['n'], '중앙 ms':fmt(r['median_ms']), '95백분위 ms':fmt(r['p95_ms'])} for d in runtime for r in d['summary']])
    body += '<h2>12개 방법의 전체 지표</h2><p>평균오차, 편향, 과소예측 비율, 범위 포함·폭·구간 점수, 관측 수·날짜 수를 함께 제공합니다. 동일 날짜의 여러 구는 독립 고농도 사건이 아닙니다. 2026년 5–10월 등록 외부 날짜에는 35 초과가 없어 고농도 포함률을 평가할 수 없습니다.</p>'
    for period in [*p['evaluation']['periods'], 'diagnostic']:
        body += '<details><summary>'+escape(period)+'</summary>'
        rows = [x for x in study['metrics'] if x['period'] == period and x['interval_kind'] == 'cqr']
        body += table([{'방법':x['model'], '관측 조건':x['subset'], '지역·일 / 날짜':f"{x['n']} / {x['dates']}", 'MAE':fmt(x['mae']), '편향':fmt(x['bias']), '과소예측':fmt(x['under_rate'], True), '포함률':fmt(x['coverage'], True), '폭':fmt(x['width']), '구간 점수':fmt(x['interval_score'])} for x in rows])+'</details>'
    body += '<h2>자료·계산 연결 및 재현</h2><p>예보 수집 → 독립 바이너리·수치 재검사 → 입력 고정 → 2023년 학습 → 2024년 상반기 선택 → 하반기 범위 보정 → 외부 기간 채점 순서입니다. 원시·보정 범위와 각 단계 해시를 보존했습니다. <code>report_weather_fusion.py check</code>가 기록된 분위수에서 범위·보정 순위·384개 점수를 별도 산식으로 재계산합니다.</p><ul>'
    for name in ('protocol.json', 'selection.json', 'calibration.json', 'metrics.csv', 'bootstrap.json', 'paired_forecasts.parquet', 'runtime_native.json', 'runtime_cheap.json', 'source_review_412.json', 'review.json'):
        body += '<li><a href="'+name+'">'+name+'</a></li>'
    body += '</ul><p>NOAA 예보·관측 출처: <a href="https://www.ncei.noaa.gov/products/weather-climate-models/global-forecast">GFS</a> · <a href="https://www.ncei.noaa.gov/products/global-historical-climatology-network-hourly">GHCNh</a>. 모형: <a href="https://github.com/mistralai/timestral/">Timestral</a> · <a href="https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.HistGradientBoostingRegressor.html">분위수 회귀</a> · <a href="https://arxiv.org/abs/1905.03222">CQR 방법론</a>.</p>'
    html = '<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>질문·학습 밖 기상 결합 검토</title><style>body{max-width:1320px;margin:32px auto;padding:0 20px;font:15px/1.7 system-ui;color:#153f42;background:#f5f8f7}table{border-collapse:collapse;width:100%;background:white;font-size:13px;margin:20px 0}th,td{border:1px solid #d0dfda;padding:8px;text-align:left}th{background:#dfede8}.alert{padding:16px;background:#fff0d6;color:#724c0e}details{background:white;border:1px solid #d0dfda;padding:14px;margin:12px 0}summary{cursor:pointer;font-weight:bold}a{color:#006962}code{overflow-wrap:anywhere}</style>'+body+'</html>'
    with (DIRECTORY/'review.html').open('x', encoding='utf-8', newline='\n') as stream:
        stream.write(html)
    files = {path.relative_to(DIRECTORY).as_posix():digest(path) for path in DIRECTORY.rglob('*') if path.is_file() and path.name != 'artifacts.json'}
    code = [*ROOT.glob('scripts/research/*weather_fusion.py'), ROOT/'scripts/research/check_weather_fusion_control.py', ROOT/'scripts/research/collect_gfs_fusion_inputs.py', ROOT/'scripts/research/seal_gfs_fusion_inputs.py', *ROOT.glob('clicomap/research_validation/*fusion*.py')]
    save(DIRECTORY/'artifacts.json', dict(version='weather_fusion_replay_v1', files=files,
         code={path.relative_to(ROOT).as_posix():digest(path) for path in code},
         excluded='Local raw GRIB/station payloads, prepared large repeated arrays and trained pickle files. Public source receipts/hashes retained; these are needed to rerun collection/inference, but not score replay.'))
    print('Report and byte-preserving replay frozen:', checked, flush=True)


def check():
    manifest = read(DIRECTORY/'artifacts.json')
    for base, entries in ((DIRECTORY, manifest['files']), (ROOT, manifest['code'])):
        for relative, expected in entries.items():
            if digest(base/relative) != expected:
                raise ValueError('Frozen artifact changed: '+relative)
    print('Independent weather-fusion replay PASS', verify_replay(), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('stage', choices=['archive', 'report', 'check'])
    args = parser.parse_args()
    globals()[args.stage]()
