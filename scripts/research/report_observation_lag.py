"""Independent numeric audit and a readable report for the fixed lag experiment."""
import argparse
from datetime import datetime,timezone
from html import escape
from html.parser import HTMLParser
import json
import math
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from scripts.research.compare_observation_lag import DIRECTORY,WORK,digest,read,save,verify,preparation


def independent_check():
    """Do not call producer score, mask, padding or product reporting helpers."""
    p,prep=preparation();study=read(DIRECTORY/'study.json')
    verify(DIRECTORY/'registered-experiment.txt',p['producer_sha256'])
    for leaf,expected in study['files'].items():verify(DIRECTORY/leaf,expected)
    for name,expected in {**prep['sources'],**prep['dependencies']}.items():verify(ROOT/name,expected)
    raw=pd.read_parquet(DIRECTORY/'cheap_raw.parquet');ledger=pd.read_parquet(DIRECTORY/'paired_forecasts.parquet')
    if ledger.duplicated(['region','date','horizon','model']).any():raise ValueError('Duplicate score row')
    maximum=0.;checked=0
    reference=None
    for (h,model),part in ledger.groupby(['horizon','model']):
        part=part.sort_values(['region','date']).reset_index(drop=True)
        identity=part[['region','date','observed','previous','training_p80','period']]
        if reference is None:reference=identity
        else:pd.testing.assert_frame_equal(reference,identity)
        assert part.date.min()>pd.Timestamp(p['calibration'][1])
        source=raw.loc[raw.horizon.eq(h)].reset_index(drop=True)
        if model=='timestral_pm':
            verify(WORK/f'timestral_h{h}.npy',study['inference']['files'][f'timestral_h{h}.npy'])
            q=np.load(WORK/f'timestral_h{h}.npy')
        elif model=='hgb_pm':q=source[['q05','q50','q95']].to_numpy()
        else:q=np.repeat(source[['ridge' if model=='ridge_pm' else 'persistence']].to_numpy(),3,axis=1)
        assert len(source)==len(q)
        for region,group in source.groupby('region'):
            ids=group.index.to_numpy();cal=ids[source.loc[ids,'split'].eq('calibration')];test=ids[source.loc[ids,'split'].eq('evaluation')]
            y=source.loc[cal,'observed'].to_numpy();lo=q[cal].min(axis=1);hi=q[cal].max(axis=1)
            ordered=sorted(max(float(a-b),float(c-a),0.) for a,b,c in zip(y,hi,lo))
            rank=math.ceil((len(ordered)+1)*.9);radius=ordered[rank-1]
            expected=source.loc[test,['region','date']].assign(predicted=q[test,1],lower=np.maximum(0,q[test].min(axis=1)-radius),upper=q[test].max(axis=1)+radius)
            matched=part.loc[part.region.eq(region)].merge(expected,on=['region','date'],suffixes=('_actual','_expected'),validate='one_to_one')
            for field in ('predicted','lower','upper'):
                delta=float(np.max(np.abs(matched[field+'_actual']-matched[field+'_expected'])));maximum=max(maximum,delta)
                assert delta<1e-9,(h,model,region,field,delta)
            checked+=len(matched)
    for s in study['scores']:
        f=ledger.loc[ledger.period.eq(s['period'])&ledger.horizon.eq(s['horizon'])&ledger.model.eq(s['model'])]
        if s['subset']=='high35':f=f.loc[f.observed>35]
        elif s['subset']=='P80':f=f.loc[f.observed>f.training_p80]
        elif s['subset']=='onset35':f=f.loc[(f.observed>35)&(f.previous<=35)]
        assert s['n']==len(f) and s['dates']==f.date.nunique()
        if not len(f):
            assert all(s[k] is None for k in ('mae','rmse','bias','coverage','width','interval_score'));continue
        y=f.observed.to_numpy();point=f.predicted.to_numpy();low=f.lower.to_numpy();high=f.upper.to_numpy();error=point-y
        hits=int(((low<=y)&(y<=high)).sum())
        values=dict(mae=float(abs(error).mean()),rmse=float(np.sqrt(np.square(error).mean())),bias=float(error.mean()),under_rate=float((error<0).mean()),
            over_rate=float((error>0).mean()),hits=hits,coverage=hits/len(f),width=float((high-low).mean()),
            interval_score=float(np.mean(high-low+20*np.clip(low-y,0,None)+20*np.clip(y-high,0,None))))
        for key,value in values.items():
            delta=abs(value-s[key]);maximum=max(maximum,delta);assert delta<1e-8,(s['period'],s['model'],key)
    keys=pd.read_parquet(WORK/'keys.parquet');h1=raw.loc[raw.horizon.eq(1)].reset_index(drop=True)
    from scripts.research.compare_pm_autoregressive import panel
    observations,_,_=panel();history={str(r):f.set_index('date').pm25 for r,f in observations.groupby('sgg_code')}
    sample=np.linspace(0,len(keys)-1,96,dtype=int)
    for h in p['horizons']:
        x=pd.read_parquet(WORK/f'features_h{h}.parquet');contexts=np.load(WORK/f'contexts_h{h}.npy',mmap_mode='r')
        for i in sample:
            row=keys.iloc[i];t=pd.Timestamp(row.date);y=history[str(row.region)]
            days=pd.date_range(t-pd.Timedelta(days=h+95),t-pd.Timedelta(days=h))
            np.testing.assert_allclose(contexts[i],y.reindex(days),rtol=1e-6,atol=1e-5,equal_nan=True)
            assert abs(x.iloc[i].lag_1-y.loc[t-pd.Timedelta(days=h)])<1e-9
            assert abs(x.iloc[i].weekday_sin-np.sin(2*np.pi*t.dayofweek/7))<1e-10
        for path in (WORK/f'train_h{h}').glob('*.parquet'):
            train=pd.read_parquet(path);assert train.date.max()<=pd.Timestamp(p['train_end'])
    archive=pd.read_parquet(ROOT/'data/timestral_covariates/2026-11-04/raw_quantiles.parquet')
    archive=archive.loc[archive.variant.eq('pm_only'),['region','date','observed','q05','q50','q95']]
    a=keys.merge(archive,on=['region','date'],validate='one_to_one',suffixes=('','_archive'))
    np.testing.assert_allclose(a.observed,a.observed_archive,rtol=0,atol=1e-10)
    np.testing.assert_array_equal(np.load(WORK/'timestral_h1.npy'),a[['q05','q50','q95']].to_numpy())
    assert not study['default_changed'] and not study['blind_validation'] and not study['policy_causal_effect_validated']
    return dict(verified=True,checked_prediction_rows=checked,checked_score_rows=len(study['scores']),maximum_numeric_difference=maximum,
        sampled_clock_cases_per_horizon=len(sample),evaluation_pairs=len(reference),dates=int(reference.date.nunique()),expected_pairs=25*669,
        missing_or_unpaired_cases=25*669-len(reference),calibration_pairs=int(keys.split.eq('calibration').sum()),actual_llm_calls=0)


def bootstrap_high35():
    from clicomap.research_validation.pm_autoregressive import date_block_comparison
    p,_=preparation();ledger=pd.read_parquet(DIRECTORY/'paired_forecasts.parquet');contrasts=[]
    # Same registered subset and block procedure; make its cut explicit instead of P80.
    for period,part in ledger.groupby('period'):
        part=part.copy();part['training_p80']=35.;part['model']=part.model+'_h'+part.horizon.astype(str)
        pairs=[(m+'_h2',m+'_h1') for m in p['models']]+[(m+'_h'+str(h),'hgb_pm_h'+str(h)) for h in p['horizons'] for m in ('timestral_pm','ridge_pm','persistence')]
        for candidate,reference in pairs:
            contrasts.append(dict(period=period,high_subset='observed>35',**date_block_comparison(part,candidate,reference,
                repeats=p['bootstrap']['repeats'],block=p['bootstrap']['block_days'],seed=p['bootstrap']['seed'])))
    save(DIRECTORY/'contrasts-high35.json',dict(note='Explicit35ug/m3 version of the registered subset/block comparison. Original contrasts.json uses frozen districtP80; preserved separately. No model tuning or selection.',contrasts=contrasts))


def build():
    audit=independent_check();save(DIRECTORY/'independent-check.json',audit)
    bootstrap_high35();study=read(DIRECTORY/'study.json');questions=read(DIRECTORY/'questions-release.json')
    assert questions['passed_flows']==questions['flows'] and questions['passed_turns']==questions['turns']
    labels={'persistence':'최신 관측 유지','ridge_pm':'PM 선형 회귀','hgb_pm':'PM 비선형 분위수 회귀','timestral_pm':'Timestral28M PM 단독'}
    def fmt(value):return '해당 관측 없음' if value is None else f'{value:,.2f}'
    def table(scores):
        html='<table><tr><th>기간</th><th>방법</th><th>최신 자료</th><th>지역·일/날짜</th><th>MAE</th><th>편향</th><th>범위 포함</th><th>평균 폭</th><th>구간 점수</th></tr>'
        for s in scores:
            cells=[s['period'],labels[s['model']],'전날까지' if s['horizon']==1 else '이틀 전까지',f"{s['n']}/{s['dates']}",fmt(s['mae']),fmt(s['bias']),f"{s['hits']}/{s['n']} ({100*s['coverage']:.1f}%)" if s['n'] else '해당 관측 없음',fmt(s['width']),fmt(s['interval_score'])]
            html+='<tr>'+''.join('<td>'+escape(str(v))+'</td>' for v in cells)+'</tr>'
        return html+'</table>'
    html='<!doctype html><html lang="ko"><meta charset="utf-8"><title>복합 질문과 학습 밖 예측 검증</title><style>body{font:15px/1.65 system-ui;max-width:1360px;margin:32px auto;padding:0 24px;color:#183e40}table{border-collapse:collapse;width:100%;font-size:13px}td,th{border:1px solid #ccd8d8;padding:7px;text-align:right}th{background:#edf4f3}td:nth-child(2){text-align:left}article{border:1px solid #ccd8d8;padding:14px;margin:12px 0}details{margin:10px 0}pre{white-space:pre-wrap}</style><h1>복합 질문과 학습 밖 예측 검증</h1>'
    html+='<p>2026-11-05 · 추가 관측 입력 시점 질문 7개 흐름·25개 발화. 기존 복합 정책·정확도 질문 20개 흐름·74개 발화와 함께 검토합니다. 실제 LLM을 호출하지 않은 로컬 대화·계산 검사입니다.</p>'
    html+='<h2>이번에 확인한 점</h2><p>관측자료가 하루 더 오래되면 모든 기간에서 평균 예측오차가 커졌습니다. 학습·보정은2024년까지이며2025~2026년 검증 관측은 새 학습에 쓰지 않았습니다. 이미 살펴본 후향 자료이므로 블라인드 평가라고 부르지 않습니다. 기본 모델은 바꾸지 않았습니다.</p>'
    html+='<p>추가 입력 시점 질문은 수정 전25발화 중14개 통과(실제 조건 누락10개와 검사 코드 오류1개), 수정 후25/25입니다. 첫 수정의24/25 실패도 보존했습니다. “자료가 늦으면?”을 기존 전날 입력의 포함률로 답하던 문제를 막았고, 확인 중 지역·기간·방법·이전 정책을 보존합니다. 지연 실험은 이 연구 보고서에 있으며 대화 결과의 지연 조건 계산으로는 아직 연결하지 않았습니다.</p>'
    html+='<h2>어떤 관측과 비교했나</h2><p>서울25구 · 같은 대상일에 최신PM이T−1까지 있는 조건과T−2까지 있는 조건을 비교했습니다. Timestral은 각각1단계·2단계 예측의 해당 날짜를 사용합니다. 회귀의 달력 변수도 대상일T를 유지합니다. 유효검증16,166지역·일/669날짜, 보정4,456쌍입니다. 예상16,725쌍 중559쌍은 관측 또는 필요한 직전 입력이 없어 제외했습니다. 2026년5~10월은 잠정 일평균입니다.</p>'
    html+='<p>선형·비선형 회귀의 전날 입력 조건은 이전 학습값을 재사용했습니다. 이틀 전 입력 조건만 같은 구조·설정으로 직접 학습했습니다. 모든 학습 대상은2024-06-30 이전, 범위 보정은2024년 하반기입니다. Timestral28M은 동결된 로컬 모델이며 재학습하지 않았습니다. 이 PM 단독 회귀를 기존 기상 선택 중심 모델과 혼동하면 안 됩니다.</p>'
    html+='<h2>전체 관측</h2><p>MAE·편향·범위 폭은µg/m³, 구간 점수는 낮을수록 좋습니다. 범위는 목표90%지만 실제 포함률은 별도로 채점했습니다.</p>'+table([s for s in study['scores'] if s['subset']=='all'])
    html+='<h2>고농도: 관측35µg/m³ 초과</h2><p>같은 날 여러 구는 독립 고농도 사건이 아닙니다. 2026년5~10월의24개 고농도 지역·일은 단 하루이며 모든 비교 범위가 놓쳤습니다.</p>'+table([s for s in study['scores'] if s['subset']=='high35'])
    html+='<h2>급상승: 전날35이하 → 당일35초과</h2>'+table([s for s in study['scores'] if s['subset']=='onset35'])
    html+='<h2>계산시간</h2><p>동일 컴퓨터CPU6스레드, 준비된 모델·입력에서24개 질의의 반복 측정입니다. 모델 로딩·자료 검증·입력 준비·범위 보정·LLM·화면 대기는 제외합니다. 전체 사용자 대기시간이 아닙니다.</p><table><tr><th>방법</th><th>간격</th><th>1건 중앙값(ms)</th><th>24건 묶음 중앙값(ms)</th></tr>'
    for family in ('cheap','timestral'):
        for r in read(DIRECTORY/('timing-'+family+'.json'))['records']:
            html+='<tr>'+''.join('<td>'+escape(str(v))+'</td>' for v in [labels[r['model']],r['horizon'],fmt(r['single_median_ms']),fmt(r['batch_median_ms'])])+'</tr>'
    html+='</table><h2>추가 대화 흐름과 실제 응답</h2>'
    for case in questions['records']:
        html+='<h3>'+escape(case['id'])+'</h3>'
        for turn in case['turns']:html+='<article><b>'+escape(turn['text'])+'</b><p>'+escape(turn['answer'])+'</p></article>'
    html+='<h2>확인할 수 있는 정확도의 범위</h2><p>수치 검사는 전체129,328개 예측행과96개 점수행을 별도 산술로 대조했습니다. 정책 설치비·운영비·다물질 감축량의 계산 일치와, 실제 현장에서 정책이 없었을 때 대비 줄인 농도·건강피해의 검증은 다릅니다. 현재 정책 인과효과는 현장 자료로 인증하지 못했습니다.</p>'
    html+='<p>관측의 실제 공개 시각과Timestral 사전학습 중복은 미확인입니다. 이번 지연은 가정한 입력 제약이며, 재보정한 경험적 범위도 고농도일 포함률을 보장하지 않습니다. 지연별·모델별 비교의 날짜 공동7일 블록 불확실성은contrasts-high35.json, 과거P80 기준은contrasts.json에 분리했습니다.</p>'
    html+='<p><a href="scores.csv">전체 점수CSV</a> · <a href="../..//holdout_journeys/2026-11-05/review.html">기존20흐름 검토</a> · <a href="question-protocol.json">추가 질문 원문</a></p></html>'
    with (DIRECTORY/'review.html').open('x',encoding='utf-8',newline='\n') as f:f.write(html)
    manifest={path.name:digest(path) for path in DIRECTORY.iterdir() if path.is_file() and path.name!='manifest.json'}
    save(DIRECTORY/'manifest.json',dict(created_at=datetime.now(timezone.utc).isoformat(),files=manifest,audit=audit))
    print(audit,flush=True)


def check():
    manifest=read(DIRECTORY/('release-manifest.json' if (DIRECTORY/'release-manifest.json').exists() else 'manifest.json'))
    for name,expected in manifest['files'].items():verify(DIRECTORY/name,expected)
    actual=independent_check();assert actual==manifest['audit']
    class Inspect(HTMLParser):
        tables=0;articles=0;bad=[]
        def handle_starttag(self,tag,attrs):
            if tag=='table':self.tables+=1
            if tag=='article':self.articles+=1
            if tag in ('script','iframe'):self.bad.append(tag)
    inspector=Inspect();inspector.feed((DIRECTORY/'review.html').read_text(encoding='utf-8'))
    assert inspector.tables==4 and inspector.articles==25 and not inspector.bad
    if 'current_questions' in manifest:
        questions=read(DIRECTORY/manifest['current_questions'])
        assert questions['passed_turns']==25 and questions['passed_flows']==7
        for path,expected in questions['product_sha256'].items():verify(ROOT/path,expected)
    print('PASS: independent observations/calibration/score/clock checks, frozen artifacts, report structure',actual,flush=True)


def release():
    check()
    questions=read(DIRECTORY/'questions-verified.json')
    assert questions['passed_turns']==25 and questions['passed_flows']==7
    for path,expected in questions['product_sha256'].items():verify(ROOT/path,expected)
    save(DIRECTORY/'release-manifest.json',dict(created_at=datetime.now(timezone.utc).isoformat(),
        files={path.name:digest(path) for path in DIRECTORY.iterdir() if path.is_file() and path.name!='release-manifest.json'},
        audit=independent_check(),current_questions='questions-verified.json',producer_sha256=digest(__file__)))
    print('Sealed additive final release manifest; original manifest and failed attempts retained',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('stage',choices=['build','check','release']);a=parser.parse_args();globals()[a.stage]()
