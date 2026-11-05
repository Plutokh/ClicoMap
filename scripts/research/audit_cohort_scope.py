"""Registered conversation replay plus an independent monthly physical oracle."""
from copy import deepcopy
from datetime import datetime,timezone
from hashlib import sha256
from html import escape
import argparse
import json
import math
from pathlib import Path
import sys

import numpy as np

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
DIRECTORY=ROOT/'data/cohort_scope/2026-11-05'
BASE='서울 강남구에서2027년1월부터2년간 버스와 보일러를 첫해10억원, 둘째해20억원으로 단계적으로 지원해줘. '
OLD='기존 버스 장치2대, 준공 후1개월, 기사용 주행량0km. '
PUBLIC='공개 참고 근거로 계획 만들기'


def step(text,result=False,**checks):return dict(text=text,result=result,checks=checks)


def register():
    from clicomap.assistant.pathway_funds import CARRY
    cases=[
      dict(id='C01',purpose='기존 자산·신규 효과 확인과 예산 변경',turns=[step(BASE+OLD),step(PUBLIC,True),step('버스 효과지연6개월'),step('신규 설치분만',True,profile={'bus':{0:6}}),step('2028년1월 예산25억원',True,profile={'bus':{0:6}})]),
      dict(id='C02',purpose='첫 질문에 기존 자산·시점·신규 조건을 함께 명시',turns=[step(BASE+OLD+'2028년1월부터 버스 신규 설치분 효과지연6개월.'),step(PUBLIC,True,profile={'bus':{12:6}}),step('보일러 효과지연2개월',True,profile={'bus':{12:6}})]),
      dict(id='C03',purpose='서로 다른 발주 세대의 지연과 상승 조건',turns=[step(BASE+OLD),step(PUBLIC,True),step('2028년1월부터 버스 신규 설치분 효과지연6개월',True,profile={'bus':{12:6}}),step('2028년3월부터 버스 신규 설치분 상승 시간상수2개월',True),step('2028년2월부터 버스 신규 설치분 효과지연3개월',True,profile={'bus':{12:6,13:3,14:3}})]),
      dict(id='C04',purpose='음수·소수·범위의 재확인과 취소',turns=[step(BASE+OLD),step(PUBLIC,True),step('버스 신규 설치분 효과지연-1개월'),step('버스 신규 설치분 효과지연6개월',True),step('버스 신규 설치분 효과지연3~6개월'),step('변경 취소',True,profile={'bus':{0:6}})]),
      dict(id='C05',purpose='용도별 지출 상한·운영비 변경 후 효과 조건 보존',turns=[step(BASE+OLD),step(PUBLIC,True),step('버스 신규 설치분 효과지연6개월',True),step('첫해 버스 지출 상한8억원',True,base_schema=2),step('보일러 전체 기간 대당 월 고정 관리비1만원',True,base_schema=2,profile={'bus':{0:6}})]),
      dict(id='C06',purpose='전용 계정과 시차를 함께 보존',turns=[step(BASE+OLD+'첫해 버스 예산8억원, 보일러 예산2억원은 용도를 바꾸지 마.'),step(CARRY),step(PUBLIC,True),step('버스 신규 설치분 효과지연6개월',True,base_schema=3),step('매년6~8월 보일러 가동률0%',True,base_schema=3,profile={'bus':{0:6}})]),
      dict(id='C07',purpose='성과 분기 이후에도 발주별 효과 시계 유지',turns=[step(BASE+OLD+'2027년12월 참여율70%미만이면 2028년1월부터 전체 예산50%.'),step('2027년12월 참여율60%로 가정'),step(PUBLIC,True),step('2028년1월부터 버스 신규 설치분 효과지연6개월',True),step('2027년12월 참여율80%로 가정',True,profile={'bus':{12:6}})]),
      dict(id='C08',purpose='첫 재확인 후 즉시 계산·잘못된 적용 월 보호',turns=[step(BASE+OLD+'버스 효과지연6개월.'),step(PUBLIC),step('신규 설치분만',True),step('2029년1월부터 버스 신규 설치분 효과지연3개월'),step('변경 취소',True,profile={'bus':{0:6}})])]
    path=DIRECTORY/'protocol.json'
    with path.open('x',encoding='utf-8',newline='\n') as f:
        json.dump(dict(version='cohort_scope_journeys_v1',registered_at=datetime.now(timezone.utc).isoformat(),cases=cases,
          scope='Registered before this replay, after implementation. Public proxy costs/effects plus explicit user existing-asset assumptions; not a blind experiment, LLM API benchmark or field policy-effect validation.'),f,ensure_ascii=False,indent=2);f.write('\n')
    print('Registered',len(cases),'flows',sum(len(c['turns']) for c in cases),'utterances',flush=True)


def independent_response(document):
    """Direct scalar sum of declared kernels; no product engine/kernel imports."""
    r=document['request'];n=r['months'];cases=sorted(r['policies'][0]['effects_annual_kg']);species=list(document['totals'])
    total=np.zeros((len(cases),len(species),n))
    for p in r['policies']:
        cohorts=[(None,e['quantity'],-e['age_months'],e['activity_used']) for e in p['existing']]
        cohorts += [(order,q,order+p['lead_months'],0.) for order,q in enumerate(document['orders'][p['id']]) if q]
        for order,quantity,commissioned,used in cohorts:
            lag=p['lag_months'];ramp=p['ramp_months']
            if order is not None:
                choices=[x for x in r.get('cohort_response',[]) if x['policy']==p['id'] and x['from_month']<=order]
                if choices:
                    choice=sorted(choices,key=lambda x:x['from_month'])[-1];lag=choice['lag_months'];ramp=choice['ramp_months']
            for t in range(n):
                age=t-commissioned
                if age<0 or age>=p['life_months']:continue
                activity_ratio=1.
                if 'monthly_effects_kg' in p:
                    activity=p['monthly_activity'][t]*p['duty'][t]
                    actual=min(max(0,p['activity_limit']-used),activity);used+=actual
                    activity_ratio=actual/activity if activity else 0.
                if age<lag:continue
                response=1. if ramp==0 else 1-math.exp(-(age-lag+1)/ramp)
                factor=quantity*p['duty'][t]*response*(1-p['decay_annual'])**(age/12)*activity_ratio
                calendar_month=(int(r['start'][-2:])-1+t)%12
                for ci,case in enumerate(cases):
                    for si,s in enumerate(species):
                        annual=p['effects_annual_kg'][case].get(s)
                        if annual is None:continue
                        value=p['monthly_effects_kg'][case][s][t] if 'monthly_effects_kg' in p else annual*p['seasonal_weights'][calendar_month]
                        total[ci,si,t]+=factor*value
    maximum=0.
    for si,s in enumerate(species):
        for t,row in enumerate(document['monthly']):
            actual=row['effects'][s];expected=[float(total[:,si,t].min()),float(total[:,si,t].max())]
            got=[actual['known_low_kg'],actual['known_high_kg']]
            maximum=max(maximum,max(abs(a-b) for a,b in zip(got,expected)))
            if not np.allclose(got,expected,atol=1e-8,rtol=1e-10):raise AssertionError('Independent cohort response differs: '+s+'/'+str(t))
    return maximum


def run(label):
    from clicomap.assistant.conversation import respond,exports
    from clicomap.assistant.conversation_models import validate_result
    from scripts.research.audit_question_flows import resources,independent_costs
    import clicomap.assistant.provider as provider
    def forbidden(*a,**k):raise AssertionError('No LLM API calls in this audit')
    provider.request_json=forbidden
    path=DIRECTORY/(label+'.json')
    if path.exists():raise FileExistsError('Preserve earlier replay')
    protocol=DIRECTORY/'protocol.json';p=json.loads(protocol.read_text(encoding='utf-8'));data=resources();flows=[]
    def sources():return {str(p.relative_to(ROOT)):sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/'clicomap').rglob('*.py'))}
    code=sources()
    for case in p['cases']:
        state=None;turns=[]
        for step in case['turns']:
            row=dict(text=step['text'],expected=step,errors=[])
            try:
                state=respond(state,step['text'],data,today='2026-11-05',use_llm=False);out=state.get('result')
                row['answer']=out['summary'] if out else state['clarification']['prompt']
                if bool(out)!=step['result']:raise AssertionError('Expected '+('calculated result' if step['result'] else 'clarification'))
                if out:
                    validate_result(out);independent_costs(out)
                    assert json.loads(exports(out)['json'])==out,'Download differs'
                    d=out['document'];r=d['request'];row['maximum_physical_error']=independent_response(d)
                    if 'base_schema' in step['checks']:assert r.get('base_schema',r['schema'])==step['checks']['base_schema']
                    for policy,values in step['checks'].get('profile',{}).items():
                        for month,lag in values.items():assert next(x['lag_months'] for x in r['cohort_response'] if x['policy']==policy and x['from_month']==int(month))==lag
                    row.update(document=d,result_seal=out['seal'])
            except Exception as exc:row['errors'].append(type(exc).__name__+': '+str(exc))
            turns.append(row)
        flows.append(dict(id=case['id'],purpose=case['purpose'],passed=not any(t['errors'] for t in turns),turns=turns))
        print(case['id'],'PASS' if flows[-1]['passed'] else 'FAIL',flush=True)
    if sources()!=code:raise RuntimeError('Code changed during replay')
    all_turns=[t for c in flows for t in c['turns']]
    receipt=dict(version=p['version'],label=label,protocol_sha256=sha256(protocol.read_bytes()).hexdigest(),code_sha256=code,cases=flows,
      flows=len(flows),passed_flows=sum(c['passed'] for c in flows),turns=len(all_turns),passed_turns=sum(not t['errors'] for t in all_turns),
      numeric_results=sum('document' in t for t in all_turns),scope=p['scope'])
    with path.open('x',encoding='utf-8',newline='\n') as f:json.dump(receipt,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')
    html='<!doctype html><html lang="ko"><meta charset="utf-8"><title>기존·신규 설치분 효과 시차 검토</title><style>body{max-width:1120px;margin:36px auto;padding:0 20px;font:15px/1.7 system-ui;color:#183e40}article{border:1px solid #cfdfdb;margin:12px 0;padding:16px}pre{white-space:pre-wrap}</style><h1>발주 시점별 효과 조건과 복합 정책 대화</h1>'
    html+=f"<p>{receipt['passed_flows']}/{receipt['flows']}흐름 · {receipt['passed_turns']}/{receipt['turns']}발화 · 수치 결과 {receipt['numeric_results']}건</p><p>공개 참고 계수·단가와 사용자가 명시한 기존 대수·경과월·기사용량 가정의 계산입니다. 실제 LLM API·현장 인과효과 검증이 아닙니다. 별도 월별 산술로 비용·효과를 확인하고 JSON 다운로드와 대조했습니다.</p><p><a href='{label}.json'>원장·입력·근거·검사 결과</a> · <a href='protocol.json'>등록 질문</a> · <a href='legacy-before.json'>변경 전 4개 버전의 수치 기록</a></p>"
    for c in flows:
        html+='<h2>'+escape(c['id']+' · '+c['purpose'])+'</h2>'
        for t in c['turns']:
            html+='<article><strong>'+escape(t['text'])+'</strong><p>'+escape(t.get('answer',''))+'</p>'
            if t['errors']:html+='<pre>'+escape(json.dumps(t['errors'],ensure_ascii=False))+'</pre>'
            html+='</article>'
    with (DIRECTORY/(label+'.html')).open('x',encoding='utf-8',newline='\n') as f:f.write(html+'</html>')
    print({k:receipt[k] for k in ('flows','passed_flows','turns','passed_turns','numeric_results')},flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--register',action='store_true');parser.add_argument('--label');a=parser.parse_args()
    if a.register:register()
    elif a.label:run(a.label)
    else:parser.error('Use --register, then --label NAME')
