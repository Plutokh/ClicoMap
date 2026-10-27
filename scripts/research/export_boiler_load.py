"""Deterministic scenario export and a small executed source/model audit notebook."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import platform
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from clicomap.data_access.boiler_load import BUNDLE, load_boiler_load
from clicomap.planning.boiler_load import assess
from clicomap.planning.documents import dumps
from clicomap.reporting.boiler_load import html_report, csv_report


def example_request():
    return dict(question='LB-800 검사사례의 부하91.6%→61.2%, 같은 열공급량의 연료와 NOx 비교',
        profile_use='historical_test', site_note='2015년 LB-800 검사사본 재현 시나리오. 현재 다른 현장 실측값 아님.',
        reference_load=91.6, alternative_load=61.2, reference_hours=8., period_hours=24., basis='equal_useful_heat',
        reference_efficiency=.9, alternative_efficiency=.9,
        efficiency_note='양쪽 모두 LHV 기준90%로 놓는 설명용 사용자 가정. 실제 부하별 효율 미확보.',
        lhv_mj_nm3=38.5, lhv_note='양쪽 같은 LNG·체적상태와 LHV38.5MJ/Nm³를 가정. 검사 원문 표준상태 미확보.',
        gas_price_krw_nm3=None, price_note='', confirmed=True)


def example():
    return assess(load_boiler_load(), example_request())


def notebook():
    cells = [dict(cell_type='markdown', id='scope', metadata={}, source=[
        '# 산업용 보일러 부분부하 근거 검토\n\n## tl;dr\n검사사본6개 점을 실제 부하로 보간한다. 동일 효율·동일 유효열에서는 연료 절감이0이다. 농도 차이는 질량 감축이 아니다.\n\n## Context & Methods\n특허PDF18쪽 도면8을 육안 대조했고 공식XLSX A230:Z230을 bundled Python/openpyxl read-only로 확인했다. 2015년 측정과2020년 목록 발급일을 구분한다. 아래 저장소 작성 셀은 stdlib 순차 실행이며 Jupyter 커널을 사용하지 않았다.\n'])]
    scripts = [('source', """from pathlib import Path
import sys, math
ROOT=next(p for p in [Path.cwd(),*Path.cwd().parents] if (p/'clicomap').is_dir())
sys.path.insert(0,str(ROOT/'scripts/research'))
from export_boiler_load import example, example_request
from clicomap.data_access.boiler_load import load_boiler_load
from clicomap.planning.boiler_load import assess, operating_point
data=load_boiler_load(); p=data['records']['profile']; doc=example()
assert len(p['points'])==6 and p['report_date']=='2015-04-13'
assert p['registry_context']['cached_cells']['P230'].startswith('2020-02-21')
assert p['applicant_claim']['nox_ppm']==28.8 and p['reported_average']['nox_ppm']==30.2
assert len({r['load_percent'] for r in p['points']})==6
print('검사사본6점, 목록 발급일과 측정일 분리')
"""), ('interpolation', """m=operating_point(p,100)
assert m['status']=='측정점 사이 구간 보간 대용값'
assert math.isclose(m['nox_ppm_4pct_o2'],33.9+(100-91.6)/(103.5-91.6)*(32.2-33.9))
assert operating_point(p,91.6)['nox_ppm_4pct_o2']>operating_point(p,103.5)['nox_ppm_4pct_o2']
try: operating_point(p,50)
except ValueError: print('50% 외삽 거부, 비단조 NOx 응답 보존')
else: raise AssertionError('외삽 허용됨')
"""), ('same_heat', """assert math.isclose(doc['reference']['fuel_nm3'],4848.8)
assert math.isclose(doc['alternative']['hours'],4848.8/405)
assert doc['savings']['fuel_nm3']==0
assert doc['savings']['nox_reduction_kg'] is None
assert doc['savings']['health_benefit_krw'] is None
r=example_request(); r['alternative_efficiency']=.85
loss=assess(data,r)
assert loss['savings']['fuel_nm3']<0
assert math.isclose(loss['reference']['useful_heat_kwh'],loss['alternative']['useful_heat_kwh'])
print('동일 효율·유효열: 연료절감0; 대안효율 하락은 연료 증가. kg·건강 미산출')
""")]
    scope = {}
    for i,(name,source) in enumerate(scripts,1):
        stream = StringIO()
        with redirect_stdout(stream):
            exec(compile(source, '<trusted-boiler-audit>', 'exec'), scope)
        cells.append(dict(cell_type='code', id=name, metadata={}, source=source.splitlines(keepends=True),
            execution_count=i, outputs=[dict(output_type='stream', name='stdout', text=stream.getvalue().splitlines(keepends=True))]))
    cells.append(dict(cell_type='markdown', id='takeaways', metadata={}, source=[
        '## Takeaways\n다음 자료는 실제 부하별 유효열·건배기가스 유량·가동일지·동일 기기 비용이다. 단가나 열효율을 소스에 있는 값처럼 만들지 않았고, 효율 입력은 사용자 가정으로 기록한다.\n']))
    return dict(nbformat=4, nbformat_minor=5, cells=cells, metadata=dict(kernelspec=dict(name='python3', display_name='Python3',language='python'),
        language_info=dict(name='python',version=platform.python_version()),execution=dict(runner='stdlib sequential exec', executed_cells=3)))


def main():
    doc = example()
    for name,value in [('boiler-load-review.json',dumps(doc)+'\n'),('boiler-load-review.html',html_report(doc)),
                       ('boiler-load-review.csv',csv_report(doc)),('review.ipynb',dumps(notebook())+'\n')]:
        (BUNDLE/name).write_bytes(value.encode('utf-8'))
    print('부하 비교 HTML/CSV/JSON·감사3셀 내보내기 완료')


if __name__ == '__main__':
    main()
