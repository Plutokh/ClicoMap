"""Publish reproducible question outcomes and full-period retrospective accuracy."""
import argparse
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from scripts.research.audit_holdout_journeys import DIRECTORY,MAPPING,raw_tables,scalar_scores,digest,write,code_hashes


def summary(label):
    receipt=json.loads((DIRECTORY/(label+'.json')).read_text(encoding='utf-8'))
    protocol=json.loads((DIRECTORY/'protocol.json').read_text(encoding='utf-8'))
    assert receipt['protocol_sha256']==digest(DIRECTORY/'protocol.json')
    assert digest(ROOT/'scripts/research/holdout_journey_cases.py')==protocol['cases_sha256']
    assert receipt['producer_sha256']==digest(ROOT/'scripts/research/audit_holdout_journeys.py')
    assert receipt['code_sha256']==code_hashes(),'Product changed after final question replay'
    for expected,flow in zip(protocol['cases'],receipt['cases'],strict=True):
        assert [t['expected'] for t in flow['turns']]==expected['turns']
    from clicomap.data_access.forecast_review import load
    _,lineage=load()  # Existing full source/checksum/replay checks, never train.
    tables,sources=raw_tables();assert sources==receipt['source_sha256']
    scores=[]
    for alias,(directory,model) in MAPPING.items():
        frame=tables[directory];frame=frame.loc[frame.model.eq(model)]
        for period,part in frame.groupby('period',sort=True):
            for subset,selected in [('all',part),('35',part.loc[part.observed.gt(35)])]:
                scores.append(dict(period=str(period),model=alias,subset=subset,start=part.date.min().date().isoformat(),end=part.date.max().date().isoformat(),**scalar_scores(selected.to_dict('records'))))
    first=json.loads((DIRECTORY/'first.json').read_text(encoding='utf-8'));turns=[t for f in receipt['cases'] for t in f['turns']]
    return dict(version='holdout_question_report_v1',label=label,flows=receipt['flows'],passed_flows=receipt['passed_flows'],
      turns=receipt['turns'],passed_turns=receipt['passed_turns'],numeric_results=receipt['numeric_results'],
      first_passed_turns=first['passed_turns'],first_failures=[dict(flow=f['id'],text=t['text'],errors=t['errors']) for f in first['cases'] for t in f['turns'] if t['errors']],
      maximum_score_roundoff=max(t.get('maximum_score_error',0) for t in turns),maximum_effect_roundoff_kg=max(t.get('maximum_effect_error',0) for t in turns),
      full_period_scores=scores,lineage=lineage,source_sha256=sources,actual_llm_api_calls=0,trained_or_selected=False,
      causal_policy_effect_validated=False,code_sha256=receipt['code_sha256'],
      files={name:digest(DIRECTORY/name) for name in ['protocol.json','first.json',label+'.json']},
      limitations=['Question success is local parsing, conditions, replay and download agreement; not live LLM extraction accuracy.',
       '2025/2026 dates are outside local fitting/selection/calibration, but already inspected. Not a blind experiment.',
       'Timestral pretraining overlap and observation publication times are not verified.',
       '2026May-Oct observations are provisional and fixed centers are persistence proxies; not the earlier weather-selected model.',
       'Same-day districts are correlated. Dates and high-event counts are explicit; a one-date result cannot validate stable high-event coverage.',
       'Cost/effect arithmetic uses public reference coefficients and stated scenarios. No observed policy counterfactual or health causal validation.',
       'Mandatory financing matching and observation/forecast-triggered policy compilation remain unsupported rather than silently omitted.'])


def main(mode,label):
    value=summary(label);path=DIRECTORY/'summary.json'
    if mode=='check':
        assert json.loads(path.read_text(encoding='utf-8'))==value
        manifest=json.loads((DIRECTORY/'artifacts.json').read_text(encoding='utf-8'))
        assert all(digest(DIRECTORY/name)==h for name,h in manifest.items())
        print('Question protocol, independent scoring, source lineage and artifact hashes PASS');return
    write(path,value)
    import csv
    with (DIRECTORY/'accuracy.csv').open('x',encoding='utf-8-sig',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(value['full_period_scores'][0]));writer.writeheader();writer.writerows(value['full_period_scores'])
    html='<!doctype html><html lang="ko"><meta charset="utf-8"><title>질문 흐름과 관측 대조 결과</title><style>body{font:15px/1.7 system-ui;max-width:1200px;margin:32px auto;padding:0 20px;color:#183e40}table{border-collapse:collapse}td,th{padding:7px;border:1px solid #ccc}</style><h1>질문 흐름과 관측 대조 결과</h1>'
    html+=f'<p>20개 흐름·74개 발화: 첫 실행 {value["first_passed_turns"]}/74 → 보완 후 {value["passed_turns"]}/74. 실제 LLM을 호출하지 않았습니다. 2025~2026년은 로컬 학습·보정 밖이지만 이미 살펴본 후향 자료입니다.</p><p><a href="'+label+'.html">모든 질문·응답과 방법별 수치</a> · <a href="accuracy.csv">전체 기간 9방법 점수</a></p>'
    html+='<h2>서울25구 전체 유효 관측</h2><p>MAE·편향 단위: µg/m³. 포함률은 목표90% 범위의 실제 적중 비율입니다. 전체 평균과 고농도 관측만의 점수를 구분합니다. 지역·일 수는 독립 사건 수가 아닙니다.</p><table><tr><th>기간</th><th>방법</th><th>대상</th><th>지역·일/날짜 수</th><th>MAE</th><th>편향</th><th>포함률</th><th>평균 폭</th><th>구간 점수</th></tr>'
    for row in value['full_period_scores']:
        fmt=lambda x:'해당 관측 없음' if x is None else f'{x:.2f}'
        html+='<tr>'+''.join('<td>'+escape(str(v))+'</td>' for v in [row['period'],row['model'],row['subset'],str(row['n'])+'/'+str(row['dates']),fmt(row['mae']),fmt(row['bias']),fmt(None if row['coverage'] is None else row['coverage']*100)+'%',fmt(row['width']),fmt(row['interval_score'])])+'</tr>'
    html+='</table><h2>해석 범위</h2><ul>'+''.join('<li>'+escape(x)+'</li>' for x in value['limitations'])+'</ul></html>'
    with (DIRECTORY/'review.html').open('x',encoding='utf-8',newline='\n') as f:f.write(html)
    print({k:value[k] for k in ('flows','passed_flows','turns','passed_turns','numeric_results')},flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('mode',choices=('build','check'));parser.add_argument('--label',default='final');a=parser.parse_args();main(a.mode,a.label)
