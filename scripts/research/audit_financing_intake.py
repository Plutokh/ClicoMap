"""Registered finance conversations with separate bill/allocation arithmetic."""
from copy import deepcopy
from datetime import datetime,timezone
from hashlib import sha256
from html import escape
from itertools import product
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
DIRECTORY=ROOT/'data/financing_intake/2026-11-05'
PUBLIC='공개 참고 근거로 계획 만들기'
PRESET='전체 기간 · 각 정책별 · 매월 · 설치·운영비 항목별 매칭'
USE='모든 재원은 설치비와 운영비 모두 사용 가능'
BASE='서울 강남구에서2027년1월부터3년간 보일러를 첫해5억원, 둘째해0원, 셋째해0원으로 단계적으로 지원해줘. 국비3억원 구비2억원. 국비60% 구비40% 의무 매칭.'
CLOCK='국비는2027년1월에3억원 교부. 구비는2027년1월에2억원 교부. 국비는2027년12월 잔액 소멸. 구비는전체 기간 이월 가능.'


def step(text,result=False,**checks):return dict(text=text,result=result,checks=checks)
def setup():return [step(BASE),step(PUBLIC),step(PRESET),step(CLOCK),step(USE,True,schema=4)]
def digest(path):return sha256(Path(path).read_bytes()).hexdigest()
def write(path,value):
    with path.open('x',encoding='utf-8',newline='\n') as f:json.dump(value,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')
def code():return {str(p.relative_to(ROOT)):digest(p) for p in (ROOT/'clicomap').rglob('*.py')}


def register():
    cases=[
      dict(id='M01',purpose='매칭 재확인·계산·최소 집행 진단·조건 삭제',turns=setup()+[step('전체 재원은2027년1월부터2027년12월까지 최소5억원 집행',True,minimum=500000000),step('최소 집행 조건 초기화',True,minimum=None)]),
      dict(id='M02',purpose='잘못된 비율과 무관한 변경·취소',turns=setup()+[step('국비70%'),step('보일러 효과지연3개월'),step('재원 변경 취소',True,shares={'source_national':.6,'source_district':.4})]),
      dict(id='M03',purpose='근삿값을 이전 비율로 계산하지 않고 명시적 수정',turns=setup()+[step('국비60~70%'),step('국비60%',True,shares={'source_national':.6,'source_district':.4})]),
      dict(id='M04',purpose='전액 집행과 최소 집행 하한을 구분',turns=[step(BASE+'2027년 연말까지 전액 집행해야 해.'),step(PUBLIC),step(PRESET),step(CLOCK),step(USE),step('전체 재원은2027년1월부터2027년12월까지 최소1억원 집행'),step('전액 집행 의무 대신 최소 집행',True,minimum=100000000)]),
      dict(id='M05',purpose='기존 설비·신규 반응곡선을 보존하는 재정 버전 전환',turns=[
        step('서울 강남구에서2027년1월부터2년간 버스와 보일러를 첫해10억원, 둘째해20억원으로 지원해줘. 기존 버스 장치2대, 준공 후1개월, 기사용 주행량0km.'),step(PUBLIC,True),step('버스 신규 설치분 효과지연6개월',True,schema=5),
        step('국비60% 구비40% 의무 매칭. 국비는2027년1월에6억원 교부. 국비는2028년1월에12억원 교부. 구비는2027년1월에4억원 교부. 구비는2028년1월에8억원 교부. 국비는전체 기간 이월 가능. 구비는전체 기간 이월 가능. 국비는모든 후보에 사용 가능. 구비는모든 후보에 사용 가능. '+USE),
        step(PRESET,True,schema=5,base_schema=4,profile_lag=6),step('버스 신규 설치분 효과지연3개월',True,schema=5,base_schema=4,profile_lag=3)]),
      dict(id='M06',purpose='최소 집행의 잘못된 날짜를 다른 값으로 감추지 않음',turns=setup()+[step('전체 재원은2027년13월부터2027년12월까지 최소1억원 집행'),step('구비는전체 기간 이월 가능'),step('최소 집행 조건 초기화',True,minimum=None)]),
      dict(id='M07',purpose='소스 금액을 매칭 비율로 추정하지 않음',turns=[step('서울 강남구에서2027년1월부터3년간 보일러를 첫해5억원, 둘째해0원, 셋째해0원으로 지원. 국비60% 구비40% 의무 매칭.'),step(PUBLIC),step(PRESET),step(USE),step(CLOCK,True)]),
      dict(id='M08',purpose='버스 제외를 재원 확인 과정에서 뒤집지 않음',turns=[step(BASE),step('버스는 제외하고 보일러만 해줘'),step(PUBLIC),step(PRESET),step(CLOCK),step(USE,True,policies=['boiler'])])]
    write(DIRECTORY/'protocol.json',dict(version='financing_intake_journeys_v1',registered_at=datetime.now(timezone.utc).isoformat(),cases=cases,
      scope='Registered before this replay, after adapter implementation. Public proxy costs/effects and explicit user financing assumptions. Native engine unchanged; not live LLM or observed policy-effect validation. First failures preserved.'))
    print('Registered',len(cases),'flows',sum(len(c['turns']) for c in cases),'turns',flush=True)


def independent_finance(d):
    r=d['request'];n=r['months'];components=('capex','variable_opex','fixed_opex');bills={}
    for p in r['policies']:
        for t in range(n):
            installed=sum(q for at,q in enumerate(d['orders'][p['id']]) if at+p['lead_months']<=t<at+p['lead_months']+p['life_months'])
            installed+=sum(old['quantity'] for old in p['existing'] if t+old['age_months']<p['life_months'])
            bills[p['id'],'capex',t]=d['orders'][p['id']][t]*p['capex_krw'][t]
            bills[p['id'],'variable_opex',t]=installed*p['opex_krw'][t]*p['duty'][t]
            bills[p['id'],'fixed_opex',t]=installed*p.get('fixed_opex_krw',[0]*n)[t]
    assert abs(sum(bills.values())-d['nominal_spend_krw'])<.01
    if r.get('base_schema',r['schema'])!=4:return 0.
    ledger=d['allocation_ledger'];maximum=0.
    for rule in r['financing']['matching']:
        ps=[[p] for p in rule['policies']] if rule['scope']=='per_policy' else [rule['policies']]
        cs=[[c] for c in rule['components']] if rule['cost_basis']=='each_component' else [rule['components']]
        ts=[[t] for t in range(rule['from_month'],rule['through_month']+1)] if rule['timing']=='monthly' else [list(range(rule['from_month'],rule['through_month']+1))]
        for pids,cids,times in product(ps,cs,ts):
            payments={f['id']:sum(x['payment_krw'] for x in ledger if x['fund']==f['id'] and x['policy'] in pids and x['component'] in cids and x['month'] in times) for f in r['funds']}
            total=sum(payments.values())
            for fid,value in payments.items():
                error=abs(value-total*rule['shares'].get(fid,0));maximum=max(maximum,error);assert error<.01
            if d['status']=='conditional_plan':assert abs(total-sum(bills[pid,c,t] for pid,c,t in product(pids,cids,times)))<.01
    for target,actual in zip(r['financing']['minimum_spend'],d['minimum_spend_ledger'],strict=True):
        paid=sum(x['payment_krw'] for x in d['fund_ledger'] if target['from_month']<=x['month_index']<=target['through_month'] and target['fund'] in (None,x['fund']))
        assert abs(paid-actual['payment_krw'])<.01 and abs(max(0,target['minimum_krw']-paid)-actual['shortfall_krw'])<.01
    for fund in r['funds']:
        cash=0
        for row in [x for x in d['fund_ledger'] if x['fund']==fund['id']]:
            cash+=row['grant_krw']-row['payment_krw']-row['expired_krw'];assert abs(cash-row['cash_krw'])<.01
    return maximum


def run(label):
    from clicomap.assistant.conversation import respond,exports
    from clicomap.assistant.conversation_models import validate_result
    from scripts.research.audit_question_flows import resources,independent_costs
    from scripts.research.audit_cohort_scope import independent_response
    import clicomap.assistant.provider as provider
    def forbidden(*a,**k):raise AssertionError('Real LLM calls forbidden')
    provider.request_json=forbidden
    protocol=DIRECTORY/'protocol.json';p=json.loads(protocol.read_text(encoding='utf-8'));initial=code();data=resources();flows=[]
    path=DIRECTORY/(label+'.json')
    if path.exists():raise FileExistsError('Preserve prior runs')
    for case in p['cases']:
        state=None;turns=[]
        for step in case['turns']:
            record=dict(text=step['text'],expected=step,errors=[])
            try:
                state=respond(state,step['text'],data,today='2026-11-05',use_llm=False);out=state.get('result')
                record['answer']=out['summary'] if out else (state.get('clarification') or {}).get('prompt','')
                assert bool(out)==step['result'],'Expected '+('result' if step['result'] else 'clarification')
                if out:
                    validate_result(out);independent_costs(out);assert json.loads(exports(out)['json'])==out
                    d=out['document'];r=d['request'];c=step['checks']
                    for key in ('schema','base_schema'):
                        if key in c:assert r[key]==c[key]
                    if 'minimum' in c:assert (r['financing']['minimum_spend'][0]['minimum_krw'] if r['financing']['minimum_spend'] else None)==c['minimum']
                    if 'shares' in c:assert r['financing']['matching'][0]['shares']==c['shares']
                    if 'profile_lag' in c:assert r['cohort_response'][0]['lag_months']==c['profile_lag']
                    if 'policies' in c:assert sorted(x['id'] for x in r['policies'])==c['policies']
                    record.update(document=d,result_seal=out['seal'],maximum_effect_error=independent_response(d),maximum_finance_error=independent_finance(d))
            except Exception as error:record['errors'].append(type(error).__name__+': '+str(error))
            turns.append(record)
        flows.append(dict(id=case['id'],purpose=case['purpose'],passed=not any(t['errors'] for t in turns),turns=turns));print(case['id'],'PASS' if flows[-1]['passed'] else 'FAIL',flush=True)
    assert code()==initial,'Code changed during replay'
    turns=[t for f in flows for t in f['turns']]
    result=dict(version=p['version'],label=label,protocol_sha256=digest(protocol),producer_sha256=digest(__file__),code_sha256=initial,cases=flows,
       flows=len(flows),passed_flows=sum(f['passed'] for f in flows),turns=len(turns),passed_turns=sum(not t['errors'] for t in turns),numeric_results=sum('document' in t for t in turns),scope=p['scope'])
    write(path,result)
    html='<!doctype html><html lang="ko"><meta charset="utf-8"><title>대화형 매칭·집행 검토</title><style>body{max-width:1180px;margin:32px auto;font:15px/1.7 system-ui}article{border:1px solid #ccc;padding:14px;margin:12px 0}pre{white-space:pre-wrap}</style><h1>대화형 매칭·집행 검토</h1>'
    html+=f'<p>{result["passed_flows"]}/{result["flows"]}흐름 · {result["passed_turns"]}/{result["turns"]}발화</p><p>공개 참고 계수·단가와 명시한 재정 시나리오의 계산입니다. 실제 LLM·회계 관측·인과적 정책효과의 검증이 아닙니다.</p>'
    for f in flows:
        html+='<h2>'+escape(f['id']+' '+f['purpose'])+'</h2>'
        for t in f['turns']:html+='<article><b>'+escape(t['text'])+'</b><p>'+escape(t.get('answer',''))+'</p><pre>'+escape(json.dumps(t['errors'],ensure_ascii=False))+'</pre></article>'
    with (DIRECTORY/(label+'.html')).open('x',encoding='utf-8',newline='\n') as f:f.write(html+'</html>')
    print({k:result[k] for k in ('flows','passed_flows','turns','passed_turns','numeric_results')},flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--register',action='store_true');parser.add_argument('--label');a=parser.parse_args()
    if a.register:register()
    elif a.label:run(a.label)
    else:parser.error('Use --register or --label NAME')
