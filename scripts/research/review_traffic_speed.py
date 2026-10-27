"""Reproducible quality/EF audit; saves executed Python cells without claiming Jupyter UI QA."""
from pathlib import Path
import contextlib
import io
import json
import sys
import importlib.util

ROOT=Path(__file__).resolve().parents[2]
OUT=ROOT/'data/traffic_speed/2026-10-25'


def main():
    cells=[];namespace={'__name__':'__audit__'}
    def markdown(text):cells.append(dict(cell_type='markdown',metadata={},source=text.splitlines(keepends=True)))
    def code(text):
        capture=io.StringIO()
        with contextlib.redirect_stdout(capture):exec(compile(text,'traffic_speed_review','exec'),namespace)
        output=capture.getvalue();print(output,end='')
        cells.append(dict(cell_type='code',metadata={},source=text.splitlines(keepends=True),execution_count=1+sum(c['cell_type']=='code' for c in cells),
            outputs=[dict(output_type='stream',name='stdout',text=output.splitlines(keepends=True))]))
    markdown('''# 도로별 시간대 속도 검산

## tl;dr
2024·2025년1월314,638개 링크-일을 확보했다. 같은 구간의 과거 추이와 조건부 배출계수 입력에만 쓴다.
24개 집계 속도의 산술평균과 공식 일평균·VKT 가중평균은 다르다. 공개 속도만으로 차량군 주행량은 알 수 없다.

## Context & Methods
단일 링크·방향·KST 날짜·원문24개 시간 열이 자료 단위다. 원문 요청·해시는 source_manifest.json을 따른다.
일부2024년 원문 권역 공란62행은 지역 코드 없이 보존한다. 아래 숫자는 국내 정책 효과가 아닌 검산이다.

### Key Assumptions
예제는2015년1월 제작 경유 대형버스, 기준1000/정책800차량km, 장치 없음, 시간 열별 동일 VKT,
정책 속도+5km/h라는 **사용자 가정**이다.2025년1월21~22일 강남대로 집계 속도만 실제 공개자료다.
월별 링크의 표본수·보간·차종별 대표성·시간 열의 시작/끝 의미·거리 단위·교통량 지점 결합은 미검증이다.
이 노트북은 작은 품질·산식 검산용이다. 시계열 그림은 앱/동결 보고서의 공유 렌더러에서 제공한다.
''')
    code('''from pathlib import Path
import sys, json, hashlib, math
import pandas as pd
ROOT=Path.cwd()
while not (ROOT/'clicomap').is_dir() and ROOT!=ROOT.parent: ROOT=ROOT.parent
assert (ROOT/'clicomap').is_dir(), '저장소 폴더에서 실행하세요'
sys.path.insert(0,str(ROOT))
FOLDER=ROOT/'data/traffic_speed/2026-10-25'
validation=json.loads((FOLDER/'validation-v2.json').read_text('utf-8'))
manifest=json.loads((FOLDER/'source_manifest.json').read_text('utf-8'))
for source in manifest['sources']:
    body=(ROOT/source['path']).read_bytes()
    assert len(body)==source['bytes'] and hashlib.sha256(body).hexdigest()==source['sha256']
panel=pd.read_parquet(ROOT/validation['panel']['path'])
assert len(panel)==314638 and not panel.duplicated(['date','link_id']).any()
print('원문 해시·날짜/링크 고유키 확인:',len(panel),'링크-일')
''')
    markdown('## Data\n월별·시군구별 완결성을 확인한다. NULL·공란은 결측이며0으로 채우지 않는다.5km/h 미만은 배출계수 범위로 올려 붙이지 않는다.')
    code('''profiles=[]
for month,part in panel.groupby(panel.date.str[:7]):
    profiles.append(dict(month=month,link_days=len(part),links=part.link_id.nunique(),
        complete_days=int(part.complete_arithmetic_mean_kmh.notna().sum()),
        missing_hours=int((24-part.valid_hours).sum()),unmapped_days=int(part.region.eq('').sum()),
        unsupported_ef_hours=int((part.valid_hours-part.ef_supported_hours).sum())))
print(pd.DataFrame(profiles).to_string(index=False))
print('미매핑 원문 권역:',panel.loc[panel.region.eq(''),'district_raw'].unique().tolist())
coverage=panel.groupby(['region',panel.date.str[:7]]).agg(link_days=('date','size'),links=('link_id','nunique')).reset_index()
print('서울25개 구 모두 자료 있음:',coverage.loc[coverage.region.ne(''),'region'].nunique()==25)
''')
    markdown('## Results\n같은 링크의 과거 비교를 재생하고,48개 원문 속도를 각각 비선형 계수에 투입한다. 평균 속도 하나를 넣은 계수와의 차이는 집계 민감도이며 정확도나 정책 검증이 아니다.')
    code('''from clicomap.data_access.traffic_speed import load_speed
from clicomap.planning.traffic_speed import compare,speed_reference,aggregation_sensitivity
from clicomap.planning.vehicle_cohorts import evaluate_cohorts
from clicomap.data_access.road_activity import load_bundle
material=load_speed('11680','1220016200',ROOT)
windows=[dict(id='requested',start='2025-01-15',end='2025-01-29',expected_days=15),
         dict(id='prior-2024',start='2024-01-15',end='2024-01-29',expected_days=15)]
history=compare(material,windows,'11680',material['link_id'],'2025-01-22')
print(pd.DataFrame(history['windows']).to_string(index=False))
print('공고일 비교(km/h, 비보정):',history['case_comparison'])
bridge=speed_reference(material,region='11680',link_id=material['link_id'],source_start='2025-01-21',source_days=2,
    evaluation_start='2025-01-21',evaluation_days=2,weight_basis='uniform_assumption',weights_confirmed=True,
    transfer_note='검산용 가정: 이 링크 집계 속도를 경유버스에 전용하고 모든 시간 열 VKT가 동일하다고 가정',policy_speed_delta=5.)
source,_,versions=load_bundle()
cohort=dict(id='검산 경유버스',vehicle_type='bus_large',fuel='diesel',model_month='2015-01',ambient_temperature_c=None,
    reference_total_vkt_km=1000.,policy_total_vkt_km=800.,reference_speed_bins=bridge['reference_speed_bins'],
    policy_speed_bins=bridge['policy_speed_bins'],speed_profile_provenance=bridge['provenance'],
    device_reduction_fraction={'NOx':0.,'PM2.5':0.},device_basis='검산 가정: 추가 장치 없음',
    activity_basis='검산 가정: 기준1000/정책800차량km',assumption_note=bridge['assumption_note'])
result=evaluate_cohorts([cohort],source['factors'],inventory_year=2025,assumptions_confirmed=True)
result['speed_aggregation_sensitivity']=aggregation_sensitivity(result,source['factors'])
speeds=[b['speed_kmh'] for b in bridge['reference_speed_bins']]
manual_nox=math.fsum(112.1229*v**-1.6393 for v in speeds)/len(speeds)*1.14
assert math.isclose(result['totals']['NOx']['reference_kg'],manual_nox,abs_tol=1e-12)
print('CAPSS VII PDF376 원문 식으로 별도 검산:',manual_nox,'kg NOx')
print(pd.DataFrame(result['speed_aggregation_sensitivity']).to_string(index=False))
audit=dict(profiles=profiles,example_history=history['windows'],example_case=history['case_comparison'],
    example_totals=result['totals'],aggregation_sensitivity=result['speed_aggregation_sensitivity'],
    source_manifest_sha256=hashlib.sha256((FOLDER/'source_manifest.json').read_bytes()).hexdigest(),
    panel_sha256=validation['panel']['sha256'])
# numpy scalar counts are serialized below by the companion builder.
''')
    markdown('''## Takeaways
관측·공식 집계: 링크별 공개 시간대 속도와 원문 시종점·방향·거리 숫자. 파생: 완비24열 산술평균·달력 비교.
가정: 차량군·VKT 크기와 가중치·정책 후 속도. 미확보: 차량군 실제 분포·준수율·구 전체 VKT·인과 농도반응·비용·건강효과.

검증 상태: 각 코드 셀을 동일 Python 네임스페이스에서 위부터 실행해 text 출력과 assertion을 저장했다.
Jupyter 커널 실행과 노트북 뷰어의 시각 검수는 수행하지 않았다. 별도 환경에서 nbformat/nbclient/ipykernel 설치 후
`python -m jupyter nbconvert --execute --to notebook --inplace data/traffic_speed/2026-10-25/review.ipynb`로 확인할 수 있다.
원자료는 로컬에 보존하며 Git에는 업로드하지 않는다. 그림의 UI 검수는 별도 브라우저 검증 기록을 따른다.
''')
    notebook=dict(nbformat=4,nbformat_minor=5,metadata=dict(kernelspec=dict(display_name='Python 3',language='python',name='python3'),
        language_info=dict(name='python',version=sys.version.split()[0]),validation=dict(mode='sequential_python_cells_not_jupyter_kernel',
            visual_notebook_inspection=False,nbformat_available=importlib.util.find_spec('nbformat') is not None)),cells=cells)
    for i,cell in enumerate(cells):cell['id']=f'speed-audit-{i+1}'
    assert all(c.get('outputs') for c in cells if c['cell_type']=='code')
    (OUT/'review.ipynb').write_text(json.dumps(notebook,ensure_ascii=False,indent=2)+'\n','utf-8',newline='\n')
    (OUT/'audit.json').write_text(json.dumps(namespace['audit'],ensure_ascii=False,indent=2,default=lambda v:v.item())+'\n','utf-8',newline='\n')


if __name__=='__main__':main()
