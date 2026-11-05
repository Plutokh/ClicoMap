"""Check exact content parity before reporting the registered local timings."""
from hashlib import sha256
from html import escape
import argparse
import json
from pathlib import Path
from statistics import median
import sys

ROOT=Path(__file__).resolve().parents[2]
DIRECTORY=ROOT/'data/flow_latency/2026-11-05'
def digest(p):return sha256(Path(p).read_bytes()).hexdigest()
def read(name):return json.loads((DIRECTORY/name).read_text(encoding='utf-8'))


def summarize(after_label='after'):
    protocol=read('protocol.json');rows=[]
    for route in ('pathway','forecast_review'):
        before=read('before-'+route+'.json');after=read(after_label+'-'+route+'.json')
        for receipt in (before,after):
            assert receipt['protocol_sha256']==digest(DIRECTORY/'protocol.json')
            assert receipt['actual_llm_api_calls']==0
            assert [t['text'] for t in receipt['turns']]==protocol['questions'][route]
        assert before['producer_sha256']==digest(DIRECTORY/'definitions/baseline-producer.py')
        assert after['producer_sha256']==digest(ROOT/'scripts/research/profile_policy_flow.py')
        assert before['turns']==after['turns'],'Result seals/request/clarification/history changed'
        assert before['resource_signatures']==after['resource_signatures'],'Resource versions changed'
        assert all(digest(ROOT/p)==h for p,h in after['code_sha256'].items()),'Measured product code changed'
        for name,stage in [('warm_resources','repeat_view_resources'),('repeat_exports','repeat_view_bundle')]:
            a=[s['ms'] for s in before['stages'] if s['stage']==stage];b=[s['ms'] for s in after['stages'] if s['stage']==stage]
            assert len(a)==len(b)>0
            rows.append(dict(route=route,stage=name,n=len(a),before_ms=median(a),after_ms=median(b),reduction_fraction=1-median(b)/median(a)))
        for receipt,label in ((before,'before'),(after,'after')):
            repeat={}
            for s in receipt['stages']:
                if s['stage'].startswith('repeat_view_'):repeat[(s['turn'],s['repeat'])]=repeat.get((s['turn'],s['repeat']),0)+s['ms']
            rows.append(dict(route=route,stage='resource_and_export_repeat',label=label,n=len(repeat),median_ms=median(repeat.values())))
    return dict(version='local_policy_flow_latency_report_v1',exact_content_parity=True,rows=rows,
      source_files={name:digest(DIRECTORY/name) for name in ['protocol.json']+[label+'-'+route+'.json' for label in ('before',after_label) for route in ('pathway','forecast_review')]},
      scope=protocol['scope'],interpretation='Two registered local workflows, one fresh process per route before/after. Existing OS cache and uncontrolled background load. No actual provider/browser timing, training, accuracy gain or live forecast claim. A cache hit still hashes the full body and current source contents; misses use existing replay validation.')


def main(mode,after_label='after'):
    summary=summarize(after_label);name='report' if after_label=='after' else 'report-'+after_label;path=DIRECTORY/(name+'.json')
    if mode=='check':
        assert read(path.name)==summary
        manifest=read('artifacts.json')
        assert all(digest(DIRECTORY/name)==h for name,h in manifest.items())
        print('Timing/content/source parity PASS');return
    with path.open('x',encoding='utf-8',newline='\n') as f:json.dump(summary,f,ensure_ascii=False,indent=2);f.write('\n')
    html='<!doctype html><html lang="ko"><meta charset="utf-8"><title>로컬 정책 흐름 처리시간</title><style>body{font:15px/1.7 system-ui;max-width:1080px;margin:32px auto}td,th{border:1px solid #ccc;padding:8px}table{border-collapse:collapse}</style><h1>로컬 정책 흐름 처리시간</h1><p>등록한 질문·수치 결과·지역 자료 버전·기록 형태가 수정 전후 완전히 같습니다. 실제 LLM이나 브라우저 대기시간을 측정한 것은 아닙니다.</p><table><tr><th>경로</th><th>반복 처리</th><th>표본 수</th><th>이전 ms</th><th>이후 ms</th><th>감소</th></tr>'
    for row in summary['rows']:
        if 'before_ms' not in row:continue
        html+='<tr>'+''.join('<td>'+escape(str(v))+'</td>' for v in [row['route'],row['stage'],row['n'],round(row['before_ms'],2),round(row['after_ms'],2),str(round(row['reduction_fraction']*100,1))+'%'])+'</tr>'
        print(row['route'],row['stage'],round(row['before_ms'],2),'->',round(row['after_ms'],2),'ms',flush=True)
    html+='</table><p>'+escape(summary['interpretation'])+'</p></html>'
    with (DIRECTORY/(name+'.html')).open('x',encoding='utf-8',newline='\n') as f:f.write(html)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('mode',choices=('build','check'));parser.add_argument('--after-label',default='after');a=parser.parse_args();main(a.mode,a.after_label)
