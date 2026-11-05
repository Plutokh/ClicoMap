"""Independent matched-data checks, distinct from published validation claims."""
from datetime import date
import math
from statistics import mean

from .impact_contract import number, text


def metrics(observed, modeled):
    if len(observed)!=len(modeled) or not observed:
        raise ValueError('대조할 두 자료의 길이가 다릅니다.')
    for value in observed+modeled:number(value,'관측·모사',-5000,5000)
    errors=[m-o for o,m in zip(observed,modeled)]
    denominator=sum(observed)
    observed_mean, modeled_mean = mean(observed), mean(modeled)
    xo=[o-observed_mean for o in observed];xm=[m-modeled_mean for m in modeled]
    correlation_denominator=math.sqrt(sum(x*x for x in xo)*sum(x*x for x in xm))
    return dict(n=len(observed),mean_bias=mean(errors),mae=mean([abs(e) for e in errors]),
        rmse=math.sqrt(mean([e*e for e in errors])),
        nmb_pct=100*sum(errors)/denominator if denominator>0 else None,
        nme_pct=100*sum(abs(e) for e in errors)/denominator if denominator>0 else None,
        r=sum(o*m for o,m in zip(xo,xm))/correlation_denominator if correlation_denominator>0 else None)


def temporal_station_validation(records, *, unit, source, minimum_days=60):
    """Each row is an independently paired station/day. No silent inner join.

    Raw pairs must be supplied; published regional averages are not raw pairs.
    A later holdout and minimum-day rule are engineering screening requirements,
    not proof of policy causality or a universal regulatory standard.
    """
    text(source,'검증 자료 출처')
    if unit!='ug_m3' or type(minimum_days) is not int or not 2<=minimum_days<=366:
        raise ValueError('PM2.5 단위 또는 검증기간 기준을 확인하세요.')
    if not isinstance(records,list) or not 2<=len(records)<=2_000_000:
        raise ValueError('동일 측정소·날짜의 관측/모사 쌍이 필요합니다.')
    seen=set();training=[];holdout=[]
    for row in records:
        if set(row)!=set('station region date observed modeled split'.split()):
            raise ValueError('측정소·권역·날짜·관측·모사·분리 항목을 확인하세요.')
        for k in ('station','region'):text(row[k],k)
        stamp=date.fromisoformat(row['date'])
        if stamp.isoformat()!=row['date']:raise ValueError('날짜 형식이 일치하지 않습니다.')
        key=(row['station'],stamp)
        if key in seen:raise ValueError('학습/검증 중복 또는 중복 측정소·날짜입니다.')
        seen.add(key)
        for k in ('observed','modeled'):number(row[k],k,0,5000)
        if row['split']=='calibration':training.append(stamp)
        elif row['split']=='holdout':holdout.append(row)
        else:raise ValueError('calibration 또는 holdout으로 자료를 구분하세요.')
    if not training or not holdout or min(date.fromisoformat(r['date']) for r in holdout)<=max(training):
        raise ValueError('시간 보류 검증은 모든 보정일 이후의 별도 날짜를 사용해야 합니다.')
    result=[]
    for region in sorted({r['region'] for r in holdout}):
        part=[r for r in holdout if r['region']==region]
        stats=metrics([r['observed'] for r in part],[r['modeled'] for r in part])
        days=len({r['date'] for r in part})
        enough=days>=minimum_days
        passed=(enough and stats['nmb_pct'] is not None and stats['r'] is not None
                and abs(stats['nmb_pct'])<30 and stats['nme_pct']<50 and stats['r']>.40)
        result.append(dict(region=region,days=days,stations=len({r['station'] for r in part}),
            **stats,sufficient_days=enough,screening_criteria_passed=bool(passed)))
    return dict(scope='baseline_PM2.5_temporal_holdout_at_stations',source=source,unit=unit,
        calibration_end=max(training).isoformat(),minimum_days=minimum_days,regions=result,
        policy_effect_validated=False,health_outcomes_validated=False)
