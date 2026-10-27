"""Reproducible, complete 47-path review exports without assumed policy effects."""
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from clicomap.data_access.policy_research import load_research
from clicomap.data_access.policy_methods import load_methods, BUNDLE
from clicomap.planning.policy_discovery import research_plan
from clicomap.planning.policy_workspace import assessment, readiness
from clicomap.planning.documents import dumps
from clicomap.reporting.policy_workspace import html_report, csv_report


def main():
    data, methods = load_research(), load_methods()
    catalog = data['catalog']
    plan = research_plan('47개 미세먼지 저감 정책 경로의 자료·모델·비용·한계 검토', catalog['entries'],catalog)
    plan['source_versions'] = data['versions']
    doc = assessment(plan,readiness(catalog['entries']),region='미정 (전국 공통 자료 요건)',
                     period='미정',pollutant='정책별 대상은 검토표 참조',boundary='현장·사업 미선정',
                     issues=['모든 현장 자료는 미확보 상태. 방법론 원문 확보와 지역 정책효과 검증은 별개입니다.',
                             '효과·비용 비교 순위 미산출; 동일 사업·기간 원장과 검증된 입력 필요.'],
                     method_sources=methods['sources'])
    doc['source_versions'] = methods['versions']
    for name,content in [('policy-review-47.html',html_report(doc)),('policy-review-47.json',dumps(doc))]:
        (BUNDLE/name).write_text(content+'\n',encoding='utf-8',newline='\n')
    (BUNDLE/'policy-review-47.csv').write_bytes(csv_report(doc))
    path = BUNDLE/'audit.json'
    audit = json.loads(path.read_text(encoding='utf-8'))
    audit['exports'] = {name:sha256((BUNDLE/name).read_bytes()).hexdigest()
                       for name in ('policy-review-47.html','policy-review-47.csv','policy-review-47.json')}
    path.write_text(dumps(audit)+'\n',encoding='utf-8',newline='\n')
    print(dumps(audit))


if __name__ == '__main__':
    main()
