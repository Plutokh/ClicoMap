"""Export reproducible additional cases and execute a small audit companion."""
from contextlib import redirect_stdout
from hashlib import sha256
import io
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from clicomap.data_access.matched_cases import load_cases,BUNDLE
from clicomap.planning.matched_cases import report
from clicomap.planning.documents import dumps
from clicomap.reporting.matched_cases import html_report,csv_report


def main():
    data=load_cases()
    # Include explicit default scenarios so users can inspect partial calculations.
    # This exporter deliberately states its service-equivalence assumption.
    docs=[report(c,data['versions'],include_scenario=True,confirmed=True,
                 service_equivalent=c['method']=='metered_heat') for c in data['cases']]
    (BUNDLE/'matched-cases.json').write_text(dumps(docs)+'\n',encoding='utf-8',newline='\n')
    (BUNDLE/'matched-cases.html').write_text(html_report(docs,data['sources'])+'\n',encoding='utf-8',newline='\n')
    (BUNDLE/'matched-cases.csv').write_bytes(csv_report(docs))
    cells=[dict(cell_type='markdown',id='intro',metadata={},source=[
        '# 산업·난방·항만 추가 현장 근거\n',
        '공개 원문11건, 산업3년·북강릉43일·나라호5년·양평 비용사례를 검토한다. 같은 회사 경계와 설비 단독 경계, 실적과 연구 산정을 구별한다.\n',
        '원 지급증빙과 완전 비용원장0건이다. NPV·원/kg는 미산출이다. 여기서는 북강릉 두 구역군이 동일 서비스를 제공한다는 가정을 명시적으로 선택해 조건부 결과를 점검한다.\n',
        '표준 Python 순차 실행기로 아래 세 신뢰된 셀을 실행하고 실제 stdout을 저장했다. Jupyter 커널 실행을 전제로 하지 않는다.\n'])]
    code=[
        "from pathlib import Path\nimport sys, math\nfrom hashlib import sha256\nROOT=next(p for p in [Path.cwd(),*Path.cwd().parents] if (p/'clicomap').is_dir())\nif str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))\nfrom clicomap.data_access.matched_cases import load_cases\nfrom clicomap.planning.matched_cases import observed,conditional\ndata=load_cases()\nprint('추가 원문',data['audit']['new_documents'],'일별행',data['audit']['heat_daily_rows'],'항만연도행',data['audit']['shore_annual_rows'])\nfor ref in data['sources'].values():\n    path=ROOT/ref['path']\n    if path.exists():assert sha256(path.read_bytes()).hexdigest()==ref['sha256']\nprint('로컬에 있는 원문 해시 일치')",
        "for case in data['cases']:\n    print('\\n'+case['name'])\n    for row in observed(case)['rows']:\n        print(f\"{row['label']}: {row['value']:,.6g} {row['unit']}\")\n    result=conditional(case,confirmed=True,service_equivalent=True)\n    for row in result['rows']:\n        if row['label'].startswith('2023') or case['method']=='metered_heat':\n            print(row['label'],row['value'],row['unit'])\n    print('미산출·필수입력:',result['missing'])",
        "industry,heat,shore,farm=data['cases']\nassert observed(industry)['rows'][2]['value']==-889\nassert sum(r['power_kwh'] for r in heat['records'])==5852\nassert math.isclose(sum(r['diesel_l'] for r in heat['records']),4782.9)\nassert all(math.isclose(r['power_kwh']*860,r['electric_equivalent_kcal']) for r in heat['records'])\nassert len({(r['power_kwh'],r['diesel_l']) for r in heat['records'][36:41]})==1\nassert conditional(heat,confirmed=True)['status']=='not_calculated_service_unconfirmed'\nfor case in data['cases']:\n    assert observed(case)['npv_krw'] is None\n    assert conditional(case,confirmed=True,service_equivalent=True)['npv_krw'] is None\nassert shore['records'][-1]['electricity_krw']==68406000\nassert observed(farm)['rows'][1]['value']==40\nprint('검증: 증가한 먼지 보존, 적산전력 단위, 반복5행, 서비스 가정 확인, 천원 변환, 미확보 NPV 차단')"
    ]
    namespace={}
    for count,source in enumerate(code,1):
        buffer=io.StringIO()
        with redirect_stdout(buffer):exec(compile(source,'matched-review-'+str(count),'exec'),namespace)
        cells.append(dict(cell_type='code',id='cell-'+str(count),execution_count=count,metadata={},source=source.splitlines(True),
                          outputs=[dict(output_type='stream',name='stdout',text=buffer.getvalue().splitlines(True))]))
    cells.append(dict(cell_type='markdown',id='limits',metadata={},source=[
        '## 미확보·한계\n',
        '산업은 회사 공시 경계로만 비용과 배출이 일치한다. 특정 집진기 원/kg는 산출하지 않는다. 북강릉은 개략 설비비이며 실제 정산이 아니다. 나라호는 설치·정비비가 미공개다. 양평은 비용과 연료 감축률이 같지 않고 보고기간이 불명확하다. 전력 상류 NOx·PM2.5를0으로 채우지 않는다.\n']))
    notebook=dict(nbformat=4,nbformat_minor=5,metadata=dict(kernelspec=dict(display_name='Python3',language='python',name='python3'),
        language_info=dict(name='python',version=sys.version.split()[0]),execution=dict(runner='stdlib sequential exec',executed_cells=3)),cells=cells)
    (BUNDLE/'review.ipynb').write_text(json.dumps(notebook,ensure_ascii=False,indent=2)+'\n',encoding='utf-8',newline='\n')
    audit=data['audit']
    audit['exports']={n:sha256((BUNDLE/n).read_bytes()).hexdigest() for n in ['matched-cases.json','matched-cases.html','matched-cases.csv','review.ipynb']}
    (BUNDLE/'audit.json').write_text(json.dumps(audit,ensure_ascii=False,indent=2)+'\n',encoding='utf-8',newline='\n')
    print('4 cases exported; 3 trusted companion cells executed with real stdout')


if __name__=='__main__':main()
