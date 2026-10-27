"""Execute the compact, rerunnable evidence notebook (no synthetic observations)."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
OUT=ROOT/'data/road_policy_expansion/2026-10-22'
CELLS=[
'''from clicomap.data_access.policy_research import load_research, attach_lengths, link_candidates
from clicomap.data_access.regional_roads import load_regional_roads
from hashlib import sha256
from pathlib import Path
import json
r=load_research()
v,s,_=load_regional_roads()
e=attach_lengths(s,r)
print(json.dumps({k:r['audit'][k] for k in ['segments_by_region','speed_length_matched','verified_point_link_time_joins','fleet_marginal_cells','fleet_joint_fuel_age_cells','menu_records','library_records']},ensure_ascii=False))
assert len({x['speed_id'] for x in r['matches']})==len(s)
assert sum('road_length_reference' in x for x in e)==r['audit']['speed_length_matched']
print('No duplicate speed match keys; zero verified point/link/time joins.')''',
'''from clicomap.planning.road_observations import road_reference
volume=next(x for x in v if x['id']=='DG-VDS7-1-7')
speed=next(x for x in s if x['id']=='DG-S1-1-R1-7')
d=next(x for x in link_candidates(volume,r) if x['direction_candidate'])
ref=road_reference(volume,speed,region='27260',vehicle_type='passenger_small',category='total',
 distance_km=d['length_km'],fleet_fraction=.2,repetitions=2,confirmed=True,
 distance_reference={**d,'spatial_transfer_confirmed':True},
 transfer_note='Illustrative transfer: 2024 count to 2026 map geometry; different corridor speed proxy; 20% fleet share and two repetitions assumed.')
expected=volume['total']*d['length_km']*.2*2
assert abs(ref['reference_total_vkt_km']-expected)<1e-9
print(json.dumps(dict(observed_lane_hour_passes=volume['total'],source_link_km=d['length_km'],
 conditional_vkt=expected,assumed_fleet_share=.2,assumed_repetitions=2,
 source_volume_id=volume['id'],speed_proxy_id=speed['id'],spatial_candidate=d['link_id'],
 verified_join=False),ensure_ascii=False))
print('No multiplication by three lanes; live map speed excluded.')''',
'''from clicomap.planning.policy_discovery import discover, research_plan
paths=discover('축사 분뇨 처리와 실내 공기청정, 항만 AMP를 비교',r['catalog'])
plan=research_plan('여러 사업 비교',paths,r['catalog'])
assert plan['quantitative_effect_available'] is False
assert all(x['quantitative_effect_available'] is False for x in paths)
print(json.dumps([(x['id'],x['endpoint'],x['implementation_status']) for x in paths],ensure_ascii=False))
print('Inspection fuel and age marginals are not joined; foreign efficiencies are not Korean defaults.')'''
]


def main():
    cells=[dict(cell_type='markdown',metadata={},source=['# 도로·차량 구성·정책 경로 근거 검토\n',
        '실제 원문 기반 품질검사. 조건부 VKT 예제의 배분·반복·기간 전용은 가정이며 정책 효과 검증이 아닙니다.\n'])]
    namespace={}
    for n,code in enumerate(CELLS,1):
        buffer=io.StringIO()
        with redirect_stdout(buffer):exec(compile(code,'review_evidence_cell_'+str(n),'exec'),namespace)
        cells.append(dict(cell_type='code',metadata={},execution_count=n,source=code.splitlines(keepends=True),
            outputs=[dict(output_type='stream',name='stdout',text=buffer.getvalue().splitlines(keepends=True))]))
    notebook=dict(cells=cells,nbformat=4,nbformat_minor=5,
        metadata=dict(kernelspec=dict(display_name='Python 3',language='python',name='python3')))
    (OUT/'review_evidence.ipynb').write_text(json.dumps(notebook,ensure_ascii=False,indent=2)+'\n',encoding='utf-8',newline='\n')
    print('Executed',len(CELLS),'cells.')


if __name__=='__main__':main()
