"""Reproduce the frozen novice corpus; never invoke or export LLM credentials.

Each question starts independently. Bounded continuations add declared evaluation
context only when the program asks. Policy substitutions, illustrative reduction
rates, and period/scope changes are deliberately NOT accepted as completed tasks.
This is a coverage audit, not an automatic success-rate grader.
"""
from pathlib import Path
import argparse
from collections import Counter
import csv
import hashlib
from html import escape
import json
import re
import subprocess
import sys
import time
import traceback

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
CORPUS=ROOT/'data/evaluations/2026-10-29/novice_questions.json'
HASH='e7bcf5b5a0ecddbfb466f4aba4fff4c3563c4f91cba16363f0f697949b9c07ee'
TODAY='2026-10-29'


def continuation(state,original,used):
    """Only explicitly acknowledged, bounded additions; no invented efficacy."""
    prompt=(state.get('clarification') or {}).get('prompt','')
    choices=(state.get('clarification') or {}).get('choices',[])
    from clicomap.assistant.portfolio_parse import CONFIRM
    if state.get('route')=='specialist':return None,'세부 모형의 대화 연결 필요'
    if state['fields'].get('calendar_recheck'):return None,'원래 평가 일정의 모호성·모순을 사용자가 확인해야 함'
    if any(x in prompt for x in ('동명 지역','시 전체 집계','여러 곳으로','여러 개로')):return None,'지역·목적 범위의 사용자 결정 필요'
    if '설명용 목표·비용 가정 사용' in choices:return None,'실제 정책 효과·비용 근거 필요; 임의 감축률로 대체하지 않음'
    if '연결된 차량 장치·LNG 보일러로 검토' in choices:return None,'원래 정책을 다른 두 정책으로 대체해야 하므로 중단'
    if any(x in prompt for x in ('전체 사업비','자체재원')) and '합산 공공지원금 예산으로 검토' in choices:return None,'원래 지출 주체·총사업비 조건의 근거 필요'
    period_guard=any(x in prompt for x in ('소수 부분','1년 반','3년 이내','1~3년입니다','현재 장치 근거','현재 장치 성능'))
    # Earlier adapters rejected six-month requests. The calendar adapter now
    # supports them, and "1~36개월" must not be read as an unsupported "6개월".
    period_guard=period_guard or bool(re.search(r'(?<!\d)6\s*개월',prompt)) and not (state['fields'].get('calendar_mode') or state['fields'].get('feasibility_mode'))
    if period_guard:return None,'원래 기간을 유지하는 계산 연결 필요'
    if any(x in prompt for x in ('신청 가구','범위로 말씀')):return None,'실제 참여·예산 범위의 사용자 결정 필요'
    action=None
    from clicomap.assistant.capacity_intake import REFERENCE,DESIGN_UNIT,FINANCIAL_ONLY
    from clicomap.assistant.inventory_proxy_intake import CONFIRM as INVENTORY_CONFIRM
    if FINANCIAL_ONLY in choices:return None,'원래 평가 기준과 별도 재정상 물량 검토의 사용자 결정 필요'
    if INVENTORY_CONFIRM in choices:
        if state['fields'].get('evidence_preference')=='observed_only':return None,'실측 전용 요청은 공동 연료계수 대용 시나리오로 변경하지 않음'
        action=INVENTORY_CONFIRM
    elif any(x in choices for x in (REFERENCE,DESIGN_UNIT)):
        if re.search(r'지금\s*신청|현재\s*(?:신청|공고)|잔여\s*(?:재원|물량)|실제로?\s*몇|지난해|작년',original):return None,'현재·실제·과거 사업의 질문을 신규 설계 물량으로 자동 변경하지 않음'
        action=next(x for x in choices if x in (REFERENCE,DESIGN_UNIT))
    elif CONFIRM in choices:action=CONFIRM
    elif choices and choices[0] in ('서울 강남구','울산 남구') and 'region' not in state['fields']:action='서울 강남구'
    elif '평가할 연수' in prompt and not {'years','period_months','calendar_end'}&state['fields'].keys():action='1년 동안 검토합니다.'
    elif '시행 일수' in prompt and 'days' not in state['fields']:action='이틀 동안 검토합니다.'
    elif ('공공지원금 합계 예산은' in prompt or (state.get('pending_recheck') or {}).get('keys')==['budget_million'] and (state.get('pending_recheck') or {}).get('origin')=='model_missing_input') and 'budget_million' not in state['fields']:action='공공지원금 합계 예산1억원'
    elif '무엇을 우선해서' in prompt:
        declared=[k for k,v in state['fields'].items() if k.endswith('_minimum_tonnes') and v is not None]
        if len(declared)>1 and not state['fields'].get('objective') and not state['fields'].get('portfolio_goal'):
            return None,'동시 목표의 가능성 질문에 없는 추가 우선순위는 사용자 결정 필요'
        action='직접 PM2.5 감축량 최대' if state['fields'].get('objective')!='min_cost' else '직접 PM2.5 우선'
    if action and action not in used:return action,'평가자가 재확인에 추가한 가상 조건; 원문·실측 사실과 구분'
    return None,'추가 자료·사용자 결정 또는 모형 연결 필요'


def run(output):
    from clicomap.assistant.conversation import new_state,respond
    from clicomap.assistant.conversation_models import validate_result
    from clicomap.dashboard.conversation_workspace import _resources
    raw=CORPUS.read_bytes();assert hashlib.sha256(raw).hexdigest()==HASH
    cases=json.loads(raw)['questions'];assert len(cases)>=100
    if output.exists():raise ValueError('기존 평가 결과를 덮어쓰지 않습니다. 새 출력 폴더를 지정하세요.')
    output.mkdir(parents=True)
    r,warnings=_resources()
    metadata=dict(corpus_sha256=HASH,today=TODAY,live_ai=False,continuation_version='bounded_context_v8_explicit_explanation_dispositions',
        code_head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        working_tree_diff_sha256=hashlib.sha256(subprocess.check_output(['git','diff','--','clicomap/assistant'],cwd=ROOT)).hexdigest(),
        assistant_source_sha256={p.name:hashlib.sha256(p.read_bytes().replace(b'\r\n',b'\n')).hexdigest() for p in sorted((ROOT/'clicomap/assistant').glob('*.py'))},
        model_source_sha256={p.relative_to(ROOT).as_posix():hashlib.sha256(p.read_bytes().replace(b'\r\n',b'\n')).hexdigest()
            for folder in ('assistant','planning','scenarios','reporting','data_access') for p in sorted((ROOT/'clicomap'/folder).glob('*.py'))},
        evaluator_sha256=hashlib.sha256(Path(__file__).read_bytes().replace(b'\r\n',b'\n')).hexdigest(),
        regions=len(r['regions']),capss_rows=len(r['capss']),warnings=warnings,
        grading='dispositions only; no automatic final success/accuracy rate',max_followups=6)
    rows=[]
    for case in cases:
        started=time.monotonic();turns=[];state=new_state();error=None;reason=''
        question=case['question'];used=[]
        for index in range(7):
            try:
                state=respond(state,question,r,today=TODAY)
                result=state.get('result')
                if result:validate_result(result)
                turns.append(dict(user=question,added_context=index>0,answer=state['messages'][-1]['content'],
                    route=state.get('route'),fields=state['fields'],clarification=state.get('clarification'),
                    explanation=state.get('explanation'),result_kind=(result or {}).get('kind'),result_seal=(result or {}).get('seal')))
                if result:reason='동의한 조건 안의 수치 결과; 원래 정책 전체·현장 타당성의 완료 판정은 아님';break
                question,reason=continuation(state,case['question'],used)
                if not question:
                    explanation=state.get('explanation')
                    if explanation and not state.get('clarification'):
                        reason=('설명 제공; 수치 요청의 자료·조건 또는 모형 연결 필요' if explanation.get('numeric_request_preserved')
                            else '출처에 근거한 범위 설명; 수치·현장 타당성은 산출하지 않음')
                    break
                used.append(question)
            except Exception as exc:
                error=dict(type=type(exc).__name__,message=str(exc),traceback=traceback.format_exc());break
        result=state.get('result')
        explanation=state.get('explanation')
        row=dict(**case,turns=turns,error=error,elapsed_seconds=round(time.monotonic()-started,3),
            disposition='exception' if error else 'conditional_numeric' if result else 'partial_explanation_and_pending' if explanation and explanation.get('numeric_request_preserved') else 'explanatory_response' if explanation else 'specialist_handoff' if state.get('route')=='specialist' else 'needs_inputs_or_model',
            stop_reason=reason,final_route=state.get('route'),final_fields=state.get('fields'),
            first_status='numeric_result' if turns and turns[0]['result_kind'] else 'partial_explanation' if turns and turns[0]['explanation'] and turns[0]['explanation'].get('numeric_request_preserved') else 'explanatory_response' if turns and turns[0]['explanation'] else 'specialist_handoff' if turns and turns[0]['route']=='specialist' else 'clarification',
            adapter_request=(result or {}).get('adapter_request'),model_request=(result or {}).get('document',{}).get('request'))
        rows.append(row)
        with (output/'cases.jsonl').open('a',encoding='utf-8') as f:f.write(json.dumps(row,ensure_ascii=False)+'\n')
        print(case['id'],row['disposition'],len(turns),'turns',flush=True)
    metadata.update(total=len(rows),exceptions=sum(x['error'] is not None for x in rows),
        first_dispositions=dict(Counter(x['first_status'] for x in rows)),
        first_routes=dict(Counter(str(x['turns'][0]['route']) for x in rows if x['turns'])),
        continued_dispositions=dict(Counter(x['disposition'] for x in rows)))
    (output/'summary.json').write_text(json.dumps(metadata,ensure_ascii=False,indent=2),'utf-8')
    with (output/'responses.csv').open('w',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f);writer.writerow(['id','분야','질문','최초 응답','최종 구분','계속 검토할 이유','대화','계산 입력'])
        for row in rows:writer.writerow([row['id'],row['topic'],row['question'],row['turns'][0]['answer'] if row['turns'] else '',row['disposition'],row['stop_reason'],json.dumps(row['turns'],ensure_ascii=False),json.dumps(row['model_request'],ensure_ascii=False)])
    esc=lambda value:escape(str(value),quote=True)
    cards=[]
    for row in rows:
        turns=''.join('<article><strong>사용자'+(' · 평가자가 추가한 조건' if t['added_context'] else '')+'</strong><p>'+esc(t['user'])+'</p><strong>도구 응답</strong><p>'+esc(t['answer'])+'</p><details><summary>실제 해석 조건</summary><pre>'+esc(json.dumps(t['fields'],ensure_ascii=False,indent=2))+'</pre></details></article>' for t in row['turns'])
        cards.append('<section data-search="'+esc(row['id']+' '+row['topic']+' '+row['question']+' '+row['disposition'])+'"><h2>'+esc(row['id'])+' · '+esc(row['topic'])+'</h2><p class="q">'+esc(row['question'])+'</p><p>'+esc(row['disposition'])+' · '+esc(row['stop_reason'])+'</p><details><summary>개별 대화 '+str(len(row['turns']))+'턴과 계산 조건</summary>'+turns+'</details></section>')
    html='''<!doctype html><html lang="ko"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>정책 질문144개 평가</title><style>body{font:15px/1.7 system-ui;color:#243c44;background:#f3f6f6;margin:0}main{max-width:1080px;margin:auto;padding:28px}header{background:white;position:sticky;top:0;padding:16px;box-shadow:0 2px 8px #0001}input{padding:12px;width:90%;font:inherit}section{background:white;padding:22px;border:1px solid #dae4e5;border-radius:12px;margin:18px 0}h2{font-size:18px}article{border-left:3px solid #35828a;padding:8px 18px;margin:16px 0}.q{font-size:18px}pre{white-space:pre-wrap;overflow-wrap:anywhere}summary{cursor:pointer}section[hidden]{display:none}</style><main><header><h1>모델을 모르는 사용자의 정책 질문144개</h1><p>로컬 해석·실제 자료·계산 경로 평가입니다. 실제 LLM API 정확도나 최종 답변 가능률이 아닙니다. 후속 가상 조건·대용값 동의는 원문 및 실측 자료와 구분합니다. 다른 정책으로 변경하거나 임의 감축률을 넣는 선택은 자동 수락하지 않았습니다.</p><input id="filter" placeholder="질문·분야·번호 검색" aria-label="질문 검색"></header>'''+''.join(cards)+'''</main><script>document.querySelector('#filter').addEventListener('input',e=>{const q=e.target.value.toLowerCase();document.querySelectorAll('section').forEach(s=>s.hidden=!s.dataset.search.toLowerCase().includes(q))})</script></html>'''
    (output/'review.html').write_text(html,'utf-8')
    print(json.dumps(metadata,ensure_ascii=False),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    run(parser.parse_args().output.resolve())
