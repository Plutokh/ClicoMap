"""Build and execute a small trusted audit companion using standard Python.

No notebook/kernel packages are installed in the available runtimes. Execute
only the three repository-authored cells below, capture stdout, and disclose the
runner. This is not execution of uploaded or arbitrary notebook code.
"""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import platform

ROOT=Path(__file__).resolve().parents[2]


def main():
    cells=[]
    def md(id,text):cells.append(dict(cell_type='markdown',id=id,metadata={},source=text.splitlines(keepends=True)))
    def code(id,text):cells.append(dict(cell_type='code',id=id,metadata={},source=text.splitlines(keepends=True),execution_count=None,outputs=[]))
    md('summary','# 전력 경계·부분부하 검증 동반 노트\n\n## tl;dr\n국내 연구계수21개와 제조사 연비6점을 보존한다. 전국 계통계수와 현장 부하곡선은 미확보다. 조건부 계산의 단위와 범위만 검증한다.\n')
    md('methods','## Context & Methods\n원문은 source_manifest.json의 URL·SHA256으로 추적한다. 발전단→소비단 공급비0.94와 난방 동일 서비스·나라호 효율0.9는 가정이다. 부분부하 예시는 현장 실적이 아니다.\n\nJupyter·nbformat·커널 패키지는 미설치다. 저장된 세 셀을 표준 Python 순차 실행기로 위에서 아래로 실행하고 stdout을 기록했다. 커널에서 실행했다고 주장하지 않는다.\n')
    code('load',"""from pathlib import Path
import sys, math
ROOT=next(p for p in [Path.cwd(),*Path.cwd().parents] if (p/'clicomap').is_dir())
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))
from clicomap.data_access.power_boundary import load_power_boundary
from clicomap.data_access.matched_cases import load_cases
from clicomap.planning.energy_profiles import compare_power, integrate_fuel, nara_curve_coverage
data=load_power_boundary(); cases=load_cases()
print('원문',data['audit']['new_documents'],'계수',len(data['power']['factors']),'CAPSS행',data['inventory']['records'])
assert data['inventory']['duplicate_keys']==0
assert data['power']['national_grid_factor'] is None
""")
    md('data','## Data\n발전원·준공시기 계수: KEI2021 PDF79쪽 표3-10, KEI2022 PDF58쪽 표3-8·각주17~18. 연료곡선: 제조사 December2022 지침 보관본 PDF23~24쪽. 활동량: 이전 동결 현장 묶음 강릉43일·나라호2019~2023. 빈 배출량 셀을0으로 채우지 않는다.\n')
    code('boundary',"""print('## Results: 조건부 순대체 kg')
for cid in ['gangneung_2017','nara_2019_2023']:
    case=next(c for c in cases['cases'] if c['id']==cid)
    result=compare_power(case,data,['kei21_coal_0','kei21_lng_cc_6'],delivery_ratio=.94,confirmed=True,service_equivalent=cid=='gangneung_2017')
    for row in result['rows']:
        assert math.isclose(row['onsite_replaced_kg']-row['upstream_kg'],row['net_replaced_kg'])
        print(cid,row['pollutant'],row['profile'],round(row['net_replaced_kg'],6))
    assert result['npv_krw'] is None and result['health_benefit_krw'] is None
""")
    code('load-curve',"""curve=data['engine']
settings=dict(rated_shaft_kw=805,efficiency=.94,fuel_density_kg_l=.8504,fuel_price_krw_l=1558,confirmed=True)
half=integrate_fuel(curve,[dict(load_fraction=.5,hours=2)],**settings)
full=integrate_fuel(curve,[dict(load_fraction=1,hours=1)],**settings)
assert half['totals']['shaft_kwh']==full['totals']['shaft_kwh']==805
assert half['totals']['fuel_kg']>full['totals']['fuel_kg']
print('같은805kWh축: 50%부하2h',half['totals']['fuel_kg'],'kg; 100%부하1h',full['totals']['fuel_kg'],'kg')
coverage=nara_curve_coverage(curve)
assert not coverage['in_domain'] and coverage['fuel_l_h'] is None
print('나라호 주기관 전용 검토 부하',round(coverage['load_fraction']*100,3),'%: 범위밖·미산출')
""")
    md('takeaways','## Takeaways\n단위·시간 적분·범위 확인을 통과했다. 발전원 대용 비교를 전국 실제 감축량으로 승격하지 않는다. 연료 곡선은 NOx·PM2.5 부하곡선이 아니다. 부하17%의 정박용 발전기·연료 계량과 설치·유지관리 정산이 다음 수집 우선순위다. 작은 수치 검증표이므로 차트는 추가하지 않았다.\n')
    namespace={};count=0
    for cell in cells:
        if cell['cell_type']!='code':continue
        count+=1;output=StringIO()
        with redirect_stdout(output):exec(compile(''.join(cell['source']),'<trusted-audit-cell>','exec'),namespace)
        cell['execution_count']=count
        cell['outputs']=[dict(output_type='stream',name='stdout',text=output.getvalue().splitlines(keepends=True))]
    notebook=dict(nbformat=4,nbformat_minor=5,metadata=dict(kernelspec=dict(display_name='Python3',language='python',name='python3'),
                  language_info=dict(name='python',version=platform.python_version()),execution=dict(runner='stdlib sequential exec',executed_cells=count)),cells=cells)
    assert count==3 and len({c['id'] for c in cells})==len(cells)
    dest=ROOT/'data/power_boundary/2026-10-23/review.ipynb'
    dest.write_text(json.dumps(notebook,ensure_ascii=False,indent=2)+'\n',encoding='utf-8',newline='\n')
    print('Executed trusted audit cells:',count)


if __name__=='__main__':main()
