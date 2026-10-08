"""Chronological one-day PM2.5 hindcast benchmark, never a policy response model."""
import numpy as np
import pandas as pd

WEATHER = ('wind_speed_mean_ms', 'pblh_m', 'precipitation_mm', 'temperature_2m_c')
VERSION = 'normal_context_hindcast_v1'


def features(daily, weather):
    """All measurement inputs precede the target day; missing calendar days stay gaps."""
    obs = daily[['date', 'pm25']].copy()
    obs['date'] = pd.to_datetime(obs.date)
    if obs.date.duplicated().any() or obs.date.isna().any():
        raise ValueError('하루 한 관측 기록이 필요합니다.')
    dates = pd.date_range(obs.date.min(), obs.date.max())
    frame = obs.set_index('date').reindex(dates)
    frame['pm25'] = pd.to_numeric(frame.pm25, errors='coerce').where(lambda x: np.isfinite(x) & x.ge(0))
    x = pd.DataFrame(index=dates)
    for lag in (1, 2, 7):
        x[f'pm_lag_{lag}'] = frame.pm25.shift(lag)
    for length in (7, 30):
        x[f'pm_prior_mean_{length}'] = frame.pm25.shift(1).rolling(length, min_periods=length).mean()
    phase = 2*np.pi*(dates.dayofyear.to_numpy()-1)/365.25
    for harmonic in (1, 2):
        x[f'season_sin_{harmonic}'] = np.sin(phase*harmonic)
        x[f'season_cos_{harmonic}'] = np.cos(phase*harmonic)
    x['weekend'] = (dates.dayofweek >= 5).astype(float)
    if not weather.empty:
        met = weather.copy()
        met['date'] = pd.to_datetime(met.date)
        if met.date.duplicated().any() or met.date.isna().any():
            raise ValueError('하루 한 기상 기록이 필요합니다.')
        met = met.set_index('date').reindex(dates)
        for field in WEATHER:
            if field in met:
                values = pd.to_numeric(met[field], errors='coerce').replace([np.inf, -np.inf], np.nan)
                if field != 'temperature_2m_c':
                    values = values.where(values.ge(0))
                x[field+'_lag_1'] = values.shift(1)
    return frame, x


def _ridge(train_x, train_y, predict_x, alpha):
    # Imputation/standardisation are learned only in the fit block.
    medians = train_x.median().fillna(0.)
    fit = train_x.fillna(medians).to_numpy()
    query = predict_x.fillna(medians).to_numpy()
    mean, scale = fit.mean(axis=0), fit.std(axis=0)
    scale[scale < 1e-12] = 1.
    fit = np.column_stack([np.ones(len(fit)), (fit-mean)/scale])
    query = np.column_stack([np.ones(len(query)), (query-mean)/scale])
    penalty = np.eye(fit.shape[1])*alpha
    penalty[0,0] = 0.
    coefficients = np.linalg.solve(fit.T@fit+penalty, fit.T@train_y.to_numpy())
    return np.maximum(0., query@coefficients)


def _metrics(observed, predicted):
    residual = np.asarray(predicted)-np.asarray(observed)
    return dict(count=len(residual), mae=float(np.abs(residual).mean()),
                rmse=float(np.sqrt((residual**2).mean())), bias=float(residual.mean())) if len(residual) else dict(count=0,mae=None,rmse=None,bias=None)


def evaluate(daily, weather, *, fit_end='2023-12-31', validation_end='2024-12-31', test_end='2025-12-31'):
    frame, x = features(daily, weather)
    fit_end, validation_end, test_end = map(pd.Timestamp, (fit_end, validation_end, test_end))
    if not fit_end < validation_end < test_end:
        raise ValueError('학습→선택→평가의 시간 순서를 확인하세요.')
    eligible = frame.pm25.notna() & x.pm_lag_1.notna()
    fit = eligible & (frame.index <= fit_end)
    validation = eligible & (frame.index > fit_end) & (frame.index <= validation_end)
    test = eligible & (frame.index > validation_end) & (frame.index <= test_end)
    if fit.sum() < 365 or validation.sum() < 90 or test.sum() < 90:
        raise ValueError('학습 365일·선택 90일·독립 평가 90일 이상의 유효 기록이 필요합니다.')
    trials = []
    for alpha in (.1, 1., 10., 100.):
        predicted = _ridge(x.loc[fit], frame.pm25.loc[fit], x.loc[validation], alpha)
        trials.append(dict(alpha=alpha, **_metrics(frame.pm25.loc[validation], predicted)))
    selected = min(trials, key=lambda r: (r['mae'],r['alpha']))['alpha']
    # Freeze the selected alpha, then refit through validation before one final test.
    refit = fit | validation
    forecast = _ridge(x.loc[refit], frame.pm25.loc[refit], x.loc[test], selected)
    result = pd.DataFrame(dict(date=frame.index[test], observed=frame.pm25.loc[test].to_numpy(),
        persistence=x.pm_lag_1.loc[test].to_numpy(), ridge=forecast))
    ordinary_cutoff = float(frame.pm25.loc[fit].quantile(.8))
    groups = {'all': np.ones(len(result), dtype=bool),
              'ordinary_training_p80': result.observed.to_numpy() <= ordinary_cutoff,
              'above_training_p80': result.observed.to_numpy() > ordinary_cutoff}
    for name, months in [('winter',[12,1,2]),('spring',[3,4,5]),('summer',[6,7,8]),('autumn',[9,10,11])]:
        groups[name] = result.date.dt.month.isin(months).to_numpy()
    metrics = [dict(group=group, model=model, **_metrics(result.loc[mask,'observed'], result.loc[mask,model]))
               for group,mask in groups.items() for model in ('persistence','ridge')]
    return dict(version=VERSION, selected_alpha=selected, validation_trials=trials,
        fit_end=fit_end.date().isoformat(), validation_end=validation_end.date().isoformat(), test_end=test_end.date().isoformat(),
        fit_count=int(fit.sum()), validation_count=int(validation.sum()), test_count=int(test.sum()),
        feature_columns=list(x), ordinary_cutoff_ug_m3=ordinary_cutoff, metrics=metrics,
        interpretation='retrospective_one_day_background_hindcast_not_policy_effect',
        production_enabled=False, input_availability_verified=False,
        limitations=[
            '최종확정 관측·재분석 기상의 전일 값을 사용한 과거 재현 평가입니다. 당시 발표 시각·실제 예측 시점 가용성은 검증하지 않았습니다.',
            '운영 예보에는 당시 발표된 잠정 관측과 기상 예보 원본이 추가로 필요합니다. 이 결과를 미래 농도 예측으로 표시하지 않습니다.',
            '정책 변수·독립 CMAQ 감축 시나리오가 없으므로 차량·사업장 정책 적용 후 농도 반응을 검증하지 않습니다.',
            '일상 구간은 학습기간 농도의 80백분위수 이하입니다. 건강·규제 기준이나 허용 오차 기준이 아닙니다.',
            '평가 구간은 실제 관측 농도로 나눈 사후 성능 표입니다. 예측 시점에 일상·고농도 구간을 식별하는 능력을 검증한 것은 아닙니다.',
            '기준 모델은 전일 농도 유지입니다. 기존 앱의 다른 모델보다 정확하다는 비교는 수행하지 않았습니다.',
        ]), result
