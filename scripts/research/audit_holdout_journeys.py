"""Question contracts and independent retrospective scores; no fitting/provider."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
from html import escape
import json
import math
from pathlib import Path
import sys
from time import perf_counter

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
DIRECTORY=ROOT/'data/holdout_journeys/2026-11-05'
MAPPING={
 'hybrid_raw':('timestral_adaptation','fixed_original'),
 'hybrid_cqr':('timestral_adaptation','fixed_original_cqr'),
 'head_cqr':('timestral_adaptation','fixed_natural_cqr'),
 'head_native':('timestral_adaptation','native_natural'),
 'head_native_cqr':('timestral_adaptation','native_natural_cqr'),
 'timestral_pm':('timestral_covariates','native_pm_only'),
 'timestral_gas':('timestral_covariates','native_gases'),
 'boosted_pm':('observed_quantile','pm_only_cqr'),
 'boosted_gas':('observed_quantile','gases_cqr')}


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def write(path,value):
    with path.open('x',encoding='utf-8',newline='\n') as f:
        json.dump(value,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')


def code_hashes():return {str(p.relative_to(ROOT)):digest(p) for p in sorted((ROOT/'clicomap').rglob('*.py'))}


def register():
    from scripts.research.holdout_journey_cases import CASES
    DIRECTORY.mkdir(parents=True,exist_ok=False)
    write(DIRECTORY/'protocol.json',dict(version='holdout_question_journeys_v1',registered_at=datetime.now(timezone.utc).isoformat(),
      cases=CASES,local_train_end='2024-06-30',calibration_end='2024-12-31',eligible=['2025-01-01','2026-10-31'],
      thresholds=['all','35gt/ge/le','50ge','regional_P80','onset'],methods=MAPPING,
      producer_sha256=digest(__file__),cases_sha256=digest(ROOT/'scripts/research/holdout_journey_cases.py'),
      scope='Registered before this execution, after previous development. Previously inspected retrospective periods; not blind validation. Frozen predictions only: no training, model selection or promotion, no real LLM. Question/calculation agreement and predictive accuracy are separate. Policy arithmetic is not observed causal effect.',
      pretraining_overlap_verified=False,publication_times_verified=False,actual_llm_api_calls=0))
    print('Registered',len(CASES),'flows',sum(len(c['turns']) for c in CASES),'utterances',flush=True)


def raw_tables():
    import pandas as pd
    files={name:ROOT/'data'/name/'2026-11-04/paired_forecasts.parquet' for name,_ in MAPPING.values()}
    return {name:pd.read_parquet(p) for name,p in files.items()},{str(p.relative_to(ROOT)):digest(p) for p in files.values()}


def selected(row,focus):
    if focus['subset']=='all':return True
    y=float(row['observed']);cut=float(row['training_p80']) if focus['subset']=='P80' else focus['threshold']
    compare={'gt':lambda a,b:a>b,'ge':lambda a,b:a>=b,'lt':lambda a,b:a<b,'le':lambda a,b:a<=b}
    yes=compare[focus['operator']](y,cut)
    if focus['subset']=='onset':yes=yes and not compare[focus['operator']](float(row['previous']),cut)
    return yes


def scalar_scores(rows):
    """No product score/mask helpers. Scalar formulas from archived observations."""
    n=len(rows)
    if not n:return dict(n=0,dates=0,mae=None,rmse=None,bias=None,under_rate=None,over_rate=None,coverage=None,hits=0,width=None,interval_score=None)
    errors=[float(x['predicted'])-float(x['observed']) for x in rows]
    hits=sum(float(x['lower'])<=float(x['observed'])<=float(x['upper']) for x in rows)
    widths=[float(x['upper'])-float(x['lower']) for x in rows]
    penalties=[w+20*max(float(x['lower'])-float(x['observed']),0)+20*max(float(x['observed'])-float(x['upper']),0) for w,x in zip(widths,rows)]
    return dict(n=n,dates=len({x['date'] for x in rows}),mae=sum(abs(x) for x in errors)/n,rmse=math.sqrt(sum(x*x for x in errors)/n),
      bias=sum(errors)/n,under_rate=sum(x<0 for x in errors)/n,over_rate=sum(x>0 for x in errors)/n,coverage=hits/n,hits=hits,
      width=sum(widths)/n,interval_score=sum(penalties)/n)


def independent_forecast(out,tables):
    """Compare every displayed daily value and score with original research files."""
    d=out['document'];maximum=0.;answer=[]
    shared=tables['timestral_covariates'];shared=shared.loc[shared.model.eq('native_pm_only')]
    previous={(str(x.region),str(x.date.date())):float(x.previous) for x in shared.itertuples()}
    for alias,(source,model) in MAPPING.items():
        part=tables[source];part=part.loc[part.model.eq(model)&part.date.between(d['start'],d['end'])]
        if d['region']!='SEOUL25':part=part.loc[part.region.eq(d['region'])]
        raw=part.to_dict('records');display=[x for x in d['daily'] if x['model']==alias]
        assert len(raw)==len(display) and len(raw)==d['pairs'],'Raw/display pair count differs'
        lookup={(str(x['region']),str(x['date'].date())):x for x in raw}
        for row in raw:row['previous']=previous[(str(row['region']),str(row['date'].date()))]
        for row in display:
            expected=lookup[(row['region'],row['date'])]
            for key in ('observed','predicted','lower','upper','training_p80','previous'):
                assert float(expected[key])==row[key],f'{alias}/{key} changed'
        wanted=scalar_scores([x for x in raw if selected(x,d['focus'])])
        got=next(x for x in d['focus_scores'] if x['model']==alias)
        for key,value in wanted.items():
            if value is None:assert got[key] is None,f'{alias}/{key}: empty subset is not zero/perfect'
            else:
                delta=abs(value-got[key]);maximum=max(maximum,delta)
                assert math.isclose(value,got[key],rel_tol=1e-10,abs_tol=1e-9),f'{alias}/{key} differs'
        for row in display:assert row['selected']==selected(row,d['focus']),'Daily selection differs'
        answer.append(dict(model=alias,**wanted))
    return maximum,answer


def check_expected(state,step,previous):
    from scripts.research.audit_question_flows import check
    out=state.get('result');expected=step['expected']
    assert (out or {}).get('kind')==step['kind'],'Expected '+str(step['kind'])+' but got '+str((out or {}).get('kind'))
    if not out:return
    if out['kind']=='forecast_review':
        d=out['document']
        for key in ('region','start','end'):assert d[key]==expected[key],key+' silently changed'
        for key,value in expected['focus'].items():assert d['focus'][key]==value,'focus.'+key+' differs'
        assert d['start']>'2024-12-31' and d['end']<='2026-10-31'
        assert not d['live_forecast'] and not d['policy_causal_effect_validated']
    else:
        errors=check(state,expected,previous);assert not errors,str(errors)
        for policy,values in expected.get('profile',{}).items():
            for month,lag in values.items():assert next(x['lag_months'] for x in out['document']['request']['cohort_response'] if x['policy']==policy and x['from_month']==int(month))==lag


def run(label):
    from clicomap.assistant.conversation import respond,exports
    from clicomap.assistant.conversation_models import validate_result
    from scripts.research.audit_question_flows import resources,independent_costs
    from scripts.research.audit_cohort_scope import independent_response
    import clicomap.assistant.provider as provider
    def forbidden(*a,**k):raise AssertionError('Real LLM calls forbidden in this local contract audit')
    provider.request_json=forbidden
    p=json.loads((DIRECTORY/'protocol.json').read_text(encoding='utf-8'));tables,source_hashes=raw_tables();code=code_hashes()
    destination=DIRECTORY/(label+'.json')
    if destination.exists():raise FileExistsError('Preserve previous runs')
    data=resources();flows=[]
    for case in p['cases']:
        state=None;previous=None;turns=[]
        for step in case['turns']:
            record=dict(text=step['text'],expected=step,errors=[]);started=perf_counter()
            try:
                state=respond(state,step['text'],data,today='2026-11-05',use_llm=False);out=state.get('result')
                record.update(kind=(out or {}).get('kind'),answer=out['summary'] if out else (state.get('clarification') or {}).get('prompt',''),result_seal=(out or {}).get('seal'))
                check_expected(state,step,previous)
                if out:
                    validate_result(out);assert json.loads(exports(out)['json'])==out,'Downloaded JSON differs'
                    if out['kind']=='forecast_review':
                        maximum,scores=independent_forecast(out,tables);d=out['document']
                        record.update(maximum_score_error=maximum,region=d['region'],start=d['start'],end=d['end'],focus=d['focus'],pairs=d['pairs'],missing_pairs=d['missing_pairs'],scores=scores)
                    else:
                        independent_costs(out);d=out['document']
                        record.update(maximum_effect_error=independent_response(d),cost_krw=d['nominal_spend_krw'],totals=d['totals'],request=d['request'],orders=d['orders'])
                    previous=out
            except Exception as exc:record['errors'].append(type(exc).__name__+': '+str(exc))
            record['elapsed_ms']=1000*(perf_counter()-started);turns.append(record)
        flows.append(dict(id=case['id'],purpose=case['purpose'],passed=not any(t['errors'] for t in turns),turns=turns))
        print(case['id'],'PASS' if flows[-1]['passed'] else 'FAIL',flush=True)
    assert code_hashes()==code,'Code changed during replay'
    assert all(digest(ROOT/path)==value for path,value in source_hashes.items()),'Frozen predictions changed during replay'
    turns=[t for f in flows for t in f['turns']]
    receipt=dict(version=p['version'],label=label,protocol_sha256=digest(DIRECTORY/'protocol.json'),producer_sha256=digest(__file__),
      code_sha256=code,source_sha256=source_hashes,flows=len(flows),passed_flows=sum(f['passed'] for f in flows),
      turns=len(turns),passed_turns=sum(not t['errors'] for t in turns),numeric_results=sum('scores' in t or 'cost_krw' in t for t in turns),cases=flows,
      scope=p['scope'],actual_llm_api_calls=0,trained_or_selected=False)
    write(destination,receipt)
    html='<!doctype html><html lang="ko"><meta charset="utf-8"><title>복합 질문과 학습 밖 관측 검토</title><style>body{font:15px/1.6 system-ui;max-width:1180px;margin:32px auto;padding:0 20px;color:#183e40}article{border:1px solid #ccc;padding:14px;margin:12px 0}pre{white-space:pre-wrap}table{border-collapse:collapse}td,th{padding:7px;border:1px solid #ccc}</style><h1>복합 질문과 학습 밖 관측 검토</h1>'
    html+=f'<p>{receipt["passed_flows"]}/{receipt["flows"]}흐름 · {receipt["passed_turns"]}/{receipt["turns"]}발화 · 수치 결과 {receipt["numeric_results"]}건</p><p>로컬 질문·계산 계약의 검사입니다. 실제 LLM을 호출하지 않았습니다. 2025~2026년은 로컬 학습·보정 밖의 기존 후향 비교 자료이며 블라인드 검증이 아닙니다. 정책 비용·배출량 산술 일치는 현장 인과효과나 건강편익 정확도의 검증이 아닙니다.</p>'
    for f in flows:
        html+='<h2>'+escape(f['id']+' '+f['purpose'])+'</h2>'
        for t in f['turns']:
            html+='<article><b>'+escape(t['text'])+'</b><p>'+escape(t.get('answer',''))+'</p>'
            if 'scores' in t:
                html+='<table><tr><th>방법</th><th>관측/날짜 수</th><th>MAE</th><th>편향</th><th>포함률</th><th>구간 점수</th></tr>'
                for x in t['scores']:
                    fmt=lambda value:'해당 관측 없음' if value is None else f'{value:.3f}'
                    html+='<tr>'+''.join('<td>'+escape(str(v))+'</td>' for v in [x['model'],str(x['n'])+'/'+str(x['dates']),fmt(x['mae']),fmt(x['bias']),fmt(x['coverage']),fmt(x['interval_score'])])+'</tr>'
                html+='</table>'
            if t['errors']:html+='<pre>'+escape(json.dumps(t['errors'],ensure_ascii=False))+'</pre>'
            html+='</article>'
    with (DIRECTORY/(label+'.html')).open('x',encoding='utf-8',newline='\n') as f:f.write(html+'</html>')
    print({k:receipt[k] for k in ('flows','passed_flows','turns','passed_turns','numeric_results')},flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--register',action='store_true');parser.add_argument('--label');a=parser.parse_args()
    if a.register:register()
    elif a.label:run(a.label)
    else:parser.error('Use --register, then --label NAME')
