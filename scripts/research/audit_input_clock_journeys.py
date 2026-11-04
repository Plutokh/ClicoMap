"""Question sequences must not silently discard observational availability."""
import argparse
from datetime import datetime,timezone
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
DIRECTORY=ROOT/'data/observation_lag/2026-11-05'
RELEASE='관측자료 지연 조건을 해제하고 기존 관측 입력 기준으로 비교해줘'


def save(path,value):
    with path.open('x',encoding='utf-8',newline='\n') as f:
        json.dump(value,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')


def register():
    def step(text,kind=None,**expect):return dict(text=text,kind=kind,expect=expect)
    initial='서울 강남구2025년 PM2.5 예측 정확도를 비교해줘'
    winter='서울 송파구2026년1월부터4월까지 PM2.5 예측 오차를 비교해줘'
    cases=[
      dict(id='I01',turns=[step(initial,'forecast_review'),step('전날 관측자료가 없고 하루 늦게 들어오면 포함률은?',clock_pending=True),
        step('2026년1월부터4월까지는?',clock_pending=True),step(RELEASE,'forecast_review',start='2026-01-01',end='2026-04-30')]),
      dict(id='I02',turns=[step('서울 전체25구2025년 관측자료가24시간 지연되면 PM2.5 예측 오차는?',clock_pending=True),
        step('Timestral PM 단독으로 볼게',clock_pending=True),step(RELEASE,'forecast_review',reference='timestral_pm')]),
      dict(id='I03',turns=[step(winter,'forecast_review'),step('이틀 전 관측까지만 사용하면 포함률은?',clock_pending=True),
        step('그래프로 보여줘',clock_pending=True),step(RELEASE,'forecast_review',start='2026-01-01')]),
      dict(id='I04',turns=[step('서울 강남구2026년5월2일 PM2.5 예측과 실제 오차는?','forecast_review'),
        step('전일 관측자료를 제외하면 예측 오차는?',clock_pending=True),step(RELEASE,'forecast_review',start='2026-05-02')]),
      dict(id='I05',turns=[step(winter,'forecast_review'),step('관측자료가 이틀 늦게 들어올 때도 같은 정확도야?',clock_pending=True),
        step('서울 노원구로 바꿔줘',clock_pending=True),step(RELEASE,'forecast_review',region='11350')]),
      dict(id='I06',turns=[step('서울 강남구에서2027년1월부터2년간 버스와 보일러를 첫해10억원, 둘째해20억원으로 단계적으로 지원해줘'),
        step('공개 참고 근거로 계획 만들기','pathway'),step(initial,'forecast_review'),
        step('전날 관측자료가 없으면 포함률은?',clock_pending=True),step('이전 정책 검토로 돌아가기',restored_policy=True)]),
      dict(id='I07',turns=[step('서울 강남구2025년 관측농도35초과로 급상승한 날 PM2.5 예측 포함률은?','forecast_review',subset='onset'),
        step('관측농도35이하인 날로 바꿔줘','forecast_review',subset='absolute')])]
    save(DIRECTORY/'question-protocol.json',dict(registered_at=datetime.now(timezone.utc).isoformat(),cases=cases,
        code_sha256=sha256((ROOT/'clicomap/planning/forecast_review_focus.py').read_bytes()).hexdigest(),
        expected='A new unsupported availability condition must not reuse default one-step scores. Preserve region/date/method and suspended policy. Require explicit release; method/date change alone is insufficient.',
        scope='Local contract journeys, no real LLM; retrospective archive, not blind. Some failures were already manually observed.'))
    print('Registered',len(cases),'flows',sum(len(c['turns']) for c in cases),'turns',flush=True)


def run(label):
    from clicomap.assistant.conversation import respond,exports
    from scripts.research.audit_question_flows import resources,independent_costs
    from scripts.research.audit_cohort_scope import independent_response
    from scripts.research.audit_holdout_journeys import raw_tables,independent_forecast
    import clicomap.assistant.provider as provider
    provider.request_json=lambda *a,**kw:(_ for _ in ()).throw(AssertionError('Provider forbidden'))
    p=json.loads((DIRECTORY/'question-protocol.json').read_text(encoding='utf-8'));data=resources();tables,hashes=raw_tables();records=[]
    for case in p['cases']:
        state=None;turns=[]
        for step in case['turns']:
            rec=dict(text=step['text'],expected=step,errors=[])
            try:
                state=respond(state,step['text'],data,today='2026-11-05',use_llm=False);out=state.get('result');e=step['expect']
                rec.update(kind=(out or {}).get('kind'),answer=(out or {}).get('summary') or (state.get('clarification') or {}).get('prompt',''))
                assert (out or {}).get('kind')==step['kind'],'Unexpected result kind'
                if e.get('clock_pending'):
                    assert (state.get('forecast_context') or {}).get('focus_issue',{}).get('keys')==['input_clock'],'Availability constraint lost'
                if e.get('restored_policy'):
                    draft=state['fields']['pathway_draft']; assert draft['years']==2
                    assert [draft['annual_budgets'].get(i,draft['annual_budgets'].get(str(i))) for i in range(2)]==[1000000000,2000000000]
                if out:
                    assert json.loads(exports(out)['json'])==out
                    rec['result_seal']=out['seal']
                    if out['kind']=='forecast_review':
                        doc=out['document']
                        for k in ('start','end','region'):
                            if k in e:assert doc[k]==e[k],k+' changed'
                        for k in ('reference','subset'):
                            if k in e:assert doc['focus'][k]==e[k],k+' changed'
                        maximum,scores=independent_forecast(out,tables); rec.update(maximum_score_error=maximum,scores=scores)
                    else:
                        independent_costs(out);rec['maximum_effect_error']=independent_response(out['document'])
            except Exception as exc:rec['errors'].append(type(exc).__name__+': '+str(exc))
            turns.append(rec)
        records.append(dict(id=case['id'],turns=turns,passed=not any(t['errors'] for t in turns)))
    receipt=dict(flows=len(records),passed_flows=sum(f['passed'] for f in records),turns=sum(len(f['turns']) for f in records),
        passed_turns=sum(not t['errors'] for f in records for t in f['turns']),records=records,source_hashes=hashes,
        product_sha256={str(path.relative_to(ROOT)).replace('\\','/'):sha256(path.read_bytes()).hexdigest() for path in sorted((ROOT/'clicomap').rglob('*.py'))},actual_llm_calls=0)
    save(DIRECTORY/('questions-'+label+'.json'),receipt)
    print({k:receipt[k] for k in ('flows','passed_flows','turns','passed_turns')},flush=True)
    for f in records:
        for t in f['turns']:
            if t['errors']:print(f['id'],t['text'],t['errors'],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--register',action='store_true');p.add_argument('--label');a=p.parse_args()
    if a.register:register()
    elif a.label:run(a.label)
    else:p.error('Use --register or --label NAME')
