"""Export a clearly assumed forecast-cost example and executed audit notebook."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import platform
import sys
ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from clicomap.data_access.field_costs import BUNDLE,load_field_costs
from clicomap.planning.field_costs import assess
from clicomap.planning.documents import dumps
from clicomap.reporting.field_costs import html_report,csv_report

def example():
    data=load_field_costs()
    doc=assess(data,['yongin2019','yongin2020'],confirmed=True,forecast_confirmed=True,
        cost_timing_confirmed=True,annual_incremental_om={'yongin2019':None,'yongin2020':None})
    return doc,data['sources']

def notebook():
    cells=[dict(cell_type='markdown',id='scope',metadata={},source=[
        '# 용인지사 같은 현장 근거\n\n## tl;dr\n투자사업2건과연간5개 보고를 확보했다. 허가89일 예상감축과실적의 차이를 실제정책효과로 합치지 않는다.\n\n## Context & Methods\n공개 HTML 의무5/12 중복과14배출/8에너지 및 공식환산JS를 대조했다. 공개 낙찰·입찰 JSON은 서로 다른 금액분모와2023년종료일을 확인했다. 저장소 작성3셀을 표준 Python 순차 실행기로 실행했으며 Jupyter 커널은 사용하지 않았다.\n'])]
    code=[('site',"""from pathlib import Path
import sys, math
ROOT=next(p for p in [Path.cwd(),*Path.cwd().parents] if (p/'clicomap').is_dir())
sys.path.insert(0,str(ROOT/'scripts/research'))
from export_field_costs import example
doc,sources=example()
assert doc['totals']['reported_distinct_capex_krw']==1428000000+848504000
assert math.isclose(doc['trend']['rows'][0]['reported_difference_t'],8.564)
assert math.isclose(doc['trend']['rows'][3]['reported_reduction_fraction'],1-3.214/20.414)
print('중복 제외 설치보고액',doc['totals']['reported_distinct_capex_krw'])
print('총량 보고 변화비',doc['trend']['rows'][3]['reported_reduction_fraction'],'인과효과 아님')
"""),('control',"""from clicomap.planning.field_costs import control_upgrade
outlet=control_upgrade(.6892,.81,1000,mass_basis='baseline_outlet',confirmed=True)
inlet=control_upgrade(.6892,.81,1000,mass_basis='uncontrolled_inlet',confirmed=True)
assert math.isclose(outlet['conditional_reduction_kg'],1000*(.81-.6892)/(1-.6892))
assert math.isclose(inlet['conditional_reduction_kg'],120.8)
print('1000kg 사용자 가정: 기존후단 기준',outlet['conditional_reduction_kg'],'/ 방지전 기준',inlet['conditional_reduction_kg'])
"""),('cost',"""assert doc['totals']['forecast_scenario_cost_krw_per_kg'] is None
assert doc['actual_annual_om_krw'] is None and doc['actual_cost_per_kg_krw'] is None
c=doc['contract_review']['contracts'][0]
assert c['award_amount_raw']=='1,822,160' and c['estimated_total_including_vat_krw']==24121350
assert c['contract_end']=='2023-03-31' and c['annual_cost_krw'] is None
assert all(r['pm25_t'] is None for r in doc['trend']['series'])
print('가정10년4.5% 설치비 연간화/허가예상kg',doc['totals']['forecast_capex_only_krw_per_kg'])
print('O&M·실제원/kg·PM2.5 미산출. 단가낙찰≠연간정산. 과거 명목액·허가예상에만 조건부 계산.')
""")]
    scope={}
    for i,(name,source) in enumerate(code,1):
        stream=StringIO()
        with redirect_stdout(stream):exec(compile(source,'<trusted-field-cost-audit>','exec'),scope)
        cells.append(dict(cell_type='code',id=name,metadata={},source=source.splitlines(keepends=True),execution_count=i,
            outputs=[dict(output_type='stream',name='stdout',text=stream.getvalue().splitlines(keepends=True))]))
    cells.append(dict(cell_type='markdown',id='takeaways',metadata={},source=[
        '## Takeaways\n상수효율의 경계식·가정 연간화이며 부하별 검증된 연소함수가 아니다. 실제 감축·운영비·단가 산출수량·정산 원문이 다음 수집 우선순위다.\n']))
    note=dict(nbformat=4,nbformat_minor=5,cells=cells,metadata=dict(kernelspec=dict(name='python3',display_name='Python3',language='python'),
        language_info=dict(name='python',version=platform.python_version()),execution=dict(runner='stdlib sequential exec',executed_cells=3)))
    (BUNDLE/'review.ipynb').write_text(dumps(note)+'\n',encoding='utf-8',newline='\n')

def main():
    doc,sources=example()
    (BUNDLE/'field-costs-review.json').write_text(dumps(doc)+'\n',encoding='utf-8',newline='\n')
    (BUNDLE/'field-costs-review.html').write_text(html_report(doc,sources),encoding='utf-8',newline='\n')
    (BUNDLE/'field-costs-review.csv').write_bytes(csv_report(doc).encode('utf-8'))
    notebook();print('투자2건·연간5개 보고·운영비 단가경계 / 보고서3형식·감사3셀')

if __name__=='__main__':main()
