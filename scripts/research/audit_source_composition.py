"""Registered small source-calendar compositions; no provider or model fitting."""
from copy import deepcopy
from datetime import datetime,timezone
from hashlib import sha256
from html import escape
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
DIRECTORY=ROOT/'data/source_composition/2026-11-05'
CARRY='남는 예산은 전체 기간 이월해줘'
EXPIRE='남는 예산은 이월하지 마'
MINIMUM='전체 재원은2026년10월부터2026년11월까지 최소10만원 집행'


def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def write(path,value):
    with path.open('x',encoding='utf-8',newline='\n') as f:json.dump(value,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')
def code():return {str(p.relative_to(ROOT)):digest(p) for p in (ROOT/'clicomap').rglob('*.py')}


def effective_protocol():
    path=DIRECTORY/'protocol.json';p=json.loads(path.read_text(encoding='utf-8'))
    amendment=DIRECTORY/'protocol-amendment.json'
    if amendment.exists():
        a=json.loads(amendment.read_text(encoding='utf-8'));assert a['protocol_sha256']==digest(path)
        for c in p['cases']:
            for i,update in a['overrides'].get(c['id'],{}).items():c['turns'][int(i)].update(update)
    return p


def initial(kind='matching',*,expired=True):
    from clicomap.assistant.pathway_intake import merge
    from clicomap.assistant.pathway_financing import PRESETS
    p=dict(id='facility',name='합성 설비',domain='test',pool='independent_source',stock=2,
      capacity=[2,2],participation=[1.,1.],capex_krw=[50000,50000],opex_krw=[0,0],duty=[1.,1.],orders=[None,None],existing=[],
      lead_months=0,lag_months=0,ramp_months=0.,life_months=2,decay_annual=0.,seasonal_weights=[1/12]*12,
      effects_annual_kg={'one':{'NOx':120.}},effect_basis='합성 시험값·실측 아님',cost_basis='합성 단가·실제 사업비 아님')
    r=dict(schema=1,region='11680',region_name='서울특별시 강남구 · 합성 검증',start='2026-10',months=2,mode='max_reduction',goal='NOx',
      budget_krw=[60000,40000],carryover=True,budget_period_months=1,discount_rate=0.,policies=[p],targets=[],rules=[],observations=[],
      frozen_months=0,cost_scope='project_cost',source_limits=[],provenance={'kind':'synthetic','sources':[]})
    text=('국비60% 구비40% 의무 매칭.' if kind!='independent' else '매칭 없음.')+' 국비는2026년10월에6만원 교부. 구비는2026년11월에4만원 교부. '
    text+=('국비는2026년10월 잔액 소멸.' if expired else '국비는전체 기간 이월 가능.')+' 구비는전체 기간 이월 가능.'
    d=merge({},text)
    if kind!='independent':
        d=merge(d,next(iter(PRESETS)));d=merge(d,'모든 재원은 설치비와 운영비 모두 사용 가능')
    if kind=='vintage':
        from clicomap.planning.policy_pathways_v5 import wrap
        p['existing']=[dict(quantity=1,age_months=1,activity_used=0)]
        r=wrap(r,[dict(policy='facility',from_month=0,lag_months=1,ramp_months=2.,basis='합성 신규 반응·현장 추정 아님')])
    return r,d


def step(text,*,units=None,expiry=None,result=True):return dict(text=text,result=result,units=units,expiry=expiry)


def register():
    DIRECTORY.mkdir(parents=True,exist_ok=False)
    cases=[
      dict(id='S01',kind='matching',expired=True,purpose='이월 후 최소 집행 추가가 불용을 복구하지 않음',turns=[step(CARRY,units=2,expiry=[]),step(MINIMUM,units=2,expiry=[])]),
      dict(id='S02',kind='matching',expired=False,purpose='반복 불용 달력과 후속 최소 집행',turns=[step(EXPIRE,units=0,expiry=[0,1]),step(MINIMUM,units=0,expiry=[0,1])]),
      dict(id='S03',kind='independent',expired=True,purpose='독립 계정의 이월과 최소 집행 버전 전환',turns=[step(CARRY,units=2,expiry=[]),step(MINIMUM,units=2,expiry=[])]),
      dict(id='S04',kind='vintage',expired=True,purpose='신규 반응·기존 자산·이월·매칭 동시 보존',turns=[step(CARRY,units=2,expiry=[]),step(MINIMUM,units=2,expiry=[])]),
      dict(id='S05',kind='matching',expired=True,purpose='이월 후 명시한 소스 불용 재변경',turns=[step(CARRY,units=2,expiry=[]),step('국비는2026년10월 잔액 소멸',units=0,expiry=[0]),step(MINIMUM,units=0,expiry=[0])]),
      dict(id='S06',kind='matching',expired=True,purpose='이월 상태에서 잘못된 비율 수정 취소',turns=[step(CARRY,units=2,expiry=[]),step('국비70%',result=False),step('재원 변경 취소',units=2,expiry=[]),step(MINIMUM,units=2,expiry=[])]),
      dict(id='S07',kind='matching',expired=True,purpose='저장·재개 후에도 새 조건과 이월 보존',restore=True,turns=[step(CARRY,units=2,expiry=[]),step(MINIMUM,units=2,expiry=[])])]
    write(DIRECTORY/'protocol.json',dict(version='source_calendar_composition_v1',registered_at=datetime.now(timezone.utc).isoformat(),base_commit='ad0e013',cases=cases,
       scope='Small synthetic verification amounts, not real policy budgets or observed effects. Registered before source synchronization changes. Native equations unchanged. No LLM API, fitting or prediction promotion. Preserve first failures.'))
    print('Registered',len(cases),'flows',sum(len(c['turns'])+1 for c in cases),'steps including initial calculations',flush=True)


def record(state,expected):
    out=state.get('result');row=dict(expected=expected,errors=[],answer=out['summary'] if out else (state.get('clarification') or {}).get('prompt',''))
    if bool(out)!=expected['result']:row['errors'].append('Expected '+('result' if expected['result'] else 'clarification'))
    if out:
        d=out['document'];r=d['request'];n=next(f for f in r['funds'] if f['id']=='source_national')
        row.update(request=r,orders=d['orders'],units=sum(sum(x) for x in d['orders'].values()),payment_krw=d['nominal_spend_krw'],status=d['status'],
          minimum=d.get('minimum_spend_ledger',[]),fund_ledger=d['fund_ledger'],result_seal=out['seal'])
        if expected.get('units') is not None and row['units']!=expected['units']:row['errors'].append('Installation quantities differ')
        if expected.get('expiry') is not None and n['expiry_months']!=expected['expiry']:row['errors'].append('Declared carry/expiry was lost')
        if state['fields']['pathway_draft']['source_funding']!=r['provenance']['conversation_source_funding']:row['errors'].append('Saved draft and effective request source calendars differ')
        from clicomap.assistant.conversation_models import validate_result
        from clicomap.assistant.conversation import exports
        validate_result(out);assert json.loads(exports(out)['json'])==out
        from scripts.research.audit_financing_intake import independent_finance
        row['maximum_finance_residual_krw']=independent_finance(d)
    return row


def run(label):
    from clicomap.assistant.conversation import respond,new_state
    from clicomap.assistant.pathway_conversation import calculate
    from clicomap.dashboard.conversation_history import HistoryStore,new_id
    import clicomap.assistant.provider as provider
    def forbidden(*a,**k):raise AssertionError('No real LLM calls')
    provider.request_json=forbidden
    path=DIRECTORY/(label+'.json')
    if path.exists():raise FileExistsError('Preserve earlier executions')
    protocol=DIRECTORY/'protocol.json';p=effective_protocol();before=code();cases=[]
    for c in p['cases']:
        req,draft=initial(c['kind'],expired=c['expired']);s=new_state();s['fields']['pathway_draft']=draft;s['question']=c['purpose']
        s=calculate(s,req);rows=[record(s,step('초기 합성 조건 계산'))]
        store=HistoryStore();owner,tid=new_id(),new_id()
        for i,t in enumerate(c['turns']):
            try:
                s=respond(s,t['text'],dict(regions=[]),today='2026-11-05',use_llm=False)
                row=record(s,t)
                if c.get('restore') and i==0:
                    store.save(owner,tid,s,{},s['messages']);s=store.load(owner,tid)['state'];row['history_restored']=True
            except Exception as e:row=dict(expected=t,errors=[type(e).__name__+': '+str(e)])
            rows.append(row)
        cases.append(dict(id=c['id'],purpose=c['purpose'],passed=not any(x['errors'] for x in rows),steps=rows));print(c['id'],'PASS' if cases[-1]['passed'] else 'FAIL',flush=True)
    assert code()==before,'Code changed during replay'
    steps=[x for c in cases for x in c['steps']]
    result=dict(version=p['version'],label=label,protocol_sha256=digest(protocol),amendment_sha256=digest(DIRECTORY/'protocol-amendment.json'),producer_sha256=digest(__file__),code_sha256=before,cases=cases,
      flows=len(cases),passed_flows=sum(c['passed'] for c in cases),steps=len(steps),passed_steps=sum(not s['errors'] for s in steps),scope=p['scope'])
    write(path,result)
    html='<!doctype html><html lang="ko"><meta charset="utf-8"><title>재원 달력 변경 보존 검토</title><style>body{font:15px/1.7 system-ui;max-width:1100px;margin:32px auto}article{border:1px solid #ccc;margin:12px 0;padding:14px}pre{white-space:pre-wrap}</style><h1>재원 달력 변경 보존 검토</h1>'+f'<p>{result["passed_flows"]}/{result["flows"]}흐름 · {result["passed_steps"]}/{result["steps"]}단계. 합성 계산 검증이며 실 정책 금액·효과 관측이 아닙니다.</p>'
    for c in cases:
        html+='<h2>'+escape(c['id']+' '+c['purpose'])+'</h2>'
        for s in c['steps']:html+='<article><b>'+escape(s['expected']['text'])+'</b><p>'+escape(s.get('answer',''))+'</p><pre>'+escape(json.dumps(s['errors'],ensure_ascii=False))+'</pre></article>'
    with (DIRECTORY/(label+'.html')).open('x',encoding='utf-8',newline='\n') as f:f.write(html+'</html>')
    print({k:result[k] for k in ('flows','passed_flows','steps','passed_steps')},flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--register',action='store_true');parser.add_argument('--label');a=parser.parse_args()
    if a.register:register()
    elif a.label:run(a.label)
    else:parser.error('Use --register or --label NAME')
