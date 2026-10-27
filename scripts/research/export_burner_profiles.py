"""Export a service-equivalent assumption example and trusted Python audit cells."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import platform
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from clicomap.data_access.burner_profiles import BUNDLE,load_burner_profiles
from clicomap.data_access.combustion import load_combustion
from clicomap.data_access.site_energy import load_site_energy
from clicomap.data_access.power_boundary import load_power_boundary
from clicomap.data_access.power_actuals import load_power_actuals
from clicomap.planning.burner_profiles import assess_heating
from clicomap.planning.documents import dumps
from clicomap.reporting.burner_profiles import html_report,csv_report


def example():
    data=load_burner_profiles();site=load_site_energy();comb=load_combustion()
    power=load_power_boundary();actuals=load_power_actuals()
    doc=assess_heating(data,site,comb,power,actuals,['kim21_gb','kim21_cb'],
        ['kei21_coal_0','kei21_lng_cc_6','komipo25_0'],efficiencies={'kim21_gb':.85,'kim21_cb':.923},
        heat_value_id='energy2017',energy_basis='gross',confirmed=True,source_transfer_confirmed=True,
        thermal_service_confirmed=True,boundary_proxy_confirmed=True,baseline_boiler_aux_kwh=0.)
    sources={**data['sources'],**site['sources'],**comb['sources'],**power['sources'],**actuals['sources']}
    return doc,sources


def notebook():
    cells=[dict(cell_type='markdown',id='scope',metadata={},source=[
        '# 国内 보일러 측정군 비교\n\n## tl;dr\n가구 대안은 콘덴싱 효율92.3%를 가정했다. 유형별 후단계수와 동일열 서비스의 효율비 보정으로 재검토한다. 일반형효율85%·보조전력0은 예시 가정이다.\n\n## Context & Methods\nKim2021 PDF3/6/8/9 및 KEEI2022 PDF54/60을 시각 검토했다. 후단계수에 효율을 이중 적용하지 않고, 여과성/응축성 입자와 실제/실험실 측정을 분리했다. Jupyter 커널 없이 저장소가 작성한 신뢰된3셀을 표준 Python 순차 실행기로 실행했다.\n'])]
    code=[('service',"""from pathlib import Path
import sys, math
ROOT=next(p for p in [Path.cwd(),*Path.cwd().parents] if (p/'clicomap').is_dir())
sys.path.insert(0,str(ROOT/'scripts/research'))
from export_burner_profiles import example
doc,sources=example()
acts={a['profile_id']:a for a in doc['activities']}
assert math.isclose(acts['kim21_cb']['gas_mj'],1320772)
assert math.isclose(acts['kim21_gb']['gas_mj'],1320772*.923/.85)
assert doc['service']['additional_electric_kwh']==86693
print('가정 동일난방 유효열 MJ',doc['service']['assumed_useful_heating_mj'])
print('유형별 가스 MJ',[(a['profile_id'],a['gas_mj']) for a in doc['activities']])
"""),('endpoints',"""from clicomap.data_access.burner_profiles import load_burner_profiles
from clicomap.planning.burner_profiles import outlet_mass
p={p['id']:p for p in load_burner_profiles()['profiles']['profiles']}
assert outlet_mass(p['kim21_cb'],'NOx',1,'1000m3')==.243
assert outlet_mass(p['kim21_cb'],'PM2.5',1,'1000m3')==.000274
assert outlet_mass(p['kim21_gt_filter'],'NOx',1,'1000m3') is None
print('LNB NOx후단0.243 / 입자 집진장치 없는 조건 FPM2.5후단0.000274 kg/천m³')
assert all(r['conditional_net_replaced_kg']<0 for r in doc['rows'] if r['boiler_profile_id']=='kim21_cb' and r['grid_id'].startswith('kei21'))
assert all(r['conditional_net_replaced_kg'] is None for r in doc['rows'] if r['grid_id']=='komipo25_0' and r['pollutant']=='PM2.5')
print('콘덴싱 대안에서는2018 전력 대용 하 순배출 증가. 2025발전PM2.5와 완전한 총PM2.5는미산출.')
"""),('gaps',"""assert doc['particle_audit']['ready_for_mass_calculation'] is False
assert doc['service']['context']['capacity_verified'] is False
assert doc['complete_primary_pm25_net_kg'] is None
assert doc['cost_per_kg_krw'] is None and doc['observed_npv_krw'] is None
print('용량100만kcal/h 충돌 / 효율표 가격제목·평균92.3vs92.375 / CPM단위 충돌 보존')
print('측정군 고정계수 및1/η 보정. 검증된 비선형 연소함수·건강편익 아님.')
""")]
    namespace={}
    for i,(name,source) in enumerate(code,1):
        stream=StringIO()
        with redirect_stdout(stream):exec(compile(source,'<trusted-burner-audit>','exec'),namespace)
        cells.append(dict(cell_type='code',id=name,metadata={},source=source.splitlines(keepends=True),
            execution_count=i,outputs=[dict(output_type='stream',name='stdout',text=stream.getvalue().splitlines(keepends=True))]))
    cells.append(dict(cell_type='markdown',id='takeaways',metadata={},source=[
        '## Takeaways\n자료 선택에 따라 결론이 달라진다. 신제품실험을 실주택 관측으로 승격하지 않고, 조건부 비교의 보조전력·열효율·입자범위를 명시한다. 다음은 실제 부하/기동 원시자료·동일현장 O&M·응축성 계수 단위 검증이다.\n']))
    note=dict(nbformat=4,nbformat_minor=5,cells=cells,metadata=dict(
        kernelspec=dict(display_name='Python3',language='python',name='python3'),
        language_info=dict(name='python',version=platform.python_version()),
        execution=dict(runner='stdlib sequential exec',executed_cells=3)))
    (BUNDLE/'review.ipynb').write_text(dumps(note)+'\n',encoding='utf-8',newline='\n')


def main():
    doc,sources=example()
    (BUNDLE/'burner-review.json').write_text(dumps(doc)+'\n',encoding='utf-8',newline='\n')
    (BUNDLE/'burner-review.html').write_text(html_report(doc,sources),encoding='utf-8',newline='\n')
    (BUNDLE/'burner-review.csv').write_bytes(csv_report(doc).encode('utf-8'))
    notebook();print('보일러2군×전력3시나리오×2물질 / 보고서3형식 / 감사3셀 실행')


if __name__=='__main__':main()
