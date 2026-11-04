"""Register dialogue expectations, then independently score the frozen raw predictions.

No fitting, LLM calls, model selection or changes to earlier audit receipts.
"""
import argparse
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
DIRECTORY=ROOT/'data/question_focus_audit/2026-11-05'


def step(text,**expected):return dict(text=text,expected=expected)


CASES=[
    dict(id='H01',turns=[
        step('서울 강남구2026년5월부터10월까지 고농도일의 PM2.5 과소예측은?',subset='absolute',threshold=35.,measure='underprediction',n=1),
        step('2025년 전체는?',start='2025-01-01',subset='absolute',measure='underprediction'),
        step('그래프로 보여줘',subset='absolute',measure='underprediction',view='series'),
        step('서울 노원구로 바꿔줘',region='11350',subset='absolute',measure='underprediction',view='series'),
        step('전체 관측의 평균오차로 바꿔줘',subset='all',measure='error')]),
    dict(id='H02',turns=[
        step('서울 강남구2026년5월2일 PM2.5 관측농도47이상인 날 포함률은?',operator='ge',threshold=47.,n=1),
        step('농도47초과 기준이면?',operator='gt',threshold=47.,n=0),
        step('농도47이하인 날은?',operator='le',threshold=47.,n=1),
        step('농도47미만인 날은?',operator='lt',threshold=47.,n=0)]),
    dict(id='H03',turns=[
        step('서울 송파구2025년1월부터4월까지 PM2.5 과거P80이상인 날 과소예측을 알려줘',subset='P80',operator='ge'),
        step('과거P80미만으로 바꿔줘',subset='P80',operator='lt'),
        step('검토 기준 초기화',subset='all',measure='error',reference='hybrid_cqr')]),
    dict(id='H04',turns=[
        step('서울 강남구2026년5월2일 PM2.5 Timestral PM 단독의 범위 포함률은?',reference='timestral_pm',measure='coverage'),
        step('Timestral PM 가스로 바꿔줘',reference='timestral_gas',measure='coverage'),
        step('비선형 회귀 PM 가스로 구간 점수를 봐줘',reference='boosted_gas',measure='range')]),
    dict(id='H05',turns=[
        step('서울 강남구2026년5월2일 Timestral 출력부 미세조정의 고농도 과소예측은?',reference='head_native',n=1),
        step('Timestral 출력부 미세조정 보정 범위 포함률은?',reference='head_native_cqr',measure='coverage'),
        step('기존 중심을 고정하고 출력부 학습 보정 범위는?',reference='head_cqr',measure='coverage'),
        step('2026년1월부터4월까지는?',reference='head_cqr',start='2026-01-01',end='2026-04-30')]),
    dict(id='H06',turns=[
        step('서울 강남구2026년5월부터10월까지 PM2.5 농도-1이상인 날 오차는?',hold=True),
        step('2025년 전체는?',hold=True),
        step('농도50이상 기준으로 볼게',threshold=50.,start='2025-01-01'),
        step('표본50이상인 구만',hold=True)]),
    dict(id='H07',turns=[
        step('서울 강남구2026년5월부터10월까지 고농도 PM2.5 오차는?',subset='absolute'),
        step('그럼5월2일은?',start='2026-05-02',end='2026-05-02',subset='absolute'),
        step('2025-05~2025-10은?',start='2025-05-01',end='2025-10-31',subset='absolute')]),
    dict(id='H08',turns=[
        step('서울 강남구2025년1월과3월의 PM2.5 예측 오차는?',hold=True),
        step('2025년1월부터3월까지 연속으로 볼게',start='2025-01-01',end='2025-03-31'),
        step('2025년1월1일과2025년4월1일은?',hold=True)]),
    dict(id='H09',turns=[
        step('서울 종로구2025년 PM2.5 예측 오차를 알려줘',region='11110'),
        step('LSTM으로 비교해줘',hold=True),
        step('2026년1월부터4월까지는?',hold=True),
        step('Timestral PM 단독으로 볼게',reference='timestral_pm',start='2026-01-01')]),
    dict(id='H10',turns=[
        step('서울 강남구2026년5월부터10월까지 PM2.5 관측농도50이상 포함률은?',n=0,measure='coverage'),
        step('농도35초과로 바꿔줘',n=1,threshold=35.,measure='coverage'),
        step('구간 폭과 구간 점수는?',n=1,measure='range')]),
    dict(id='H11',turns=[
        step('서울 노원구2025년 PM2.5 관측농도35초과 급상승한 날 과소예측은?',subset='onset',operator='gt'),
        step('농도35이하 급하강은?',subset='onset',operator='le'),
        step('농도35이하 급상승은?',hold=True)]),
    dict(id='H12',turns=[
        step('서울 전체2026년5월부터10월까지 PM2.5 고농도 포함률은?',region='SEOUL25',subset='absolute',n=25),
        step('서울 송파구로 바꿔줘',region='11710',subset='absolute',n=1),
        step('서울 종로구는?',region='11110',subset='absolute',n=1)]),
]


def write_new(path,value):
    with path.open('x',encoding='utf-8',newline='\n') as stream:json.dump(value,stream,ensure_ascii=False,indent=2,allow_nan=False);stream.write('\n')


def register():
    DIRECTORY.mkdir(parents=True,exist_ok=True)
    write_new(DIRECTORY/'protocol.json',dict(version='question_focus_audit_v1',cases=CASES,
        scope='Expectations registered before this replay; known retrospective data, not a new blind scientific test.'))


def raw_tables():
    mapping={'hybrid_raw':('timestral_adaptation','fixed_original'),'hybrid_cqr':('timestral_adaptation','fixed_original_cqr'),
        'head_cqr':('timestral_adaptation','fixed_natural_cqr'),'head_native':('timestral_adaptation','native_natural'),
        'head_native_cqr':('timestral_adaptation','native_natural_cqr'),'timestral_pm':('timestral_covariates','native_pm_only'),
        'timestral_gas':('timestral_covariates','native_gases'),'boosted_pm':('observed_quantile','pm_only_cqr'),
        'boosted_gas':('observed_quantile','gases_cqr')}
    tables={name:pd.read_parquet(ROOT/'data'/name/'2026-11-04/paired_forecasts.parquet') for name,_ in mapping.values()}
    previous=tables['timestral_covariates'].loc[tables['timestral_covariates'].model.eq('native_pm_only'),['region','date','previous']]
    selected={key:tables[name].loc[tables[name].model.eq(original)].copy() for key,(name,original) in mapping.items()}
    for key,part in selected.items():
        if 'previous' not in part:selected[key]=part.merge(previous,on=['region','date'],validate='one_to_one')
    return selected


def independent(result,tables):
    d=result['document'];focus=d['focus'];counts=[]
    for key,frame in tables.items():
        p=frame.loc[frame.date.between(pd.Timestamp(d['start']),pd.Timestamp(d['end']))]
        if d['region']!='SEOUL25':p=p.loc[p.region.eq(d['region'])]
        if focus['subset']!='all':
            bound=p.training_p80 if focus['subset']=='P80' else focus['threshold']
            comparisons={'gt':p.observed>bound,'ge':p.observed>=bound,'lt':p.observed<bound,'le':p.observed<=bound}
            take=comparisons[focus['operator']]
            if focus['subset']=='onset':
                opposite={'gt':p.previous<=bound,'ge':p.previous<bound,'lt':p.previous>=bound,'le':p.previous>bound}
                take&=opposite[focus['operator']]
            p=p.loc[take]
        stat=next(s for s in d['focus_scores'] if s['model']==key);counts.append(len(p))
        assert stat['n']==len(p) and stat['dates']==p.date.nunique()
        if not len(p):assert all(stat[k] is None for k in ('mae','bias','coverage','under_rate','over_rate'));continue
        error=(p.predicted-p.observed).to_numpy();y=p.observed.to_numpy();lo=p.lower.to_numpy();hi=p.upper.to_numpy()
        expected=dict(mae=np.abs(error).mean(),rmse=np.square(error).mean()**.5,bias=error.mean(),
            under_rate=(error<0).mean(),over_rate=(error>0).mean(),coverage=((lo<=y)&(y<=hi)).mean(),
            hits=int(((lo<=y)&(y<=hi)).sum()),width=(hi-lo).mean(),
            interval_score=(hi-lo+20*np.where(y<lo,lo-y,0)+20*np.where(y>hi,y-hi,0)).mean())
        for field,value in expected.items():assert np.isclose(stat[field],value,atol=1e-9,rtol=0),(key,field)
    assert len(set(counts))==1


def run(label):
    from clicomap.assistant.conversation import respond,exports
    from scripts.research.audit_question_flows import resources
    import clicomap.assistant.provider as provider
    def forbidden(*a,**k):raise AssertionError('No LLM calls allowed')
    provider.request_json=forbidden
    protocol=DIRECTORY/'protocol.json';cases=json.loads(protocol.read_text(encoding='utf-8'))['cases']
    destination=DIRECTORY/(label+'.json')
    if destination.exists():raise FileExistsError('Preserve earlier receipts')
    def code_hashes():return {str(p.relative_to(ROOT)):sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/'clicomap').rglob('*.py'))}
    code=code_hashes();data=resources();tables=raw_tables();output=[]
    for case in cases:
        state=None;turns=[]
        for turn in case['turns']:
            errors=[];record=dict(text=turn['text'],expected=turn['expected'])
            try:
                state=respond(state,turn['text'],data,today='2026-11-05',use_llm=False);result=state.get('result');want=turn['expected']
                record['answer']=result['summary'] if result else state['clarification']['prompt']
                if want.get('hold'):assert result is None,'Expected clarification, received numbers'
                else:
                    assert result and result['kind']=='forecast_review','Expected retrospective result'
                    d=result['document'];reference=next(x for x in d['focus_scores'] if x['model']==d['focus']['reference'])
                    for key,value in want.items():
                        actual=reference['n'] if key=='n' else d.get(key,d['focus'].get(key))
                        assert actual==value,(key,actual,value)
                    independent(result,tables)
                    assert json.loads(exports(result)['json'])==result,'Export differs from calculated result'
                    record.update(focus=d['focus'],region=d['region'],start=d['start'],end=d['end'],scores=d['focus_scores'],seal=result['seal'],metrics=result['metrics'])
            except Exception as exc:errors.append(type(exc).__name__+': '+str(exc))
            record['errors']=errors;turns.append(record)
        output.append(dict(id=case['id'],passed=all(not x['errors'] for x in turns),turns=turns))
        print(case['id'],'PASS' if output[-1]['passed'] else 'FAIL',flush=True)
    assert code_hashes()==code,'Code changed during audit'
    all_turns=[t for c in output for t in c['turns']]
    receipt=dict(version='question_focus_audit_v1',label=label,protocol_sha256=sha256(protocol.read_bytes()).hexdigest(),code_sha256=code,
        cases=output,flows=len(output),passed_flows=sum(c['passed'] for c in output),turns=len(all_turns),passed_turns=sum(not t['errors'] for t in all_turns),
        results=sum('seal' in t for t in all_turns),independent_score_check='Direct frozen study parquet, independently implemented predicates/errors/interval scores',
        limits='Local interpretation only. No new blind holdout, pretraining-overlap claim, model training/default promotion, live forecast, policy-causal or health validation.')
    write_new(destination,receipt)
    html='<!doctype html><html lang="ko"><meta charset="utf-8"><title>질문 목적별 과거 검토</title><style>body{max-width:1100px;margin:36px auto;font:15px/1.7 system-ui}article{border:1px solid #ccc;padding:16px;margin:12px 0}pre{white-space:pre-wrap}</style><h1>질문 목적별 예측·관측 검토</h1>'
    html+=f"<p>{receipt['passed_flows']}/{receipt['flows']}흐름 · {receipt['passed_turns']}/{receipt['turns']}발화 · 수치 결과{receipt['results']}건</p><p>2024년까지의 로컬 학습·선택·보정 밖에서 관측과 비교했습니다. 이미 평가했던 기간의 후향 검토이며 블라인드 검증·정책 인과효과 검증이 아닙니다. 실제 LLM은 호출하지 않았습니다.</p>"
    for case in output:
        html+='<h2>'+case['id']+(' · 통과' if case['passed'] else ' · 보완 필요')+'</h2>'
        for turn in case['turns']:html+='<article><b>'+escape(turn['text'])+'</b><p>'+escape(turn.get('answer',''))+'</p>'+('<pre>'+escape(json.dumps(turn['errors'],ensure_ascii=False))+'</pre>' if turn['errors'] else '')+'</article>'
    with (DIRECTORY/(label+'.html')).open('x',encoding='utf-8',newline='\n') as stream:stream.write(html)
    print(json.dumps({k:receipt[k] for k in ('flows','passed_flows','turns','passed_turns','results')}),flush=True)


def compatibility(label):
    from scripts.research import audit_question_flows as old
    source=old.DIRECTORY/'protocol.json';destination=DIRECTORY/'prior-corpus'
    destination.mkdir(parents=True,exist_ok=True);target=destination/'protocol.json'
    if target.exists():assert target.read_bytes()==source.read_bytes(),'Original registered corpus changed'
    else:
        with target.open('xb') as stream:stream.write(source.read_bytes())
    old.DIRECTORY=destination;old.run(label)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--register',action='store_true');parser.add_argument('--label');parser.add_argument('--compatibility-label');args=parser.parse_args()
    if args.register:register()
    elif args.label:run(args.label)
    elif args.compatibility_label:compatibility(args.compatibility_label)
    else:parser.error('Use --register before --label NAME')
