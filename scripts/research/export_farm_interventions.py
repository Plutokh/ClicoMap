"""Public summer counterexample and executable context/transfer audit."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import platform
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from clicomap.data_access.farm_interventions import BUNDLE,load_farm_interventions
from clicomap.planning.farm_interventions import assess,example_request
from clicomap.planning.documents import dumps
from clicomap.reporting.farm_interventions import html_report,csv_report


def notebook():
    cells = [dict(cell_type='markdown',id='context',metadata={},source=[
        '# 액비순환 실증 조건 감사\n\n## tl;dr\n같은 시설의 가을 감축·여름 증가 관측과 가을 환기3구간을 분리했다. 원문 공표비율·표시평균비율·표본수·전용 가정을 구분한다.\n\n## Context & Methods\n5개 관측 조건을 조회하며 기상·질소반응을 예측하지 않는다. 아래 저장소 작성3셀을 stdlib로 순차 실행했으며 Jupyter커널 실행이 아니다.\n'])]
    scripts = [('contexts','''from pathlib import Path
import sys,math
ROOT=next(p for p in [Path.cwd(),*Path.cwd().parents] if (p/'clicomap').is_dir())
sys.path.insert(0,str(ROOT))
from clicomap.data_access.farm_interventions import load_farm_interventions
from clicomap.planning.farm_interventions import assess,example_request,ventilation_case
data=load_farm_interventions();r=example_request()
summer=assess(data,r);r['record_id']='fall-daily';fall=assess(data,r)
assert summer['result']['difference_g_head_h']<0<fall['result']['difference_g_head_h']
assert fall['selected_case']['control_n']==14 and fall['selected_case']['treatment_n']==13
assert fall['result']['published_reduction_pct']!=fall['result']['ratio_of_displayed_means_reduction_pct']
print('같은 시설 계절별 부호반전과 원문 집계차이 보존')
'''),('range','''assert ventilation_case(data,20.)['id']=='fall-q20-25'
assert ventilation_case(data,55.)['id']=='fall-q50-55'
assert ventilation_case(data,30.) is None
assert ventilation_case(data,125.) is None
print('가을환기3구간만조회;공백·범위밖 보간 없음')
'''),('transfer','''r=example_request();r.update(transfer=True,target_season='summer',heads=240,hours=336.,context_note='관측 평균을240두·14일 유지하는 가정;실제 전체기간 인과효과 아님')
d=assess(data,r)
assert math.isclose(d['result']['difference_transfer_kg'],-26.208)
r['target_season']='winter';blocked=assess(data,r)
assert blocked['result']['difference_transfer_kg'] is None and blocked['issues']
assert d['result']['whole_chain_nh3_reduction_kg'] is None
assert d['result']['actual_installation_paid_krw'] is None
assert d['result']['health_benefit_krw'] is None
print('활동량전용은명시가정;다른계절미산출.전과정·실제비용·건강 미확보')
''')]
    scope={}
    for n,(name,code) in enumerate(scripts,1):
        out=StringIO()
        with redirect_stdout(out):
            exec(compile(code,'<trusted-intervention-audit>','exec'),scope)
        cells.append(dict(cell_type='code',id=name,metadata={},source=code.splitlines(keepends=True),execution_count=n,
                          outputs=[dict(output_type='stream',name='stdout',text=out.getvalue().splitlines(keepends=True))]))
    cells.append(dict(cell_type='markdown',id='takeaways',metadata={},source=[
        '## Takeaways\n일별/시간별n을독립농장반복으로간주하지않는다.원문SD를일반정책CI로전용하지않는다.상류ATAD·외부저장·퇴비·살포까지질소·에너지·비용을추가관측해야한다.\n']))
    return dict(nbformat=4,nbformat_minor=5,cells=cells,metadata=dict(
        kernelspec=dict(name='python3',display_name='Python3',language='python'),
        language_info=dict(name='python',version=platform.python_version()),
        execution=dict(runner='stdlib sequential exec',executed_cells=3)))


def main():
    doc=assess(load_farm_interventions(),example_request())
    for name,value in [('farm-intervention-review.json',dumps(doc)+'\n'),('farm-intervention-review.html',html_report(doc)),
                       ('farm-intervention-review.csv',csv_report(doc)),('review.ipynb',dumps(notebook())+'\n')]:
        (BUNDLE/name).write_bytes(value.encode('utf-8'))
    print('여름 증가 실증 예시3형식·감사3셀 내보내기 완료')


if __name__=='__main__':
    main()
