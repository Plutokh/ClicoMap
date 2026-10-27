"""Deterministic example and executable audit of source boundaries and energy balance."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import platform
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from clicomap.data_access.heating_certificates import BUNDLE,load_heating_certificates
from clicomap.planning.heating_certificates import assess
from clicomap.planning.documents import dumps
from clicomap.reporting.heating_certificates import html_report,csv_report


def example_request():
    return dict(question='온수보일러를 공기-물 히트펌프로 전환하는 동일열 시나리오',heatpump_id='hp-26-5',
        boiler_id='boiler-26-20',condition_id='heating1',useful_heat_kwh=100000.,heat_value_id='energy2022',
        boiler_aux_kwh=None,heatpump_aux_kwh=None,gas_price_krw_nm3=None,electric_price_krw_kwh=None,
        grid_id=None,gas_nox_factor_kg_knm3=None,
        scope_note='설명용 동일 유효열10만kWh·출수45°C 온수 시나리오. 평가기간·현장부하·계절분포는 미확정. 인증 HHV효율과 COP의 일정 전용 가정.',
        cost_note='',emissions_note='',confirmed=True,grid_proxy_confirmed=False)


def example():return assess(load_heating_certificates(),example_request())


def notebook():
    cells=[dict(cell_type='markdown',id='scope',metadata={},source=[
        '# 난방 전환 인증자료 감사 v2\n\n## tl;dr\n히트펌프11개·보일러499개를 보존하고 온수·양의 HHV효율13개만 비교한다. v2는 세부특징열의44개 조건별 능력·소비전력 보고값을 추가해 v1의 미확보 분류를 정정한다.\n\n## Context & Methods\n엑셀 확장자의 원문은 euc-kr HTML표이며 시트·수식을 실행하지 않았다. 공단2026규정 PDF152~153쪽(인쇄303~306쪽)을 육안 확인했다. 아래3개 저장소 작성 셀은 stdlib 순차 실행으로 실행했으며 Jupyter 커널을 사용하지 않았다.\n'])]
    scripts=[('data',"""from pathlib import Path
import sys,math
ROOT=next(p for p in [Path.cwd(),*Path.cwd().parents] if (p/'clicomap').is_dir())
sys.path.insert(0,str(ROOT/'scripts/research'))
from export_heating_certificates import example_request
from clicomap.data_access.heating_certificates import load_heating_certificates
from clicomap.planning.heating_certificates import assess
data=load_heating_certificates(); r=example_request(); d=assess(data,r)
assert len(data['records']['heatpumps'])==11 and len(data['records']['boilers'])==499
assert sum(b['comparison_eligible'] for b in data['records']['boilers'])==13
assert data['records']['coverage']['boiler_coverage_complete'] is False
assert d['boiler_snapshot']['hhv_efficiency']==.887
assert sum(len(h['condition_performance']) for h in data['records']['heatpumps'])==44
assert d['condition_performance_snapshot']['reported_capacity_w']==70324
print('11개HP·499개보일러·13개온수비교. 목록500건과내보내기499건 불일치 보존')
"""),('balance',"""x=d['result']
assert math.isclose(x['gas_nm3']*42.7*.887/3.6,100000)
assert math.isclose(x['heatpump_main_kwh']*3.59,100000)
assert x['additional_power_kwh'] is None and x['assumed_energy_cost_saving_krw'] is None
assert x['assumed_net_nox_reduction_kg'] is None and x['health_benefit_krw'] is None
assert x['seasonal_cop'] is None and x['capacity_feasible'] is None
print('HHV 가스Nm³:',x['gas_nm3'],'/ 본체kWh:',x['heatpump_main_kwh'],'/ 부대전력·순비용·순NOx 미산출')
"""),('conditions',"""conditions={c['id']:c for c in data['records']['conditions']}
assert conditions['heating1']['outlet_water_c']==45
assert conditions['heating2']['outlet_water_c']==55
assert conditions['low_temperature']['air_dry_c']==-15
assert conditions['defrost']['outlet_water_c'] is None
hp=next(h for h in data['records']['heatpumps'] if h['id']=='hp-26-11')
assert hp['condition_performance']['heating1']['capacity_role_ambiguous']
assert not hp['condition_performance']['defrost']['usual_2dp_rounding_overlap']
assert hp['condition_performance']['defrost']['reported_cop']==2.76
r['condition_id']='low_temperature'; cold=assess(data,r)
assert cold['condition_performance_snapshot']['reported_capacity_w']==51959
assert math.isclose(cold['result']['heatpump_main_kwh']*2.38,100000)
assert cold['result']['heatpump_main_kwh']>x['heatpump_main_kwh']
print('독립 시험조건별 동일열 전력 증가 배수:',cold['result']['heatpump_main_kwh']/x['heatpump_main_kwh'],'/ 연간계절성 아님')
""")]
    scope={}
    for i,(name,source) in enumerate(scripts,1):
        out=StringIO()
        with redirect_stdout(out):exec(compile(source,'<trusted-heating-audit>','exec'),scope)
        cells.append(dict(cell_type='code',id=name,metadata={},source=source.splitlines(keepends=True),execution_count=i,
            outputs=[dict(output_type='stream',name='stdout',text=out.getvalue().splitlines(keepends=True))]))
    cells.append(dict(cell_type='markdown',id='takeaways',metadata={},source=[
        '## Takeaways\n일반 날씨곡선·연간COP로 보간하지 않는다. 조건별 능력·전력 보고값을 확보했으나 현장 열부하·분배손실·부대전력·요금·원시험성적서·실제 설치비·증분운영비가 필요하다. 정격/실측 단일값1건과 통상 반올림 대조 미일치1건은 원문 재확인 대상으로 보존했다.\n']))
    return dict(nbformat=4,nbformat_minor=5,cells=cells,metadata=dict(kernelspec=dict(name='python3',display_name='Python3',language='python'),
        language_info=dict(name='python',version=platform.python_version()),execution=dict(runner='stdlib sequential exec',executed_cells=3)))


def main():
    d=example()
    for name,value in [('heating-certificates-review.json',dumps(d)+'\n'),('heating-certificates-review.html',html_report(d)),
        ('heating-certificates-review.csv',csv_report(d)),('review.ipynb',dumps(notebook())+'\n')]:
        (BUNDLE/name).write_bytes(value.encode('utf-8'))
    print('난방 시험조건별 예시3형식·감사3셀 내보내기 완료')


if __name__=='__main__':main()
