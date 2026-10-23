"""Export explicit assumption demonstrations and run trusted audit cells."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import platform
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from clicomap.data_access.combustion import BUNDLE,load_combustion
from clicomap.data_access.power_actuals import load_power_actuals
from clicomap.data_access.power_boundary import load_power_boundary
from clicomap.data_access.site_energy import load_site_energy
from clicomap.planning.combustion import assess
from clicomap.planning.documents import dumps
from clicomap.reporting.combustion import html_report,csv_report


def examples():
    data=load_combustion();site=load_site_energy();power=load_power_boundary();actuals=load_power_actuals()
    common=dict(confirmed=True,classification_confirmed=True,volume_basis_confirmed=True,
        grid_transfer_confirmed=True,control_efficiencies={'NOx':0.,'PM2.5':0.})
    docs=[]
    for cid in ('cp_heat_recovery','sejin_ir_drying','gamjeon_geothermal_2021'):
        options={}
        if cid=='cp_heat_recovery':options['cp_auxiliary_delta_kwh']=0.
        if cid=='gamjeon_geothermal_2021':
            options.update(service_equivalent=True,heat_value_id='energy2017',gas_energy_basis='gross')
        docs.append(assess(cid,data,site,power,actuals,['kei21_coal_0','kei21_lng_cc_6','komipo25_0'],**common,**options))
    sources={**data['sources'],**site['sources'],**power['sources'],**actuals['sources']}
    return docs,sources


def notebook():
    texts=[('overview','markdown',
        '# 国内 연소·전기화 감사\n\n## tl;dr\n산업2건·가구부하 난방대안1건을 연결했다. 방지0%·씨피 부대전력0은 예시 가정이며 현장 관측이 아니다. CAPSS VII 기존 수집본 재사용, 새 감축편람·발열량 원문 수집.\n\n## Context & Methods\nkg/천m³, MJ/Nm³, kg/MWh를 각각 맞추고 방지 전 잠재량과 배출구·상류 순감축을 분리한다. 같은 현장의 비용 보고를 보존하되 실제 지급·전체O&M 미확보로 원/kg·NPV를 산출하지 않는다.\n'),
        ('arithmetic','code',"""from pathlib import Path
import sys, math
ROOT=next(p for p in [Path.cwd(),*Path.cwd().parents] if (p/'clicomap').is_dir())
sys.path.insert(0,str(ROOT/'scripts/research'))
from export_combustion import examples
docs,sources=examples()
assert math.isclose(docs[0]['rows'][0]['conditional_net_replaced_kg'],261.57076)
assert docs[1]['activity']['additional_electric_kwh']==132000
assert docs[2]['activity']['additional_electric_kwh']==86693
assert math.isclose(docs[2]['activity']['gas_nm3'],1320772/43.1)
print('열회수 예시 NOx261.57076kg/년: 원문2%·방지0%·추가전력0 가정')
print('건조 전력+132000kWh / 난방 가구대안+86693kWh. 실측 전체시스템 전력과 혼합하지 않음.')
"""),('missing','code',"""from clicomap.data_access.combustion import load_combustion
from clicomap.planning.combustion import inventory_mass
catalog={r['id']:r for r in load_combustion()['catalog']['factors']}
v=inventory_mass(catalog['industrial_lng_boiler'],1,'1000m3','NOx')
assert v=={'potential_kg':3.7,'outlet_kg':None}
assert inventory_mass(catalog['industrial_cog_boiler'],1,'1000m3','PM2.5')['outlet_kg'] is None
assert all(r['conditional_net_replaced_kg'] is None for d in docs for r in d['rows'] if r['profile_id']=='komipo25_0' and r['pollutant']=='PM2.5')
print('방지효율 미확보→배출구None / 코크스가스PM2.5 공란→None / 2025발전사PM2.5→None')
"""),('precision','code',"""from copy import deepcopy
from clicomap.data_access.site_energy import load_site_energy
from clicomap.data_access.power_boundary import load_power_boundary
from clicomap.data_access.power_actuals import load_power_actuals
from clicomap.planning.combustion import assess
options=deepcopy(docs[1]['inputs']);options.pop('case_id');pids=options.pop('profile_ids')
options['control_efficiencies']={'NOx':.99,'PM2.5':.99}
d=assess('sejin_ir_drying',load_combustion(),load_site_energy(),load_power_boundary(),load_power_actuals(),pids,**options)
assert all(r['conditional_net_replaced_kg']<0 for r in d['rows'] if r['conditional_net_replaced_kg'] is not None)
print('방지99% 전용 가정에서는 순배출 증가. 음수 보존. 부하별 연소·2차 화학 함수 아님.')
"""),('takeaways','markdown',
        '## Takeaways\n같은 조건에서도 기준 방지효율과 전력 대용값에 따라 결론이 바뀐다. 현장 연소·원가 원장·부하별 원계량이 다음 수집 우선순위다. 친환경 보일러 정책 단위감축3.6kg/대·년은 별도2017 연구 기본값이며 여기에 더하지 않는다.\n\n노트는 Jupyter 커널 패키지 없이 저장소가 작성한 신뢰된 세 셀을 표준 Python 순차 실행기로 실행했다. Jupyter 커널 실행을 주장하지 않는다.\n')]
    cells=[];namespace={};count=0
    for name,kind,source in texts:
        cell=dict(cell_type=kind,id=name,metadata={},source=source.splitlines(keepends=True))
        if kind=='code':
            count+=1;stream=StringIO()
            with redirect_stdout(stream):
                exec(compile(source,'<trusted-combustion-audit>','exec'),namespace)
            cell.update(execution_count=count,outputs=[dict(output_type='stream',name='stdout',text=stream.getvalue().splitlines(keepends=True))])
        cells.append(cell)
    note=dict(nbformat=4,nbformat_minor=5,cells=cells,metadata=dict(
        kernelspec=dict(display_name='Python3',language='python',name='python3'),
        language_info=dict(name='python',version=platform.python_version()),
        execution=dict(runner='stdlib sequential exec',executed_cells=count)))
    (BUNDLE/'review.ipynb').write_text(dumps(note)+'\n',encoding='utf-8',newline='\n')


def main():
    docs,sources=examples()
    for doc in docs:
        name=doc['activity']['id']
        (BUNDLE/(name+'.json')).write_text(dumps(doc)+'\n',encoding='utf-8',newline='\n')
        (BUNDLE/(name+'.html')).write_text(html_report(doc,sources),encoding='utf-8',newline='\n')
        (BUNDLE/(name+'.csv')).write_bytes(csv_report(doc).encode('utf-8'))
    notebook()
    print('3사례 조건부 예시 / HTML·CSV·JSON / 감사노트3셀 실행')


if __name__=='__main__':main()
