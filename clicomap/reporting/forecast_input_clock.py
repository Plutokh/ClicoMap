"""Version3 retrospective answers from raw-replayed availability experiments."""
import csv
from datetime import date,timedelta
from html import escape
import io
import json
import pandas as pd

from clicomap.data_access.forecast_input_clock import load,METHODS
from clicomap.planning import forecast_input_clock as clock
from clicomap.planning import forecast_input_clock_focus as focus_contract
from clicomap.planning.documents import fingerprint
from .forecast_review_summary import focused,metric

VERSION='question_forecast_review_v3'
LIMITS=[
    '자료 시점은 가정한 달력 제약입니다. 실제 과거 자료 공개 시각은 확인하지 못했습니다. 대상일T에서 전날까지는T−1, 하루 지연은T−2까지의 관측을 사용합니다.',
    '로컬 학습 종료2024-06-30, 범위 보정2024년7~12월입니다. 2025~2026년은 그 밖의 후향 비교이며 이미 살펴본 자료입니다. Timestral 사전학습 중복은 미확인입니다.',
    '같은 날짜·지역의 입력 시점을 비교하기 위해 관측T와T−1·T−2가 유효한 쌍만 사용합니다. 결측을0이나 인근 관측으로 채우지 않았습니다.',
    '네 방법은PM 단독 모델입니다. 기존 기상 선택 중심·가스 입력·출력부 미세조정과 같은 모델이 아닙니다. 모든 방법·간격에2024년 하반기 보정을 적용했으며 이전 원시 구간 점수와 섞지 않습니다.',
    '회귀는간격별로2024년까지의 자료에 직접 학습한 별도 모델입니다. Timestral은 같은 동결 모델의1·2단계 출력을 사용합니다. 모형 구조·검증 대상·보정 규칙은 같지만 회귀 파라미터까지 동일한 실험은 아닙니다.',
    '목표90%의 경험적 범위입니다. 실제 포함률과 고농도 조건부 포함률은 보장하지 않으며 초과확률90%를 뜻하지 않습니다. 같은 날 여러 구는 독립 사건이 아닙니다.',
    '2026년5~10월 관측은 잠정 일평균입니다. 고농도 사례가 한 날짜에 몰려 있어 이 기간의 포함률로 일반 성능을 단정하지 않습니다.',
    '관측 예측의 오차 비교이며 정책의 인과적 감축량·농도 변화·건강편익 검증이 아닙니다. 기본 예측 모델을 교체하지 않았습니다.',
]


def build(region,start,end,question,*,input_clock,focus=None,display_intent='accuracy'):
    from .forecast_review import score,_region_name
    setting=clock.validate(input_clock)
    if display_intent not in ('accuracy','compute_cost'):raise ValueError('예측 정확도 또는 계산시간 보기 중 선택하세요.')
    if focus is not None:criterion=focus_contract.validate(focus)
    else:
        criterion,_,issues=focus_contract.interpret(question)
        if issues:raise ValueError(next(iter(issues.values())))
    a,b=date.fromisoformat(start),date.fromisoformat(end)
    if a>b:raise ValueError('종료일이 시작일보다 빠릅니다.')
    if a<date(2025,1,1) or b>date(2026,10,31):raise ValueError('자료 시점 비교는2025-01-01~2026-10-31의 후향 자료를 보유합니다. 요청 기간을 잘라 계산하지 않습니다.')
    frame,lineage,cost=load();part=frame.loc[frame.date.between(pd.Timestamp(a),pd.Timestamp(b))]
    if region!='SEOUL25':part=part.loc[part.region.eq(region)]
    if part.empty:raise ValueError('해당 지역·기간의 입력 시점별 예측·관측 쌍이 없습니다. 인근 지역으로 대체하지 않습니다.')
    scores=[];selected=[];daily=[]
    for h in (1,2):
        for model,label in METHODS.items():
            local=part.loc[part.horizon.eq(h)&part.model.eq(model)]
            if local.empty:raise ValueError('같은 대상의 모든 모델·입력 시점이 필요합니다.')
            wanted=focus_contract.mask(local,criterion)
            for subset,mask in [('all',local.observed.notna()),('P80',local.observed.gt(local.training_p80)),('35',local.observed.gt(35)),('onset35',local.observed.gt(35)&local.previous.le(35))]:
                scores.append(dict(horizon=h,model=model,label=label,subset=subset,**score(local,mask)))
            picked=local.loc[wanted]
            selected.append(dict(horizon=h,model=model,label=label,subset='requested',**score(local,wanted),
                over_rate=float(picked.predicted.gt(picked.observed).mean()) if len(picked) else None))
            for row in local.itertuples():
                daily.append(dict(region=row.region,date=row.date.date().isoformat(),horizon=h,model=model,
                    observed=float(row.observed),previous=float(row.previous),training_p80=float(row.training_p80),predicted=float(row.predicted),
                    lower=float(row.lower),upper=float(row.upper),latest_observation_date=(row.date.date()-timedelta(days=h)).isoformat(),
                    selected=bool(wanted.loc[row.Index]),error=float(row.predicted-row.observed),hit=bool(row.lower<=row.observed<=row.upper)))
    ids=part.loc[part.horizon.eq(1)&part.model.eq('timestral_pm')]
    expected=(b-a).days+1
    if region=='SEOUL25':expected*=25
    doc=dict(version=VERSION,region=region,region_name='서울25구' if region=='SEOUL25' else _region_name(region),start=start,end=end,
        input_clock=setting,focus=criterion,display_intent=display_intent,pairs=len(ids),distinct_dates=int(ids.date.nunique()),expected_pairs=expected,missing_pairs=expected-len(ids),
        scores=scores,clock_scores=selected,focus_scores=[s for s in selected if s['horizon']==setting['horizon']],daily=daily,
        lineage=lineage,cost=cost,policy_causal_effect_validated=False,live_forecast=False)
    point=next(s for s in doc['focus_scores'] if s['model']==criterion['reference'])
    baseline=next(s for s in selected if s['horizon']==1 and s['model']==criterion['reference'])
    delta={k:None if point[k] is None else point[k]-baseline[k] for k in ('mae','bias','coverage','width','interval_score')}
    doc['reference_comparison']=dict(selected=point,baseline=baseline,difference=delta)
    summary,metrics=focused(doc,methods=METHODS,criterion_label=focus_contract.label)
    summary=clock.label(setting)+'의 동일 대상 비교입니다. '+summary
    if point['n']:
        if criterion['measure']=='coverage':
            summary+=f" 전날 자료 기준 대비 포함률 차이는{100*delta['coverage']:+.1f}%p입니다."
            metrics=[metric('선택 조건 포함률',100*point['coverage'],'%',METHODS[criterion['reference']]),metric('전날 기준 대비 포함률 차이',100*delta['coverage'],'%p','동일 대상·같은 모델·보정 규칙'),metric('검토 관측',point['n'],'지역·일',str(point['dates'])+'개 날짜')]
        elif criterion['measure']=='error':
            summary+=f" 전날 자료 기준 대비 평균절대오차 차이는{delta['mae']:+.2f}µg/m³입니다."
            metrics=[metric('선택 조건 평균절대오차',point['mae'],'µg/m³',METHODS[criterion['reference']]),metric('전날 기준 대비 오차 차이',delta['mae'],'µg/m³','양수는 악화 · 동일 대상 비교'),metric('실제 관측 포함률',100*point['coverage'],'%','목표90% 범위의 경험적 포함률')]
    if display_intent=='compute_cost':
        measured=next(r for r in cost['records'] if r['model']==criterion['reference'] and r['horizon']==setting['horizon'])
        basis='별도24개 질의 · CPU6스레드 · 준비 입력/모델만 · 질문 기간별 실측시간 아님'
        summary=f"{clock.label(setting)} · {METHODS[criterion['reference']]}의 별도CPU 측정에서1건 중앙 추론시간은{measured['single_median_ms']:.2f}ms,24건 묶음은{measured['batch_median_ms']:.2f}ms입니다. "
        summary+='모델 로딩·자료 검증·입력 준비·구간 보정·LLM·화면 대기는 제외합니다. 이번 질문의 처리시간이나 금전적 운영비가 아닙니다. '
        summary+=f"요청한{doc['region_name']} {start}–{end}의 {focus_contract.label(criterion)} {point['n']}개 관측에 대한 예측 오차는 별도 표에서 함께 비교합니다."
        metrics=[metric('1건 중앙 추론시간',measured['single_median_ms'],'ms',basis),metric('24건 묶음 중앙시간',measured['batch_median_ms'],'ms',basis),metric('요청 기준 평균절대오차',point['mae'],'µg/m³','지정한 지역·기간·관측 조건의 후향 오차')]
    inputs=[dict(label='자료 시점',value=clock.label(setting),unit='',basis='입력 시점 가정 · 역사적 공개 시각 미확인',source='질문·재확인 조건'),
        dict(label='비교 모델',value=METHODS[criterion['reference']],unit='',basis='네PM 단독 모델 · 방법 미지정 시Timestral 기본 보기 · 운영모델 변경 아님',source='동결 연구 원장'),
        dict(label='검토 기준',value=focus_contract.label(criterion),unit='',basis='관측을 기준으로 채점하는 조건',source='질문·이전 조건'),
        dict(label='학습·보정',value='학습2024-06-30까지 / 보정2024년 하반기',unit='',basis='대상 기간과 분리',source='등록 연구 프로토콜')]
    result=dict(kind='forecast_review',title='자료 시점에 따른 과거 예측 비교',summary=summary,metrics=metrics,rows=scores,inputs=inputs,
        document=doc,limitations=LIMITS.copy(),curve=[],adapter_request=dict(question=question,fields=dict(region=region,review_start=start,review_end=end,review_focus=criterion,input_clock=setting,review_display=display_intent)))
    result['seal']=fingerprint(result);return result


def validate_result(result):
    from .forecast_review_change import restore

    d=result['document']
    if d.get('version')!=VERSION:raise ValueError('자료 시점 비교 버전이 다릅니다.')
    expected=build(d['region'],d['start'],d['end'],result['adapter_request']['question'],input_clock=d['input_clock'],focus=d['focus'],display_intent=d['display_intent'])
    if result!=restore(expected,d):raise ValueError('자료 시점·원시 예측·보정·표시 점수가 일치하지 않습니다.')
    return result


def exports(result):
    validate_result(result);d=result['document'];esc=lambda x:escape(str(x),quote=True)
    def table(rows):
        if not rows:return ''
        columns=list(rows[0]);return '<table><tr>'+''.join('<th>'+esc(k)+'</th>' for k in columns)+'</tr>'+''.join('<tr>'+''.join('<td>'+esc(row[k])+'</td>' for k in columns)+'</tr>' for row in rows)+'</table>'
    payload=json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)
    html='<!doctype html><html lang="ko"><meta charset="utf-8"><title>'+esc(result['title'])+'</title><style>body{font:14px/1.6 system-ui;max-width:1400px;margin:32px auto}table{border-collapse:collapse}td,th{padding:6px;border:1px solid #ccc}pre{white-space:pre-wrap}</style><h1>'+esc(result['title'])+'</h1><p>'+esc(result['summary'])+'</p><h2>질문의 조건</h2>'+table(result['inputs'])+'<h2>같은 대상의 입력 시점 비교</h2>'+table(d['clock_scores'])+'<h2>공통 채점 기준</h2>'+table(d['scores'])+'<h2>해석 범위</h2><ul>'+''.join('<li>'+esc(x)+'</li>' for x in result['limitations'])+'</ul><h2>일별 예측·관측</h2>'+table(d['daily'])+'<details><summary>재현 기록</summary><pre>'+esc(payload)+'</pre></details></html>'
    buf=io.StringIO(newline='');writer=csv.DictWriter(buf,fieldnames=list(d['daily'][0]));writer.writeheader();writer.writerows(d['daily'])
    return dict(html=html,json=payload,csv=buf.getvalue().encode('utf-8-sig'))
