"""Executed compact source/model audit companion; no Jupyter viewer claim."""
from pathlib import Path
import contextlib,io,json,sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
OUT=ROOT/'data/vehicle_activity/2026-10-25'


def main():
    cells=[];ns={'__name__':'__audit__'}
    def md(text):cells.append(dict(cell_type='markdown',metadata={},source=text.splitlines(keepends=True)))
    def code(text):
        buffer=io.StringIO()
        with contextlib.redirect_stdout(buffer):exec(compile(text,'activity_review','exec'),ns)
        print(buffer.getvalue(),end='')
        cells.append(dict(cell_type='code',metadata={},execution_count=1+sum(c['cell_type']=='code' for c in cells),
            source=text.splitlines(keepends=True),outputs=[dict(output_type='stream',name='stdout',text=buffer.getvalue().splitlines(keepends=True))]))
    md('''# 2025년 주행거리 측정치 요약과 비교 맥락 검산

## tl;dr
전국·17시도의2025년 공개 주행거리 요약3,186개 셀을 확보했다. 원문 생략72개는 결측으로 보존한다.
2024년까지의 가중 추정치와2025년 측정치 요약 사이에 방법 단절이 있다. 이 조회는2025년 이후 연간 총량을 제공하지 않는다.

## Context & Methods
공식 TMACS의 차종×연료, 차종×유형×규모 표는 서로 다른 주변분포다. 용도3개를 각각 보존한다.
주행거리 단위는 km/대/일이다. 계 행은 상세 행과 중복되고 평균의 합은 총량이 아니다.
출처·정확한 요청·해시는 source_manifest.json, 재사용23/24원장·열 정의는 reused_sources.json에 있다.

### Key Assumptions
모델 검산은 경유 대형버스10대·제작2015-01·이틀·기준30/정책35km/h·정책100km/대/일·추가 장치 없음이라는 가정이다.
144.2는 서울 사업용 **전체 승합차의 경유별** 요약이며 이 버스 차량군·대상 구·도로·연식의 실측이 아니다.
요일/기상 점검은 기존 품질조건을 통과한 일별 자료의 기술적 비교이며 기상보정·신뢰도 점수·인과효과가 아니다.
작은 품질·산식 검산이므로 표와 assertion을 제공한다. 과거 시계열 그림은 앱/동결 보고서에서 별도로 제공한다.
''')
    code('''from pathlib import Path
import sys,json,hashlib,math
ROOT=Path.cwd()
while not (ROOT/'clicomap').is_dir() and ROOT!=ROOT.parent: ROOT=ROOT.parent
assert (ROOT/'clicomap').is_dir(), '저장소 폴더에서 실행하세요'
sys.path.insert(0,str(ROOT))
FOLDER=ROOT/'data/vehicle_activity/2026-10-25'
manifest=json.loads((FOLDER/'source_manifest.json').read_text('utf-8'))
reused=json.loads((FOLDER/'reused_sources.json').read_text('utf-8'))
for s in manifest['sources']+reused['sources']:
    body=(ROOT/s['path']).read_bytes()
    assert len(body)==s['bytes'] and hashlib.sha256(body).hexdigest()==s['sha256']
audit=json.loads((FOLDER/'audit.json').read_text('utf-8'))
assert audit['rows']==3186 and sum(p['omitted_region_cells'] for p in audit['profiles'])==72
assert audit['method_break_year']==2025 and audit['annual_total_available'] is False
print('공식 원문·재사용 해시 확인; 3186셀/생략72셀, 연간총량 미제공')
for p in audit['profiles']: print(p)
''')
    md('## Data\n과거 가중 추정치와2025년 값을 나란히 확인한다. 연료표·규모표를 결합하거나 방법 단절을 주행량 증가율로 해석하지 않는다.')
    code('''from clicomap.data_access.road_activity import load_bundle,province_proxy
from clicomap.data_access.vehicle_activity import load_activity
from clicomap.planning.vehicle_activity import reference
source,legacy,versions=load_bundle()
material=load_activity('11680',ROOT)
ref=reference(material,region='11680',vehicle_type='bus_large',fuel='diesel',use='사업용',count=10,
    evaluation_start='2025-01-21',evaluation_days=2,confirmed=True)
print('2023/24 가중 추정치:',[province_proxy(legacy,'11680',y,'bus_large','diesel','사업용')['daily_km'] for y in (2023,2024)])
print('2025 경유별 승합차 측정치 요약:',ref['daily_km'],'km/대/일; 조건부 VKT:',ref['reference_total_vkt_km'])
size=next(r for r in material['rows'] if r['dimension']=='type_size' and r['vehicle_type']=='승합차' and
    r['use']=='사업용' and r['category']=='일반형' and r['size']=='대형')
print('별도 규모별 대형 승합차 측정치 요약:',size['value'],'km/대/일. 연료 결합 금지.')
assert ref['daily_km']==144.2 and size['value']==195
''')
    md('## Results\n주행거리 대용을 명시적으로 확인한 조건부 NOx 계산을 원문 계수 식으로 별도 검산한다.')
    code('''from clicomap.planning.vehicle_cohorts import evaluate_cohorts
c=dict(id='검산 경유버스',vehicle_type='bus_large',fuel='diesel',model_month='2015-01',ambient_temperature_c=None,
    reference_total_vkt_km=ref['reference_total_vkt_km'],policy_total_vkt_km=2000.,
    reference_speed_bins=[dict(speed_kmh=30.,vkt_share=1.)],policy_speed_bins=[dict(speed_kmh=35.,vkt_share=1.)],
    device_reduction_fraction={'NOx':0.,'PM2.5':0.},device_basis='검산 가정: 추가 장치 없음',
    activity_basis=ref['basis'],assumption_note='검산 가정: 대수·제작연월·정책 VKT·속도',activity_reference_provenance=ref['provenance'])
result=evaluate_cohorts([c],source['factors'],inventory_year=2025,assumptions_confirmed=True)
manual=2884*112.1229*30**-1.6393*1.14/1000
assert math.isclose(result['totals']['NOx']['reference_kg'],manual,abs_tol=1e-12)
print('CAPSS VII PDF376 별도 검산 NOx기준:',manual,'kg')
print('조건부 총량:',result['totals'])
''')
    md('### 같은 공고의 비교 맥락\n요일 구성과 PM·기상 동시 관측 지원을 확인한다. 기상값이 존재한다는 사실은 날씨가 같다는 뜻이 아니다.')
    code('''from clicomap.data_access.question_history import load_history
from clicomap.planning.question_history import assess
data=load_history('11680',event_id='airkorea_1026',speed_link_id='1220016200')
q=dict(question='강남구 공고의 비교 맥락 검산',region='11680',region_name='서울 강남구',start='2025-01-15',days=15,
    event_id='airkorea_1026',speed_link_id='1220016200')
history=assess(data,q);context=history['comparability_context']
case=context['comparisons'][-1]
assert case['calendar_weekday_mix_equal'] is False and context['confidence_score'] is None
print('전후3일 달력요일구성 같음:',case['calendar_weekday_mix_equal'])
print('전후3일 기상 평균 차이(직후-직전, 비보정):',case['full_weather_difference_right_minus_left'])
for p in context['periods']:
    print(p['id'],'PM유효/기상동시/달력일:',p['pm_valid_days'],p['joint_pm_all_weather_days'],p['expected_days'])
review=dict(conditional_totals=result['totals'],reference_vkt=ref['reference_total_vkt_km'],source_daily_km=ref['daily_km'],
    separate_size_daily_km=size['value'],calendar_case=case,confidence_score=None,
    source_manifest_sha256=hashlib.sha256((FOLDER/'source_manifest.json').read_bytes()).hexdigest())
''')
    md('''## Takeaways
실제 확보: 시도·용도별 두 주변분포와 방법 안내. 파생: 품질·같은 기간의 요일 구성·동시 관측일.
대용·가정: 차량군에 적용한 시도 주행거리, 대수·연식·시행기간·정책 속도·주행량. 미확보: 표본수·결합 차령별 현장 VKT·정책 인과효과·비용·건강편익.

검증 상태: 코드 셀을 같은 Python 네임스페이스에서 위부터 실행하고 assertion/text 출력을 저장했다.
Jupyter 커널 실행과 노트북 뷰어 시각 검수는 수행하지 않았다. 별도 환경에서 nbformat/nbclient/ipykernel 설치 후
`python -m jupyter nbconvert --execute --to notebook --inplace data/vehicle_activity/2026-10-25/review.ipynb`로 확인할 수 있다.
''')
    for n,c in enumerate(cells):c['id']=f'activity-review-{n+1}'
    notebook=dict(nbformat=4,nbformat_minor=5,cells=cells,metadata=dict(kernelspec=dict(display_name='Python 3',language='python',name='python3'),
        language_info=dict(name='python',version=sys.version.split()[0]),validation=dict(mode='sequential_python_cells_not_jupyter_kernel',visual_notebook_inspection=False)))
    (OUT/'review.ipynb').write_text(json.dumps(notebook,ensure_ascii=False,indent=2)+'\n','utf-8',newline='\n')
    (OUT/'model_review.json').write_text(json.dumps(ns['review'],ensure_ascii=False,indent=2)+'\n','utf-8',newline='\n')


if __name__=='__main__':main()
