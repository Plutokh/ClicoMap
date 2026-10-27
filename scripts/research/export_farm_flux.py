"""Offline public visit example and executed source/units/coverage companion."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import platform
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from clicomap.data_access.farm_flux import BUNDLE, load_farm_flux
from clicomap.planning.farm_flux import assess
from clicomap.planning.documents import dumps
from clicomap.reporting.farm_flux import html_report, csv_report


def public_example():
    return dict(mode='public', question='장성 돈사 공개 측정자료로 암모니아 시간당 배출량을 확인해줘',
                observation_id='piglet-2020-05-21', pollutant='NH3', temperature_basis='indoor',
                hours=None, period_note='', confirmed=True)


def notebook():
    cells = [dict(cell_type='markdown', id='context', metadata={}, source=[
        '# 국내 돈사 관측·수지 감사\n\n## tl;dr\n39회 공개 회차 평균을 보존했다. 시간별 원시값·정확한 측정시간·같은 사업의 실제 비용과 개입 인과효과는 미확보다.\n\n## Context & Methods\n원문 공표EF를 보존하고 명시한 온도·압력 기준의 재계산을 구분한다. 아래 저장소 작성3셀을 stdlib로 순차 실행했으며 Jupyter커널 실행이 아니다.\n'])]
    scripts = [('sources', '''from pathlib import Path
import sys,math
ROOT=next(p for p in [Path.cwd(),*Path.cwd().parents] if (p/'clicomap').is_dir())
sys.path.insert(0,str(ROOT))
from clicomap.data_access.farm_flux import load_farm_flux
from clicomap.planning.farm_flux import assess,example_request,flux
data=load_farm_flux()
assert len(data['records']['observations'])==39
assert data['audit']['pm_fraction_inversions']==2
assert data['audit']['missing_outlet_counts']=={'NH3':0,'TSP':4,'PM10':3,'PM2.5':4}
print('자돈20/육성비육19회,직접PM 결측과분획역전2행 보존. 정확한 회차시간·원시시간별값 미확보')
'''), ('units', '''z=flux('NH3',1.,0.,1.,0.,101.325)
assert math.isclose(z['kg_h'],17.031/22.414*1e-6)
assert math.isclose(flux('PM2.5',1000.,0.,1000.)['kg_h'],.001)
assert flux('NH3',1000.,10.,2.,25.,101.325)['kg_h']<0
print('ppm/직접PM 단위·음수순흡수 보존. 고정NH3→PM2.5 환산 없음')
'''), ('coverage', '''r=example_request();d=assess(data,r)
assert d['result']['difference_kg']<0
for row in r['rows']:row['base_flow']=2000.;row['base_outlet']=6.
average=assess(data,r)
assert math.isclose(average['result']['base_mass_kg']/d['result']['base_mass_kg'],1.5)
r['rows'][1]['policy_flow']=None
partial=assess(data,r)
assert partial['result']['policy_mass_kg'] is None
assert partial['result']['policy_covered_hours']==1.
assert partial['result']['difference_kg'] is None
assert partial['result']['actual_installation_paid_krw'] is None
assert partial['result']['health_benefit_krw'] is None
print('유량·농도 각각평균 후곱의편향50% 예시. 결측시간 소계를 전체총량으로 비교하지 않음')
''')]
    scope = {}
    for n, (name, code) in enumerate(scripts, 1):
        out = StringIO()
        with redirect_stdout(out):
            exec(compile(code, '<trusted-farm-audit>', 'exec'), scope)
        cells.append(dict(cell_type='code', id=name, metadata={}, source=code.splitlines(keepends=True), execution_count=n,
                          outputs=[dict(output_type='stream', name='stdout', text=out.getvalue().splitlines(keepends=True))]))
    cells.append(dict(cell_type='markdown', id='takeaways', metadata={}, source=[
        '## Takeaways\n저단백 농도효율·과거 사료비·다른 계절 관측을 같은 개입 실험으로 결합하지 않는다. 배기/유입·유량의 기준상태·수분·동시측정,전기간 대표성,동일현장 비용과 대조군을 추가 확보해야 한다.\n']))
    return dict(nbformat=4, nbformat_minor=5, cells=cells, metadata=dict(
        kernelspec=dict(name='python3', display_name='Python3', language='python'),
        language_info=dict(name='python', version=platform.python_version()),
        execution=dict(runner='stdlib sequential exec', executed_cells=3)))


def main():
    doc = assess(load_farm_flux(), public_example())
    for name, value in [('farm-flux-review.json', dumps(doc)+'\n'), ('farm-flux-review.html', html_report(doc)),
                        ('farm-flux-review.csv', csv_report(doc)), ('review.ipynb', dumps(notebook())+'\n')]:
        (BUNDLE/name).write_bytes(value.encode('utf-8'))
    print('공개 회차 예시3형식·감사3셀 내보내기 완료')


if __name__ == '__main__':
    main()
