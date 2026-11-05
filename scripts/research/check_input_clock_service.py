"""Check raw/CQR integration, historical compatibility and archived journey evidence."""
import argparse
from datetime import datetime,timezone
from html import escape
from html.parser import HTMLParser
import json
from pathlib import Path
import sys

import pandas as pd

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from scripts.research.audit_input_clock_service import DIRECTORY,digest,save


def audit():
    from clicomap.data_access.forecast_input_clock import load
    from clicomap.reporting.forecast_review import build,validate_result
    actual,lineage,_=load()
    original_path=ROOT/'data/observation_lag/2026-11-05/paired_forecasts.parquet'
    evidence=json.loads((DIRECTORY/'evidence.json').read_text(encoding='utf-8'))
    assert digest(original_path)==evidence['sources'][original_path.relative_to(ROOT).as_posix()]
    original=pd.read_parquet(original_path).replace({'model':{'hgb_pm':'boosted_pm'}})
    pd.testing.assert_frame_equal(original,actual)
    assert not lineage['publication_times_verified'] and not lineage['policy_causal_effect_validated'] and not lineage['default_model_changed']
    for record in json.loads((DIRECTORY/'legacy-baseline.json').read_text(encoding='utf-8')):
        assert build(record['region'],record['start'],record['end'],record['question'])==record['result'],'Pre-integration v2 numeric result changed'
        validate_result(record['result'])
    legacy=json.loads((ROOT/'tests/fixtures/forecast_review_v1_2026_05_02.json').read_text(encoding='utf-8'));validate_result(legacy)
    result=json.loads((DIRECTORY/'journeys-certified.json').read_text(encoding='utf-8'))
    assert result['passed_flows']==12 and result['passed_turns']==44 and result['actual_llm_calls']==0
    numeric=[t for f in result['records'] for t in f['turns'] if 'maximum_numeric_error' in t]
    assert len(numeric)==23 and max(t['maximum_numeric_error'] for t in numeric)<1e-8
    native=json.loads((DIRECTORY/'native-download.json').read_text(encoding='utf-8'));validate_result(native)
    assert native['document']['input_clock']['horizon']==2 and native['document']['focus']['reference']=='boosted_pm'
    viewport=json.loads((DIRECTORY/'viewport-proof.json').read_text(encoding='utf-8'))
    assert viewport['page']==dict(width=1280,height=720,documentHeight=720)
    assert all(0<=viewport[key]['top']<viewport[key]['bottom']<=720 for key in ('chat','download'))
    return dict(raw_replayed_rows=len(actual),input_horizons=2,methods=4,legacy_v2_exact_results=4,legacy_v1_replayed=True,
        flows=12,turns=44,numeric_v3_results=len(numeric),maximum_numeric_error=max(t['maximum_numeric_error'] for t in numeric),
        native_download_replayed=True,native_download_rows=len(native['document']['daily']),viewport_controls_in_bounds=True,
        actual_llm_calls=0,parameter_updates=False,default_model_changed=False,policy_causal_effect_validated=False)


def build():
    receipt=audit();r=json.loads((DIRECTORY/'journeys-certified.json').read_text(encoding='utf-8'))
    html='<!doctype html><html lang="ko"><meta charset="utf-8"><title>자료 시점 대화와 계산 연결 검토</title><style>body{font:15px/1.65 system-ui;max-width:1200px;margin:32px auto;padding:0 24px;color:#173e40}article{border:1px solid #ccd8d8;padding:14px;margin:12px 0}table{border-collapse:collapse}td,th{border:1px solid #ccd8d8;padding:6px}pre{white-space:pre-wrap}</style><h1>자료 시점 대화와 계산 연결 검토</h1>'
    html+='<p>2026-11-05 · 등록12개 흐름·44개 발화, 초기21/44에서 최종44/44. 이전에는 보고서에만 있던 하루 지연 가정의 수치 비교를 대화→결과→보고서와 과거 기록에 연결했습니다. 실제LLM은 호출하지 않았습니다.</p>'
    html+='<p>동결된2025~2026년 후향 예측을 재사용했습니다. 새 학습이나 예측모델 교체를 하지 않았습니다. 원자료·간격별 보정에서129,328개 예측행을 재생했고 기존v2결과4건·v1기록도 유지했습니다. 자료 공개 시각·사전학습 중복·정책의 인과적 감축량·건강편익을 검증한 것은 아닙니다.</p>'
    html+='<h2>표시 방식</h2><p>자료 시점 두 가지를 같은 대상 날짜로 나란히 비교합니다. 질문이 포함률·과소예측이면 그 기준의 지표를 먼저 보여주고, 그래프나 계산시간을 요청하면 해당 탭을 먼저 엽니다. 계산시간은 별도CPU24질의 측정이며 질문기간의 실제 앱 대기시간이나 금전적 운영비가 아닙니다.</p>'
    html+='<h2>재확인과 과거 기록</h2><p>지원하지 않는 입력 시점·모델·요일 선택·농도 방향·여러 평가 기간은 보존하고 재확인합니다. 다른 유효 조건을 수정해도 미해결 조건을 버리지 않습니다. 과거 입력 시점 확인 대기 상태의 원문도 다시 읽고, 그때의 모델을 임의로 바꾸지 않습니다.</p>'
    for f in r['records']:
        html+='<h2>'+escape(f['id'])+'</h2>'
        for t in f['turns']:
            html+='<article><b>'+escape(t['text'])+'</b><p>'+escape(t['answer'])+'</p>'
            d=t.get('document_summary')
            if d and d.get('version')=='question_forecast_review_v3':
                html+='<p>조건: '+escape(str(d['input_clock']))+' · '+escape(str(d['focus']))+'</p><table><tr><th>방법</th><th>시점</th><th>관측/날짜</th><th>MAE</th><th>범위 포함</th></tr>'
                for s in d['clock_scores']:
                    cells=[s['label'],'전날까지' if s['horizon']==1 else '이틀 전까지',str(s['n'])+'/'+str(s['dates']),'-' if s['mae'] is None else f"{s['mae']:.3f}",str(s['hits'])+'/'+str(s['n'])]
                    html+='<tr>'+''.join('<td>'+escape(str(c))+'</td>' for c in cells)+'</tr>'
                html+='</table>'
            html+='</article>'
    html+='<h2>남은 범위</h2><p>모델의 실제 오차는 그대로입니다. 시점과 질문 조건에 따라 이를 더 정확히 조회할 수 있게 연결한 변경입니다. 다중 정책·재원·현장 감축효과와 지역 대기화학·건강편익 검증은 별도 과제입니다.</p></html>'
    with (DIRECTORY/'review.html').open('x',encoding='utf-8',newline='\n') as file:file.write(html)
    save(DIRECTORY/'integration-check.json',receipt)
    save(DIRECTORY/'release-manifest.json',dict(created_at=datetime.now(timezone.utc).isoformat(),files={p.name:digest(p) for p in DIRECTORY.iterdir() if p.is_file() and p.name!='release-manifest.json'},
        audit=receipt,recorded_journey_product_sha256=r['product_sha256'],scope='Archived execution and numeric/source replay. Product code hashes record that execution; they are not a permanent ban on subsequent compatible development.'))
    print(receipt,flush=True)


def check():
    record=json.loads((DIRECTORY/'release-manifest.json').read_text(encoding='utf-8'))
    for name,expected in record['files'].items():assert digest(DIRECTORY/name)==expected,name+' changed'
    assert audit()==record['audit']
    class Structure(HTMLParser):
        articles=0;bad=[]
        def handle_starttag(self,tag,attrs):
            if tag=='article':self.articles+=1
            if tag in ('script','iframe'):self.bad.append(tag)
    parser=Structure();parser.feed((DIRECTORY/'review.html').read_text(encoding='utf-8'));assert parser.articles==44 and not parser.bad
    print('PASS: packaged raw/CQR replay, exact old outputs,44turn numeric evidence, archive hashes and report structure',record['audit'],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('stage',choices=['build','check']);globals()[p.parse_args().stage]()
