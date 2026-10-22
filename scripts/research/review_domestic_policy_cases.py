"""Execute trusted companion cells sequentially without a Jupyter dependency."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
OUT=ROOT/'data/domestic_policy_cases/2026-10-23/review.ipynb'


def main():
    cells=[]
    def markdown(text): cells.append(dict(cell_type='markdown',id='markdown-'+str(len(cells)),metadata={},source=text.splitlines(True)))
    markdown('# 국내 4종 정책 사례: 공개자료 품질과 재계산\n\n## 핵심 결과\n남제주 NOx 보고 총량은20,437kg 감소, 총먼지는31kg 증가했다. 공주 보고 전력은3,880kWh, 대천항 보고 AMP 전력은885MWh다. 대전 교실의 챔버CADR×공간계수는162m³/h다. 모두 인과효과와 구별한다. 현장별 완전 비용원장0개로 NPV는 미산출이다.\n\n## 범위와 가정\n네 현장의 보고 단위·기간을 보존한다. 불일치와 다른 사업 비용은 자동 보정·배분하지 않는다. 물리모델의 가정 비교는 별도이며 관측일 재현이 아니다. 표와 원문 위치는 함께 제공한 HTML 및 source_manifest.json을 참조한다.\n\n## 자료\n프로젝트 Python 환경에서 저장소 내부 어느 폴더에서든 실행할 수 있다. 네트워크·API키가 필요 없다. 이 실행기는 표준 Python으로 세 셀을 위에서 아래로 실행하고 실제 stdout을 저장한다. Jupyter 커널 설치를 전제로 하지 않는다.')
    code=[
        "from pathlib import Path\nimport sys, json, math\nROOT=next(p for p in [Path.cwd(),*Path.cwd().parents] if (p/'clicomap').is_dir())\nif str(ROOT) not in sys.path: sys.path.insert(0,str(ROOT))\nfrom clicomap.data_access.domestic_cases import load_cases\nfrom clicomap.planning.domestic_cases import observed, heating_bins, conditional\ndata=load_cases()\nassert len(data['cases'])==4\nprint('추가 확보 원문:',data['audit']['new_documents'],'/ 재사용:',data['audit']['reused_sources'])\nprint('선택한 현장별 완전 비용 원장:',data['audit']['same_target_complete_cost_ledgers'])",
        "for case in data['cases']:\n    print('\\n'+case['name'])\n    for row in observed(case)['values']:\n        print(f\"{row['label']}: {row['value']:,.6g} {row['unit']}\")",
        "heat=data['cases'][1]\nbins=heating_bins(heat)\nannual_power=bins['heat']/.0036*(bins['cold_share']/bins['cold_cop']+(1-bins['cold_share'])/bins['warm_cop'])\nmonthly_power=sum(r['sh_kwh']/r['sh_cop'] for r in heat['observations']['months'] if r['sh_kwh']>0)\nassert math.isclose(annual_power,monthly_power)\nassert math.isclose(sum(r['power_kwh'] for r in heat['observations']['months']),3880)\nfor case in data['cases'][:3]:\n    assert conditional(case,confirmed=True)['status']=='not_calculated_missing_inputs'\nassert all(observed(c)['cost_npv'] is None for c in data['cases'])\nprint('검증 통과: 월별 합계·조화 COP·3종 필수입력 미확보 차단·타사업 비용 미배분')\nprint('남은 검증: 공주 표5/7 불일치, 대천/대산 명칭·기준일 충돌, 대전 교실 청정기 대수 설명 충돌')"
    ]
    namespace={}
    for count,source in enumerate(code,1):
        if count==2:markdown('## 결과\n서로 다른 오염물질·단위·평가기간을 합산하지 않는다. 수치와 원문 계산식을 함께 읽는다.')
        if count==3:markdown('## 검증과 해석\n부분 계산의 정합성과 미입력 차단을 확인한다. 정합성 검사 통과는 원연구·정책의 인과효과 검증과 다르다.')
        buffer=io.StringIO()
        with redirect_stdout(buffer):exec(compile(source,'domestic-case-cell-'+str(count),'exec'),namespace)
        cells.append(dict(cell_type='code',id='code-'+str(count),execution_count=count,metadata={},source=source.splitlines(True),
                          outputs=[dict(output_type='stream',name='stdout',text=buffer.getvalue().splitlines(True))]))
    markdown('## 다음 자료\n해당 시설의 설치·정산·전기·연료·정비 원장과 같은 공간·기간의 물리 입력을 확보해야 한다. 현재 다른 사업 비용은 참고 원장에만 두고, 도시 농도·건강편익·현장별 NPV를 만들지 않는다.')
    notebook=dict(nbformat=4,nbformat_minor=5,metadata=dict(kernelspec=dict(display_name='Python 3',language='python',name='python3'),
        language_info=dict(name='python',version=sys.version.split()[0]),execution=dict(runner='stdlib sequential exec',executed_cells=3)),cells=cells)
    assert sum(c['cell_type']=='code' and c['execution_count'] is not None for c in cells)==3
    assert all(c['cell_type'] in ('markdown','code') and isinstance(c['source'],list) for c in cells)
    OUT.write_text(json.dumps(notebook,ensure_ascii=False,indent=2)+'\n',encoding='utf-8',newline='\n')
    print('3 trusted notebook cells executed top-to-bottom; real output saved:',OUT)


if __name__=='__main__':main()
