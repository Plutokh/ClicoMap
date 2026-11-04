"""Question-scoped scores from archived, locally out-of-fit predictions."""
import csv
from datetime import date
from html import escape
import io
import json

import numpy as np
import pandas as pd

from clicomap.data_access.forecast_review import METHODS,load
from clicomap.planning.documents import fingerprint

LIMITS=[
    '로컬 학습·모델 선택·구간 보정은2024년까지입니다. 2025~2026년은 그 밖의 관측 비교입니다. 이미 평가한 기간의 후향 재검토이며 처음 보는 블라인드 검증은 아닙니다.',
    'Timestral 사전학습 자료와의 중복은 확인하지 못했습니다. 실제 자료 공개 시각도 검증하지 못해 운영 당시 사용 가능했던 실시간 예보라고 주장하지 않습니다.',
    '2026년5~10월 관측은 잠정 일평균입니다. 같은 날짜의 여러 구는 독립 사건이 아니며 고농도 관측이 적으면 포함률이 불안정합니다.',
    '기존 중심은2025년·2026년1~4월에는 기존 기상 선택 모델, 2026년5~10월에는 전일 농도 대용값입니다. 기간별 중심을 구분하며 새 기본 모델을 선정하지 않습니다.',
    '목표90% 범위의 실제 포함률을 채점합니다. 고농도 확률90%를 뜻하지 않으며 단일 날짜의 오차로 장기 정확도를 인증하지 않습니다.',
    '관측 농도 예측의 오차이며 정책의 인과적 감축량·건강편익 검증이 아닙니다. 정책 없이/시행했을 때의 비교 근거가 따로 필요합니다.',
]


def score(part,mask):
    p=part.loc[mask];n=len(p)
    if not n:return dict(n=0,dates=0,mae=None,rmse=None,bias=None,under_rate=None,coverage=None,hits=0,width=None,interval_score=None)
    y=p.observed.to_numpy(float);point=p.predicted.to_numpy(float);low=p.lower.to_numpy(float);high=p.upper.to_numpy(float)
    error=point-y;hits=int(((low<=y)&(y<=high)).sum())
    return dict(n=n,dates=int(p.date.nunique()),mae=float(abs(error).mean()),rmse=float(np.sqrt((error**2).mean())),
        bias=float(error.mean()),under_rate=float((error<0).mean()),coverage=hits/n,hits=hits,width=float((high-low).mean()),
        interval_score=float((high-low+20*np.maximum(low-y,0)+20*np.maximum(y-high,0)).mean()))


def build(region,start,end,question):
    start=date.fromisoformat(start);end=date.fromisoformat(end)
    if start>end:raise ValueError('종료일이 시작일보다 빠릅니다. 비교 기간을 다시 확인해 주세요.')
    if start<date(2025,1,1) or end>date(2026,10,31):
        raise ValueError('학습·선택·구간 보정 밖 비교는2025-01-01~2026-10-31만 보유합니다. 요청 기간을 잘라서 대신 계산하지 않습니다.')
    frame,lineage=load()
    take=frame.region.eq(region) if region!='SEOUL25' else pd.Series(True,index=frame.index)
    part=frame.loc[take&frame.date.between(pd.Timestamp(start),pd.Timestamp(end))]
    if part.empty:raise ValueError('해당 지역·기간의 검증된 예측·관측 쌍이 없습니다. 인근 지역으로 대신 채점하지 않습니다.')
    name='서울25구' if region=='SEOUL25' else _region_name(region)
    scores=[];days=[]
    for key,label in METHODS.items():
        local=part.loc[part.model.eq(key)]
        if local.empty:raise ValueError('같은 대상에 대한 모든 비교 모델의 기록이 필요합니다.')
        for subset,mask in [('all',pd.Series(True,index=local.index)),('P80',local.observed.gt(local.training_p80)),('35',local.observed.gt(35)),('onset35',local.observed.gt(35)&local.previous.le(35))]:
            scores.append(dict(model=key,label=label,subset=subset,**score(local,mask)))
        for row in local.itertuples():
            days.append(dict(region=row.region,date=row.date.date().isoformat(),model=key,observed=float(row.observed),
                predicted=float(row.predicted),lower=float(row.lower),upper=float(row.upper),training_p80=float(row.training_p80),
                previous=float(row.previous),center_kind=row.center_kind,error=float(row.predicted-row.observed),hit=bool(row.lower<=row.observed<=row.upper)))
    ids=part.loc[part.model.eq('hybrid_raw')];regions=int(frame.region.nunique()) if region=='SEOUL25' else 1;expected=((end-start).days+1)*regions
    doc=dict(version='question_forecast_review_v1',region=region,region_name=name,start=start.isoformat(),end=end.isoformat(),
        pairs=len(ids),distinct_dates=int(ids.date.nunique()),expected_pairs=expected,missing_pairs=expected-len(ids),
        scores=scores,daily=days,lineage=lineage,policy_causal_effect_validated=False,live_forecast=False)
    base=next(s for s in scores if s['model']=='hybrid_cqr' and s['subset']=='all')
    summary=f"{name} {start}~{end} 학습·보정 밖 과거 비교 {len(ids):,}개 지역·일입니다. 기존 중심·보정 범위의 평균 절대오차 {base['mae']:.2f}µg/m³, 실제 포함률 {base['coverage']:.1%}입니다. 이미 평가한 기간의 후향 검토이며 현재 예보·정책효과 검증이 아닙니다."
    if doc['missing_pairs']:summary+=f" 유효 예측·관측 쌍이 없는 {doc['missing_pairs']:,}개 지역·일은 채점하지 않았습니다."
    result=dict(kind='forecast_review',title='학습 밖 기간의 예측·관측 검토',summary=summary,metrics=[
        dict(label='예측·관측 쌍',value=len(ids),unit='지역·일',basis='같은 대상의7개 방법을 비교'),
        dict(label='기존 보정 평균오차',value=base['mae'],unit='µg/m³',basis='평균 절대오차'),
        dict(label='기존 보정 실제 포함률',value=100*base['coverage'],unit='%',basis='목표90% 범위의 실제 관측 포함')],
        rows=scores,inputs=[dict(label=k,value=v,unit='',basis='기록된 로컬 학습 경계',source='동결 연구 입력·예측 원장') for k,v in
            [('출력부 학습','2018~2023'),('출력부 선택','2024년1~6월'),('비선형 회귀 학습 종료','2024-06-30'),('구간 보정','2024년7~12월'),('요청 기간',str(start)+'~'+str(end))]],
        document=doc,limitations=LIMITS.copy(),curve=[],adapter_request=dict(question=question,fields=dict(region=region,review_start=str(start),review_end=str(end))))
    result['seal']=fingerprint(result);return result


def _region_name(region):
    from clicomap.data_access.paths import DataPaths
    geo=json.loads(DataPaths.from_environment().boundary.read_text(encoding='utf-8'))
    for feature in geo['features']:
        p=feature['properties']
        if p['sgg_code']==region:return p['sido_name']+' '+p['sgg_short_name']
    raise ValueError('지역 식별자를 확인하세요.')


def validate_result(result):
    d=result['document'];expected=build(d['region'],d['start'],d['end'],result['adapter_request']['question'])
    if expected!=result:raise ValueError('예측 오차·포함률·원시 관측 원장과 표시 결과가 다릅니다.')
    return result


def exports(result):
    validate_result(result);d=result['document'];esc=lambda v:escape(str(v),quote=True)
    def table(rows):
        if not rows:return ''
        keys=list(rows[0]);return '<table><tr>'+''.join('<th>'+esc(k)+'</th>' for k in keys)+'</tr>'+''.join('<tr>'+''.join('<td>'+esc(r[k])+'</td>' for k in keys)+'</tr>' for r in rows)+'</table>'
    payload=json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)
    html='<!doctype html><html lang="ko"><meta charset="utf-8"><title>'+esc(result['title'])+'</title><style>body{font:14px/1.6 system-ui;max-width:1300px;margin:32px auto}table{border-collapse:collapse}td,th{padding:7px;border:1px solid #ccc}pre{white-space:pre-wrap}</style><h1>'+esc(result['title'])+'</h1><p>'+esc(result['summary'])+'</p>'+table(d['scores'])+'<h2>범위와 한계</h2><ul>'+''.join('<li>'+esc(x)+'</li>' for x in result['limitations'])+'</ul><h2>일별 예측·관측</h2>'+table(d['daily'])+'<details><summary>재현 기록</summary><pre>'+esc(payload)+'</pre></details></html>'
    buf=io.StringIO(newline='');writer=csv.DictWriter(buf,fieldnames=list(d['daily'][0]));writer.writeheader();writer.writerows(d['daily'])
    return dict(html=html,json=payload,csv=buf.getvalue().encode('utf-8-sig'))
