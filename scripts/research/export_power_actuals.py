"""Deterministic annual-plant scenario reports and a small executed audit note."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import platform
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))

from clicomap.data_access.matched_cases import load_cases
from clicomap.data_access.power_actuals import BUNDLE,load_power_actuals
from clicomap.planning.documents import dumps
from clicomap.planning.power_actuals import assess
from clicomap.reporting.power_actuals import html_report,csv_report


def notebook():
    cells=[]
    def md(id,text):cells.append(dict(cell_type='markdown',id=id,metadata={},source=text.splitlines(keepends=True)))
    def code(id,text):cells.append(dict(cell_type='code',id=id,metadata={},source=text.splitlines(keepends=True),execution_count=None,outputs=[]))
    md('summary','# 2025 발전소 실적 검증 동반 노트\n\n## tl;dr\n발전소10곳 NOx 합계2027톤·총먼지143톤은 원문 합계와 일치한다. NOx 원단위9곳, PM2.5 원단위0곳이다. 원단위 공란·총먼지·원문 반올림을 별도로 유지한다.\n')
    md('method','## Context & Methods\n원문 공개일2026-06-12, 실적연도2025. 과거 활동량에 최신 발전소 원단위·공급비0.94를 전용하는 가정이다. 작은 단위·합계 검증이므로 차트는 생략했다.\n\nJupyter·nbformat·커널 패키지는 미설치다. 아래 신뢰된 두 셀을 표준 Python 순차 실행기로 실행하고 stdout을 저장했다. 커널 실행을 주장하지 않는다.\n')
    code('data',"""from pathlib import Path
import sys, math
ROOT=next(p for p in [Path.cwd(),*Path.cwd().parents] if (p/'clicomap').is_dir())
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from clicomap.data_access.power_actuals import load_power_actuals
from clicomap.data_access.matched_cases import load_cases
from clicomap.planning.power_actuals import assess
data=load_power_actuals();cases=load_cases()
plants=data['plants']['records'][:-1]
assert sum(p['NOx']['mass_tonnes']['value'] for p in plants)==2027
assert sum(p['TSP']['mass_tonnes']['value'] for p in plants if p['TSP']['mass_tonnes']['value'] is not None)==143
assert all(p['pm25_kg_mwh'] is None for p in plants)
print('발전소',len(plants),'NOx2027톤·TSP143톤. PM2.5계수 미확보.')
""")
    md('results','## Data & Results\n원문 HWPX 표의 셀좌표·병합은 source_cells.json, 파일 SHA256·조회 폼은 source_manifest.json에 보존했다. 원단위 톤/GWh와 kg/MWh의 수치는 같으며 소비단 kg/kWh에는1000 나누기와 공급비 전환이 필요하다.\n')
    code('endpoint',"""case=next(c for c in cases['cases'] if c['id']=='nara_2019_2023')
result=assess(case,data,['komipo25_0','komipo25_6'],case_versions=cases['versions'],delivery_ratio=.94,confirmed=True,year_transfer_confirmed=True)
for row in result['rows']:
    if row['pollutant']=='NOx':
        assert math.isclose(row['onsite_replaced_kg']-row['upstream_kg'],row['net_replaced_kg'])
        assert row['source_rounding_net_bounds_kg'][0]<row['net_replaced_kg']<row['source_rounding_net_bounds_kg'][1]
    else:assert row['net_replaced_kg'] is None
    print(row['plant'],row['pollutant'],'활동',row['activity_year'],'계수',row['factor_year'],'순대체kg',row['net_replaced_kg'])
assert result['npv_krw'] is None and result['health_benefit_krw'] is None
assert data['costs']['records'][0]['actual_installation_krw'] is None
""")
    md('takeaways','## Takeaways\nNOx 조건부 계산과 PM2.5 미산출을 동시에 보존했다. 표시 범위는 원문 반올림만의 경계이며 전체 불확실성·통계 신뢰구간이 아니다. 계획 총사업비와 예상 절감액을 실제 설치·운영 정산으로 채택하지 않았다. 다음은 같은 현장의 설치 정산·유지관리·계량 기록을 더 확보한다.\n')
    namespace={};count=0
    for cell in cells:
        if cell['cell_type']!='code':continue
        count+=1;output=StringIO()
        with redirect_stdout(output):exec(compile(''.join(cell['source']),'<trusted-power-audit>','exec'),namespace)
        cell['execution_count']=count;cell['outputs']=[dict(output_type='stream',name='stdout',text=output.getvalue().splitlines(keepends=True))]
    doc=dict(nbformat=4,nbformat_minor=5,metadata=dict(kernelspec=dict(display_name='Python3',language='python',name='python3'),
             language_info=dict(name='python',version=platform.python_version()),execution=dict(runner='stdlib sequential exec',executed_cells=count)),cells=cells)
    assert count==2 and len({c['id'] for c in cells})==len(cells)
    (BUNDLE/'review.ipynb').write_text(dumps(doc)+'\n',encoding='utf-8',newline='\n')


def main():
    data=load_power_actuals();cases=load_cases();sources={**cases['sources'],**data['sources']}
    for cid,name in [('gangneung_2017','gangneung-2025-proxy'),('nara_2019_2023','nara-2025-proxy')]:
        case=next(c for c in cases['cases'] if c['id']==cid)
        doc=assess(case,data,['komipo25_0','komipo25_6'],case_versions=cases['versions'],delivery_ratio=.94,confirmed=True,
                   year_transfer_confirmed=True,service_equivalent=cid=='gangneung_2017')
        (BUNDLE/(name+'.json')).write_text(dumps(doc)+'\n',encoding='utf-8',newline='\n')
        (BUNDLE/(name+'.html')).write_text(html_report(doc,sources),encoding='utf-8',newline='\n')
        (BUNDLE/(name+'.csv')).write_bytes(csv_report(doc).encode('utf-8'))
        print(name,[(r['plant'],r['pollutant'],r['net_replaced_kg']) for r in doc['rows']])
    notebook()


if __name__=='__main__':main()
