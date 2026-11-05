"""Replay registered dialogues against original research arithmetic and exports."""
import argparse
from html import escape
from html.parser import HTMLParser
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from scripts.research.audit_regional_service import DIRECTORY,digest,save,expectation
from scripts.research.verify_regional_service import verify_result


def replay():
    from clicomap.assistant.conversation import respond,exports
    from scripts.research.audit_question_flows import resources
    import clicomap.assistant.provider as provider
    provider.request_json=lambda *a,**k: (_ for _ in ()).throw(AssertionError('No real LLM calls permitted'))
    protocol=json.loads((DIRECTORY/'journey-protocol.json').read_text(encoding='utf-8'))
    assert digest(ROOT/'scripts/research/regional_service_cases.py')==protocol['corpus_sha256']
    before={p.relative_to(ROOT).as_posix():digest(p) for p in (ROOT/'clicomap').rglob('*.py')}
    data=resources();records=[];numeric=[]
    for case in protocol['flows']:
        state=None;turns=[]
        for item in case['turns']:
            state=respond(state,item['text'],data,today='2026-11-05')
            errors=expectation(state,item['expected'])
            assert not errors,(case['id'],item['text'],errors)
            out=state.get('result');trace=None
            if out and out.get('document',{}).get('version')=='question_forecast_review_v4':
                trace=verify_result(out);files=exports(out)
                assert json.loads(files['json'])==out
                numeric.append(trace)
            turns.append(dict(text=item['text'],answer=state['messages'][-1]['content'],pending=state.get('forecast_context',{}).get('review_issues',{}),
                numeric=trace,conditions=None if not out else out['adapter_request']['fields'],metrics=None if not out else out['metrics']))
        records.append(dict(id=case['id'],turns=turns))
    after={p.relative_to(ROOT).as_posix():digest(p) for p in (ROOT/'clicomap').rglob('*.py')}
    assert before==after,'Code changed during execution'
    # Exact previous output documents, not newly generated expected fixtures.
    from clicomap.reporting.forecast_review import build,validate_result
    old=json.loads((ROOT/'data/forecast_input_clock/2026-11-05/legacy-baseline.json').read_text(encoding='utf-8'))
    for row in old:
        assert build(row['region'],row['start'],row['end'],row['question'])==row['result']
        validate_result(row['result'])
    for name in ['tests/fixtures/forecast_review_v1_2026_05_02.json','data/forecast_input_clock/2026-11-05/native-download.json']:
        validate_result(json.loads((ROOT/name).read_text(encoding='utf-8')))
    return dict(protocol_sha256=digest(DIRECTORY/'journey-protocol.json'),flows=len(records),turns=sum(len(r['turns']) for r in records),
        numeric_results=len(numeric),maximum_numeric_error=max(r['maximum_difference'] for r in numeric),records=records,
        product_sha256=after,legacy_v2_exact_results=len(old),legacy_v1_replayed=True,legacy_v3_replayed=True,
        actual_llm_calls=0,new_model_fitting=False,default_model_changed=False,policy_causal_effect_validated=False)


def build():
    record=replay();save(DIRECTORY/'certified.json',record)
    before=json.loads((DIRECTORY/'before.json').read_text(encoding='utf-8'))
    html='<!doctype html><html lang="ko"><meta charset="utf-8"><title>6지역 대화·경보 연결 검토</title><style>body{font:15px/1.7 system-ui;max-width:1200px;margin:32px auto;padding:0 24px;color:#173f40}article{border:1px solid #cad8d8;margin:12px 0;padding:16px}pre{white-space:pre-wrap}</style><h1>6지역 대화·경보 연결 검토</h1>'
    html+=f'<p>2026-11-05 · 등록{record["flows"]}개 흐름·{record["turns"]}개 발화. 연결 전{before["passed_turns"]}/{before["turns"]}, 현재 모든 등록 조건·재확인·계산 검사를 통과했습니다. 실제LLM은 호출하지 않았습니다.</p>'
    html+='<p>기존 연구의 동결 관측·예측을 재사용했습니다. 새 학습이나 운영 모델 교체를 하지 않았습니다. 질문한 지역·기간·자료 시점·채점 조건과 경보 규칙을 보존합니다. 미탐은 과소예측과 다른 지표이며, 상한을 초과확률로 해석하지 않습니다. 경보 조건이 불명확하거나 원장이 없는 기간/방법은 재확인합니다.</p>'
    html+='<p>경보 미탐·오탐은 전체 평가 관측으로 계산하고, 조건 진입일 미탐은 별도로 표시합니다. 실제 공식 발령이나 정책 시행 비용·감축량을 재현한 것이 아닙니다.6지역은 전국 대표 표본이 아닙니다. 학습 종료2024-06-30·보정2024년 하반기 밖의 후향 자료이며, 처음 보는 블라인드 검증·Timestral 사전학습 중복·당시 공개 시각은 입증하지 못했습니다.</p>'
    for case in record['records']:
        html+='<h2>'+escape(case['id'])+'</h2>'
        for turn in case['turns']:
            html+='<article><b>'+escape(turn['text'])+'</b><p>'+escape(turn['answer'])+'</p>'
            if turn['pending']:html+='<p>확인 대기: '+escape(str(turn['pending']))+'</p>'
            if turn['conditions']:html+='<details><summary>계산 전달 조건</summary><pre>'+escape(json.dumps(turn['conditions'],ensure_ascii=False,indent=2))+'</pre></details>'
            html+='</article>'
    html+='<h2>추가 검증과 한계</h2><p>관련 검사에는 등록 문장 외의95% 범위 재확인 유지, 연도만 있는 첫 미탐 질문, 하한·미만/이하 조건, 과거 분석 복원, 결과 재봉인 위조 거절, 원본 바이트 변경 감지, 독립 입력 폴더 복사도 포함합니다. 등록54발화 성공률을 일반 자유 문장이나 실제LLM 해석 성공률로 주장하지 않습니다. 여러 정책의 조건부 시행·예산·인과효과 연결과 고농도 시작 예측 개선은 계속 필요한 작업입니다.</p></html>'
    with (DIRECTORY/'review.html').open('x',encoding='utf-8',newline='\n') as f:f.write(html)
    save(DIRECTORY/'release-manifest.json',dict(files={p.name:digest(p) for p in DIRECTORY.iterdir() if p.is_file() and p.name!='release-manifest.json'},
        summary={k:record[k] for k in ['flows','turns','numeric_results','maximum_numeric_error','actual_llm_calls','new_model_fitting','default_model_changed','policy_causal_effect_validated']},
        producer_sha256=digest(__file__),scope='Recorded execution hashes describe this run, not a permanent ban on compatible later development'))
    print({k:record[k] for k in ['flows','turns','numeric_results','maximum_numeric_error','legacy_v2_exact_results','legacy_v1_replayed','legacy_v3_replayed']},flush=True)


def check():
    manifest=json.loads((DIRECTORY/'release-manifest.json').read_text(encoding='utf-8'))
    for name,expected in manifest['files'].items():assert digest(DIRECTORY/name)==expected,name+' changed'
    current=replay()
    for key,value in manifest['summary'].items():assert current[key]==value,key+' changed'
    class Structure(HTMLParser):
        articles=0;bad=[]
        def handle_starttag(self,tag,attrs):
            if tag=='article':self.articles+=1
            if tag in ('script','iframe'):self.bad.append(tag)
    parser=Structure();parser.feed((DIRECTORY/'review.html').read_text(encoding='utf-8'))
    assert parser.articles==54 and not parser.bad
    print('PASS: registered54turns, original numeric/decision replay, exports, exact legacy results and report/archive structure',manifest['summary'],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('stage',choices=['build','check']);globals()[p.parse_args().stage]()
