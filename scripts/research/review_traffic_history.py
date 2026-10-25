"""Execute bounded audit cells and save a notebook without installing a kernel."""
from contextlib import redirect_stdout
from pathlib import Path
import io
import json
import platform

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'data/traffic_history/2026-10-25/review-v2.ipynb'


def markdown(text):return dict(cell_type='markdown',metadata={},source=text.splitlines(keepends=True))
def code(text):return dict(cell_type='code',metadata={},source=text.splitlines(keepends=True),execution_count=None,outputs=[])


def main():
    cells=[markdown('''# TOPIS 교통 관측 원문 대조

## 요약
2024/2025년1월 공개 원본의 출처·완결성을 검토하고, 강남구2025-01-22 사례의
고정 지점 합계를 원문24시간 셀에서 별도 계산한다. 정책 준수율·VKT·인과효과는 산출하지 않는다.
이 노트북은 작은 수치 검산용이며 시계열 차트는 제품의 동결 기록 화면에서 검수한다.

## 방법·적용 범위
원본 해시를 먼저 검증한다. 제품에서 결정한 고정 지점 집합을 선택 조건으로만 가져오고,
합계는 openpyxl 원문 행의24개 시간 수치를 직접 더해 교차 검증한다.
결측·공휴일·다른 측정 경계는 README와 validation-v2.json에 보존한다.
원문의 서울시 쉼표·서울 약칭을 처리한 v2이며 v1 원장과 검수본도 그대로 보존한다.
'''),code('''from pathlib import Path
import hashlib,json,sys
import openpyxl
root=Path.cwd().resolve()
while not (root/'clicomap').is_dir():
    if root.parent==root:raise RuntimeError('Repository root not found')
    root=root.parent
sys.path.insert(0,str(root))
folder=root/'data/traffic_history/2026-10-25'
manifest=json.loads((folder/'source_manifest.json').read_text('utf-8'))
for source in manifest['sources']:
    body=(root/source['path']).read_bytes()
    assert len(body)==source['bytes'] and hashlib.sha256(body).hexdigest()==source['sha256']
print('Three original source receipts verified; January2024 reused, not freshly downloaded.')
'''),markdown('## 자료 품질'),code('''validation=json.loads((folder/'validation-v2.json').read_text('utf-8'))
assert validation['duplicate_keys']==0
print(json.dumps(validation['months'],ensure_ascii=False,indent=2))
'''),markdown('## 같은 정책일의 원문 합계 검산'),code('''from clicomap.data_access.question_history import load_history
from clicomap.planning.question_history import assess,checked
request=dict(question='강남구 실제 공고와 활동량 검수',region='11680',region_name='서울 강남구',
             start='2025-01-15',days=15,event_id='airkorea_1026')
record=assess(load_history('11680',event_id='airkorea_1026'),request)
checked(record)
traffic=record['traffic_context']
chosen={(s['station_id'],s['direction'],s['movement']) for s in traffic['stations']}
book=openpyxl.load_workbook(folder/'raw/topis_volume_202501.xlsx',read_only=True,data_only=True)
totals={20250115:[],20250122:[]}
for row in book['2025년 01월'].iter_rows(min_row=2,values_only=True):
    if row[0] in totals and (row[3],row[4],row[5]) in chosen:
        assert len(row[6:])==24 and all(type(v) in (int,float) for v in row[6:])
        totals[row[0]].append(sum(row[6:]))
book.close()
observed={int(r['date'].replace('-','')):r['fixed_panel_count'] for r in traffic['daily'] if r['window']=='requested'}
for day,values in totals.items():
    assert len(values)==traffic['matched_sites'] and sum(values)==observed[day]
    print(day,'matched station-directions',len(values),'published passages',sum(values))
print('Event minus prior same weekday:',sum(totals[20250122])-sum(totals[20250115]))
assert traffic['case_comparison']['after_minus_before'] is None
print('After-minus-before remains missing because after period lacks a complete fixed-panel day.')
print('Window complete days:',[(w['start'],w['valid_days'],w['expected_days']) for w in traffic['windows']])
'''),markdown('''## 해석과 남은 자료
교통량의 변화가 감축·준수율·인과효과를 뜻하지 않는다. 지점 중복 통과와 선택 집합의 대표성이 남는다.
시군구 전체 및 연료×연식×차종별 VKT, 실제 차량경로, 우회·동시정책·외부유입,
동일 범위 비용·건강 근거가 추가로 필요하다. 원문0과 결측을 구분하고 일부 지점 합계로 빈 날짜를 채우지 않는다.

실행 방식: 설치된 .venv-policy Python으로 코드 셀을 순서대로 실행해 아래 출력을 저장했다.
nbformat/nbclient/Jupyter 커널이 없어 표준 Jupyter 엔진 실행이나 노트북 뷰어의 시각 검수는 주장하지 않는다.
저장 JSON 형식과 텍스트 출력은 검토했다. 저장소 루트에서 아래 실행기로 재현할 수 있다.
` .venv-policy/Scripts/python.exe scripts/research/review_traffic_history.py `
''')]
    namespace={'__name__':'__traffic_review__'};count=0
    for i,cell in enumerate(cells):
        cell['id']=f'traffic-{i:02}'
        if cell['cell_type']=='code':
            count+=1;output=io.StringIO()
            with redirect_stdout(output):exec(compile(''.join(cell['source']),f'traffic-review-cell-{count}','exec'),namespace)
            cell.update(execution_count=count,outputs=[dict(output_type='stream',name='stdout',text=output.getvalue().splitlines(keepends=True))])
            print(output.getvalue(),end='')
    notebook=dict(nbformat=4,nbformat_minor=5,cells=cells,metadata=dict(
        kernelspec=dict(display_name='Python 3',language='python',name='python3'),
        language_info=dict(name='python',version=platform.python_version()),
        execution=dict(method='sequential_python_cells_not_jupyter_kernel',visual_notebook_review=False)))
    OUT.write_text(json.dumps(notebook,ensure_ascii=False,indent=2)+'\n','utf-8',newline='\n')
    saved=json.loads(OUT.read_text('utf-8'))
    assert saved['nbformat']==4 and all(c['outputs'] for c in saved['cells'] if c['cell_type']=='code')
    print('Saved executed text audit:',OUT.relative_to(ROOT))


if __name__=='__main__':main()
