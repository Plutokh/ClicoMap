"""Export the source-only default and a small executed scenario audit."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import platform
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from clicomap.data_access.field_settlements import BUNDLE, load_field_settlements
from clicomap.planning.field_settlements import assess
from clicomap.planning.documents import dumps
from clicomap.reporting.field_settlements import html_report, csv_report


def example():
    return assess(load_field_settlements(), confirmed=True)


def notebook():
    cells = [dict(cell_type='markdown', id='scope', metadata={}, source=[
        '# 용인지사 준공금액과 추가 공개 실적\n\n## tl;dr\n공식 준공금액18,774,723원을 확보했다. 실제 연간 증분운영비는 미확보이며 비용 시나리오를 관측값과 구분한다.\n\n## Context & Methods\n원본 XLSX는 bundled Python/openpyxl read-only로 읽고 수정하지 않았다. 계약·준공일자는1900체계 일련번호를 변환했다. 동일제목·업체·지사·종료일의 맥락 대조이며 공통 계약ID는 없다. 아래 저장소 작성3셀은 표준 Python 순차 실행기로 실행했으며 Jupyter 커널을 사용하지 않았다.\n'])]
    code = [('source', """from pathlib import Path
import sys, math
ROOT=next(p for p in [Path.cwd(),*Path.cwd().parents] if (p/'clicomap').is_dir())
sys.path.insert(0,str(ROOT/'scripts/research'))
from export_field_settlements import example
from clicomap.planning.field_settlements import period_cost
doc=example()
c=doc['selected_contract']
assert c['contract_amount_krw']==21260632 and c['completion_amount_krw']==18774723
assert c['unit_award_display_krw']==1822160
assert doc['cost']['assumed_gross_annual_cost_krw'] is None
assert doc['actual_incremental_annual_om_krw'] is None
print('낙찰단가/계약/준공금액 분리:',c['unit_award_display_krw'],c['contract_amount_krw'],c['completion_amount_krw'])
"""), ('schema', """a=doc['comparison']['series']
assert [r['year'] for r in a]==list(range(2018,2025))
assert a[-1]['energy_display_tj']=='496.441' and a[-2]['energy_display_tj']=='720.047'
assert a[-1]['total_air_reported_t'] is None and a[-1]['dust_basis']=='TSP'
assert all(r['pm25_t'] is None for r in a)
assert math.isclose(doc['comparison']['differences'][0]['reported_difference_t'],7.066)
assert doc['comparison']['differences'][2]['reported_difference_t'] is None
assert doc['comparison']['differences'][3]['reported_difference_t'] is None
print('NOx 보고 차이7.066톤; PM/TSP 경계 차이와 원문 합계는 미산출')
"""), ('cost', """assumptions=dict(service_start='2022-05-27',service_end='2023-03-31',reference_year=2024,
    attributed_share=.25,counterfactual_annual_krw=10000000,
    period_confirmed=True,uniform_confirmed=True,allocation_confirmed=True)
cost=period_cost(18774723,assumptions)
assert cost['assumed_service_days']==309 and cost['reference_year_days']==366
assert [r['days'] for r in cost['assumed_calendar_allocation']]==[219,90]
assert math.isclose(sum(r['assumed_period_cost_krw'] for r in cost['assumed_calendar_allocation']),18774723)
expected=18774723/309*366*.25-10000000
assert math.isclose(cost['assumed_incremental_annual_cost_krw'],expected) and expected<0
assert cost['actual_incremental_annual_om_krw'] is None
print('25%귀속·기준안천만원·일별균등 가정의 연간 증분원:',expected,'/ 실제 증분 아님')
""")]
    scope = {}
    for i,(name,source) in enumerate(code,1):
        stream = StringIO()
        with redirect_stdout(stream):
            exec(compile(source, '<trusted-settlement-audit>', 'exec'), scope)
        cells.append(dict(cell_type='code',id=name,metadata={},source=source.splitlines(keepends=True),execution_count=i,
            outputs=[dict(output_type='stream',name='stdout',text=stream.getvalue().splitlines(keepends=True))]))
    cells.append(dict(cell_type='markdown',id='takeaways',metadata={},source=[
        '## Takeaways\n본사 PLB 추가분24대를 용인2기 비용으로 균등배분하지 않았다. 현장별 정산배분·실제 측정수량·기준안 연간비용·부분부하 원계량이 다음 수집 항목이다. 비용의 시간비례 시나리오는 검증된 비선형 연소모델이 아니다.\n']))
    note = dict(nbformat=4,nbformat_minor=5,cells=cells,metadata=dict(kernelspec=dict(name='python3',display_name='Python3',language='python'),
        language_info=dict(name='python',version=platform.python_version()),execution=dict(runner='stdlib sequential exec',executed_cells=3)))
    (BUNDLE/'review.ipynb').write_text(dumps(note)+'\n',encoding='utf-8',newline='\n')


def main():
    doc = example()
    (BUNDLE/'field-settlements-review.json').write_text(dumps(doc)+'\n',encoding='utf-8',newline='\n')
    (BUNDLE/'field-settlements-review.html').write_text(html_report(doc),encoding='utf-8',newline='\n')
    (BUNDLE/'field-settlements-review.csv').write_bytes(csv_report(doc).encode('utf-8'))
    notebook()
    print('공개준공·연간7개·계약6건 / 기본 보고서3형식·감사3셀')


if __name__ == '__main__':
    main()
