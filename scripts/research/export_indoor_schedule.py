"""Deterministic hypothetical example and executable source/physics companion."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import platform
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from clicomap.data_access.indoor_schedule import BUNDLE,load_indoor_schedule
from clicomap.planning.indoor_schedule import assess,example_request
from clicomap.planning.documents import dumps
from clicomap.reporting.indoor_schedule import html_report,csv_report


def notebook():
    cells=[dict(cell_type='markdown',id='context',metadata={},source=[
        '# 실내 변동 운전 근거·수지 감사\n\n## tl;dr\n국내 주택3곳의 실험체적·챔버CADR4단계와 KCA2023 과거비용8기종을 보존했다. 실제같은현장의 설치비·전체운영비는 미확보다.\n\n## Context & Methods\n구간별 일정 계수 지수해와 해석적 적분으로 상태를 이어 계산한다. 아래3개 저장소 작성 셀을 stdlib로 순차 실행했으며 Jupyter커널 실행이 아니다. 예시는 전부가정이고 실험일재현·인과효과검증이 아니다.\n'])]
    scripts=[('sources',"""from pathlib import Path
import sys,math
ROOT=next(p for p in [Path.cwd(),*Path.cwd().parents] if (p/'clicomap').is_dir())
sys.path.insert(0,str(ROOT))
from clicomap.data_access.indoor_schedule import load_indoor_schedule
from clicomap.planning.indoor_schedule import assess,example_request
data=load_indoor_schedule()
assert len(data['records']['houses'])==3
assert len(data['records']['chamber_cadr'])==4
assert len(data['records']['historical_costs'])==8
assert all(x['natural_ach_h'] is None for x in data['records']['houses'])
assert not data['records']['cost_basis']['matched_to_research_device']
print('주택3·챔버4·과거제품8. 자연침기·기종매칭·실제현장비용 미확보')
"""),('balance',"""r=example_request();r['confirmed']=True
d=assess(data,r)
assert d['rows'][1]['policy_initial_ug_m3']==d['rows'][0]['policy_end_ug_m3']
assert max(abs(x[p+'_balance_residual_ug']) for x in d['rows'] for p in ['base','policy'])<1e-6
assert d['result']['energy_cost_saving_krw'] is None
assert d['result']['actual_installation_paid_krw'] is None
assert d['result']['health_benefit_krw'] is None
print('구간상태연속·해석적적분수지 통과; W·가격·현장설치비·건강 미산출')
"""),('schedule',"""r=example_request();r['confirmed']=True
for s in r['segments']:s['base_cadr_m3h']=150.
d=assess(data,r)
assert math.isclose(d['result']['base_mean_ug_m3'],12.817377622571092)
assert math.isclose(d['result']['policy_mean_ug_m3'],13.554865298115562)
assert d['result']['mean_reduction_ug_m3']<0
print('같은CADR×시간이어도 일정이다르면 평균·종료농도차이. 같은전력소비를뜻하지않음')
""")]
    scope={}
    for i,(name,code) in enumerate(scripts,1):
        out=StringIO()
        with redirect_stdout(out):exec(compile(code,'<trusted-indoor-audit>','exec'),scope)
        cells.append(dict(cell_type='code',id=name,metadata={},source=code.splitlines(keepends=True),execution_count=i,
            outputs=[dict(output_type='stream',name='stdout',text=out.getvalue().splitlines(keepends=True))]))
    cells.append(dict(cell_type='markdown',id='takeaways',metadata={},source=[
        '## Takeaways\nACH50·apparentCADR·입자수/질량·과거시험가격/실제정산의경계를유지한다. 체류0구간도상태를이어간다. 외기·발생·환기·혼합·유효CADR·소비전력시계열을같은현장에서추가확보해야독립검증할수있다.\n']))
    return dict(nbformat=4,nbformat_minor=5,cells=cells,metadata=dict(kernelspec=dict(name='python3',display_name='Python3',language='python'),
        language_info=dict(name='python',version=platform.python_version()),execution=dict(runner='stdlib sequential exec',executed_cells=3)))


def main():
    request=example_request();request['confirmed']=True
    d=assess(load_indoor_schedule(),request)
    for name,value in [('indoor-schedule-review.json',dumps(d)+'\n'),('indoor-schedule-review.html',html_report(d)),
                      ('indoor-schedule-review.csv',csv_report(d)),('review.ipynb',dumps(notebook())+'\n')]:
        (BUNDLE/name).write_bytes(value.encode('utf-8'))
    print('실내 변동운전 예시3형식·감사3셀 내보내기 완료')


if __name__=='__main__':main()
