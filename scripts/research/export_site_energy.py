"""Reproduce a source-backed site report and execute its trusted audit cells."""
from contextlib import redirect_stdout
from io import StringIO
import platform
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))

from clicomap.data_access.site_energy import BUNDLE, load_site_energy
from clicomap.planning.documents import dumps
from clicomap.planning.site_energy import assess
from clicomap.reporting.site_energy import html_report, csv_report


def notebook():
    cells = []
    def md(name,text):
        cells.append(dict(cell_type='markdown',id=name,metadata={},source=text.splitlines(keepends=True)))
    def code(name,text):
        cells.append(dict(cell_type='code',id=name,metadata={},source=text.splitlines(keepends=True),execution_count=None,outputs=[]))
    md('summary','# 국내 현장 운전·비용 검증\n\n## tl;dr\n부산 감전동 전체 시스템 실측과 가구 추정 비용을 분리했다. 월별 계량 성능·설비 수명·교체비를 검토하고, 다른 국내 투자사례10건의 원문 불일치를 보존했다. 실현 수익·미세먼지 감축량은 미산출이다.\n')
    md('method','## Context & Methods\nKEEI2022-12 PDF51/54~57/61~63쪽, KEA2022 PDF143~145쪽, HD2023 PDF28쪽과 공개 도입사례를 검토했다. 표별 경계·단위·연도·근거 유형과 원문SHA는 JSON에 보존했다.\n\nJupyter 커널 패키지는 미설치다. 저장소가 작성한 신뢰된 세 셀을 표준 Python 순차 실행기로 실행하고 출력을 보존했다. Jupyter 커널 실행을 주장하지 않는다.\n')
    code('measurements',"""from pathlib import Path
import sys, math
ROOT=next(p for p in [Path.cwd(),*Path.cwd().parents] if (p/'clicomap').is_dir())
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from clicomap.data_access.site_energy import load_site_energy
from clicomap.planning.site_energy import assess
data=load_site_energy();doc=assess(data,confirmed=True)
m=doc['measurement']
assert m['totals']['system_electric_kwh']==408620
assert m['totals']['heat_pump_electric_kwh']==304296
assert m['totals']['auxiliary_electric_kwh']==104324
assert math.isclose(m['annual_system_cop'],1292092/408620)
assert not math.isclose(m['annual_system_cop'],m['arithmetic_mean_monthly_system_cop'])
print('열합계/시스템전력 COP',m['annual_system_cop'],'월COP산술평균',m['arithmetic_mean_monthly_system_cop'])
print('히트펌프만 쓰면 빠지는 전력',m['totals']['auxiliary_electric_kwh'],'kWh. 리셋 제외구간 길이 미확보.')
""")
    code('boundaries',"""h=doc['household_estimation']
assert h['reported_totals']['geo_electric_kwh']==179265
assert h['monthly_minus_reported_total']==dict(load_mwh=.1,geo_energy_cost_krw=1000,geo_electric_kwh=0)
assert data['case']['actual_annual_om_krw'] is None
assert all(doc[k] is None for k in ['observed_npv_krw','net_nox_kg','net_pm25_kg','cost_per_kg_krw'])
food=next(r for r in doc['investment_review'] if r['id']=='esco_food_compressor')
assert food['subtracted_saved_toe_year']==396.75 and food['reported_saved_toe_year']==397.75
print('가구전력179265는연구자추정, 전체실측408620과 다른 경계. 월합계불일치',h['monthly_minus_reported_total'])
print('식품압축기 toe/년 전후차396.75 / 보고397.75. TOE→kWh·전체 실제O&M 미확보.')
""")
    code('costs',"""zero=assess(data,confirmed=True,discount_rate=0.,escalation_rate=0.)['projection']
assert zero['project']['total_cost_pv_krw']==4868750000
assert zero['baseline']['total_cost_pv_krw']==5363004000
normal=doc['projection'];ten=assess(data,confirmed=True,indoor_ten_years=True)['projection']
assert ten['project']['total_cost_pv_krw']>normal['project']['total_cost_pv_krw']
assert normal['project']['rows'][-1]['replacement_krw']==0
print('조건부30년 비용PV: 지열',normal['project']['total_cost_pv_krw'],'전통',normal['baseline']['total_cost_pv_krw'])
print('실내장비10년가정시 지열 비용PV',ten['project']['total_cost_pv_krw'])
print('이 결과는 신축대안·과거요금·선행연구O&M·전체설비비 배분 가정. 실현 수익 아님.')
""")
    md('takeaways','## Takeaways\n계량 집계에선 펌프·보조전력을 포함하는 경계가 중요하다. 비용은 같은 사업의 시공비 보고를 재사용하되 실제 운영 정산으로 바꾸지 않았다. 가정 수명에 따른 교체 사건·할인·기간 말 처리도 보존했다. 다음 우선순위는 동일 현장 실 지출 및 보일러·정박 부하의 국내 배출계수다.\n')
    namespace = {};count = 0
    for cell in cells:
        if cell['cell_type'] != 'code':
            continue
        count += 1;output = StringIO()
        with redirect_stdout(output):
            exec(compile(''.join(cell['source']),'<trusted-site-energy-audit>','exec'),namespace)
        cell['execution_count'] = count
        cell['outputs'] = [dict(output_type='stream',name='stdout',text=output.getvalue().splitlines(keepends=True))]
    note = dict(nbformat=4,nbformat_minor=5,cells=cells,metadata=dict(
        kernelspec=dict(display_name='Python3',language='python',name='python3'),
        language_info=dict(name='python',version=platform.python_version()),
        execution=dict(runner='stdlib sequential exec',executed_cells=count)))
    (BUNDLE/'review.ipynb').write_text(dumps(note)+'\n',encoding='utf-8',newline='\n')


def main():
    data = load_site_energy();doc = assess(data,confirmed=True)
    (BUNDLE/'site-energy-review.json').write_text(dumps(doc)+'\n',encoding='utf-8',newline='\n')
    (BUNDLE/'site-energy-review.html').write_text(html_report(doc,data['sources']),encoding='utf-8',newline='\n')
    (BUNDLE/'site-energy-review.csv').write_bytes(csv_report(doc).encode('utf-8'))
    notebook()
    print('실측12개월 / 추가투자10사례 / 감사노트3셀 실행')


if __name__ == '__main__':
    main()
