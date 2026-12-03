"""Trace the same-region, same-target comparison of two observation cutoffs."""

from datetime import date, timedelta
from math import fsum, isclose

from .worked_model import EquationValue, _n


INTENT = 'clock_accuracy'
TITLE = '관측 시점에 따른 예측 성능'
NOTE = '같은 PM2.5 관측으로 점수를 냈습니다. 관측 입력을 하루 늦춘 후향 실험이며, 당시 실제 자료 입수 시각은 확인되지 않았습니다.'
LABELS = ('전날까지 (T−1)', '이틀 전까지 (T−2)')
DISPLAY = (
    ('mae','평균절대오차','µg/m³',1),
    ('interval_score','구간 점수','점',1),
    ('coverage','범위 포함률','%',100),
)
DETAIL = {
    'range':('width','평균 범위 폭','µg/m³',1),
    'bias':('bias','평균편향','µg/m³',1),
    'underprediction':('under_rate','과소예측 비율','%',100),
    'overprediction':('over_rate','과대예측 비율','%',100),
}


def _sums(rows):
    errors=[row['predicted']-row['observed'] for row in rows]
    return dict(
        mae=fsum(map(abs,errors)),
        coverage=sum(row['lower']<=row['observed']<=row['upper'] for row in rows),
        interval_score=fsum(row['upper']-row['lower']+20*(max(row['lower']-row['observed'],0)+max(row['observed']-row['upper'],0))
                            for row in rows),
        width=fsum(row['upper']-row['lower'] for row in rows),
        bias=fsum(errors),
        under_rate=sum(error<0 for error in errors),
        over_rate=sum(error>0 for error in errors),
    )


def build(document):
    model=document['focus']['reference']
    ledgers={1:{},2:{}}
    for row in document['daily']:
        if row['model'] != model:
            continue
        ledger=ledgers[row['horizon']]
        identity=row['region'],row['date']
        if identity in ledger:
            raise ValueError('같은 지역·대상일·자료 시점의 행이 중복되었습니다.')
        expected=(date.fromisoformat(row['date'])-timedelta(days=row['horizon'])).isoformat()
        if row['latest_observation_date']!=expected:
            raise ValueError('보관 예측의 대상일과 관측 입력 마감이 맞지 않습니다.')
        ledger[identity]=row
    first,second=(ledgers[key] for key in (1,2))
    if not first or first.keys()!=second.keys():
        raise ValueError('같은 모형의 전날·이틀 전 공통 원장이 필요합니다. 다른 모형의 점수로 대체할 수 없습니다.')
    for key,row in first.items():
        if any(row[field]!=second[key][field] for field in ('observed','selected')):
            raise ValueError('동일 대상일의 평가 관측과 채점 조건이 다릅니다.')
    keys=sorted((key for key in first if first[key]['selected']),key=lambda key:(key[1],key[0]))
    totals=[_sums([ledger[key] for key in keys]) for ledger in (first,second)]
    count=len(keys)
    scores={row['horizon']:row for row in document['clock_scores'] if row['model']==model}
    detail=DETAIL.get(document['focus']['measure'])
    metrics=[*DISPLAY,detail] if detail else DISPLAY
    if any(scores[h]['n']!=count or (count and any(
        not isclose(totals[h-1][metric]/count,scores[h][metric],abs_tol=1e-9,rel_tol=1e-9)
        for metric,_,_,_ in metrics)) for h in (1,2)):
        raise ValueError('공통일 재계산과 보관한 채점 수치가 다릅니다.')
    example=None
    if keys:
        key=keys[0]
        example=dict(region=key[0],date=key[1],observed=first[key]['observed'],
                     inputs=[ledger[key]['latest_observation_date'] for ledger in (first,second)])
    return dict(model=model,pairs=count,dates=len({key[1] for key in keys}),totals=totals,example=example,
                measure=document['focus']['measure'])


def _display(report):
    detail=DETAIL.get(report['measure'])
    if report['measure']=='range':
        return (*DISPLAY,detail)
    return (detail,*DISPLAY) if detail else DISPLAY


def _numbers(report, key, scale):
    return [scale*total[key]/report['pairs'] for total in report['totals']]


def table(report):
    rows=[]
    for key,label,unit,scale in _display(report):
        if report['pairs']:
            first,second=_numbers(report,key,scale)
            values=(f'{first:.2f}',f'{second:.2f}',f'{second-first:+.2f}'+(' %p' if unit=='%' else ''))
        else:
            values=('해당 관측 없음','해당 관측 없음','—')
        rows.append({'지표':f'{label} ({unit})',LABELS[0]:values[0],LABELS[1]:values[1],'변화 (T−2 − T−1)':values[2]})
    return rows


def summary(report, region, start, end):
    if not report['pairs']:
        return f'{region} {start}~{end}에 선택한 기준을 만족하는 공통 관측이 없습니다.'
    a,b=_numbers(report,'mae',1)
    c,d=_numbers(report,'interval_score',1)
    e,f=_numbers(report,'coverage',100)
    prefix=f'{region}의 같은 {report["dates"]}일({report["pairs"]}개 지역·일)을 비교했습니다. 관측 입력을 하루 늦추면 '
    primary=_display(report)[0]
    detail=''
    if primary not in DISPLAY:
        key,title,unit,scale=primary
        first,second=_numbers(report,key,scale)
        detail=f'{title} {first:.2f} → {second:.2f} {unit}, '
    return prefix+detail+f'평균절대오차 {a:.2f} → {b:.2f} µg/m³, 구간 점수 {c:.2f} → {d:.2f}, 범위 포함률 {e:.2f}% → {f:.2f}%입니다.'


def columns(document):
    from clicomap.planning.regional_forecast_focus import METHODS, label

    report=document['clock_accuracy']
    n=report['pairs']
    inputs=[EquationValue('지역 · 채점 기간',f"{document['region_name']} · {document['start']}~{document['end']}"),
            EquationValue('같은 모형 · 채점 조건',f"{METHODS[report['model']]} · {label(document['focus'])}"),
            EquationValue('일치한 실제 관측',f"{n}개 지역·일 / {report['dates']}일")]
    if example:=report['example']:
        first,second=example['inputs']
        inputs.append(EquationValue('첫 대상일 · 입력 마감',f"{example['date']} · {first} / {second}"))
    equations=[]
    outputs=[]
    for key,name,unit,scale in _display(report):
        if n:
            first,second=(piece[key] for piece in report['totals'])
            extra=' × 100' if scale==100 else ''
            equations.append(EquationValue(name,f'{_n(first,4)} ÷ {n}{extra} → {_n(second,4)} ÷ {n}{extra}'))
            a,b=_numbers(report,key,scale)
            outputs.append(EquationValue(name,f'{a:.2f} → {b:.2f} {unit}'))
        else:
            outputs.append(EquationValue(name,'채점 기준에 해당하는 공통 관측 없음'))
    if not n:
        equations.append(EquationValue('공통 관측 개수', '0개 · 평균과 포함률 계산 보류'))
    return inputs,equations,outputs
