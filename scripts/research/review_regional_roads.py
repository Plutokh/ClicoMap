"""Run the inspectable evidence cells and preserve their actual stdout in a notebook."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
OUT=ROOT/'data/regional_roads/2026-10-22'

CELLS=[
'''from pathlib import Path
from hashlib import sha256
import json
from clicomap.data_access.regional_roads import load_regional_roads
from clicomap.data_access.road_activity import load_bundle, province_proxy
from clicomap.planning.road_observations import road_reference
from clicomap.planning.vehicle_cohorts import evaluate_cohorts
bundle=Path('data/regional_roads/2026-10-22')
audit=json.loads((bundle/'audit.json').read_text(encoding='utf-8'))
for name,digest in audit['outputs'].items():
    assert sha256((bundle/name).read_bytes()).hexdigest()==digest
volumes,speeds,versions=load_regional_roads(bundle)
print('Preserved sources:',audit['source_count'])
print('Volume records:',len(volumes),'Speed records:',len(speeds))
print('Outside/unverified Busan survey-hour rows:',audit['busan_outside_or_unverified_hours'])
print('Blank Busan speed cells:',audit['busan_empty_hourly_speed_cells'])
print('Missing/ambiguous speeds:',audit['speed_missing'],'Nonpositive speeds:',audit['speed_nonpositive'])
assert audit['class_total_mismatches']==[]
''',
'''source,activity,old_versions=load_bundle()
examples=[]
for code in ('26','27','28'):
    v=next(r for r in volumes if r['region_code']==code and r.get('observation_status')!='outside_or_unverified_survey_hours' and r['total']>0)
    s=next(r for r in speeds if r['region_code']==code and r['speed_kmh'] is not None and 5<=r['speed_kmh']<=120 and not r.get('quality_note'))
    ref=road_reference(v,s,region=code+'110',vehicle_type='passenger_small',category='total',
                       distance_km=1.5,fleet_fraction=.2,repetitions=2,
                       transfer_note='Reproduction scenario only: assumed segment length, fuel/model-month/size share, repeated observation windows and unmatched road/period average speed transfer.',confirmed=True)
    c=dict(id=code,vehicle_type='passenger_small',fuel='diesel',model_month='2010-01',ambient_temperature_c=15.,
           reference_total_vkt_km=ref['reference_total_vkt_km'],reference_speed_bins=ref['reference_speed_bins'],
           policy_total_vkt_km=ref['reference_total_vkt_km']*.6,policy_speed_bins=[dict(speed_kmh=40.,vkt_share=1.)],
           device_reduction_fraction={'NOx':0.,'PM2.5':0.},device_basis='Assumed no additional control',
           activity_basis=ref['activity_basis'],assumption_note=ref['assumption_note'],
           road_observation_provenance=ref['provenance'])
    r=evaluate_cohorts([c],source['factors'],inventory_year=2026,assumptions_confirmed=True)
    assert not r['policy_effect_validated'] and r['health_benefit'] is None
    assert r['ambient_pm25_change'] is None
    used={f for row in r['rows'] for f in row['factor_ids']}
    factors=[f for f in source['factors'] if f['id'] in used]
    assert evaluate_cohorts(r['cohorts'],factors,inventory_year=2026,assumptions_confirmed=True)==r
    examples.append(dict(region=code,interpretation='conditional scenario; not policy outturn or a regional ranking',
                         result=r,factors=factors,versions=dict(existing=old_versions,roads=versions)))
    print(code,'road count:',v['total'],'conditional VKT:',ref['reference_total_vkt_km'],
          'road average speed:',s['speed_kmh'],'fleet VKT observed:',ref['provenance']['fleet_vkt_observed'])
(bundle/'model_examples.json').write_text(json.dumps(examples,ensure_ascii=False,indent=2)+'\\n',encoding='utf-8',newline='\\n')
''',
'''# Independently check the first XLSX movement and refuse an out-of-survey zero.
v=next(r for r in volumes if r['id']=='BS-14-14')
s=next(r for r in speeds if r['id']=='BS-S42-1-6')
assert v['passenger']==141 and s['speed_kmh']==30.9
ref=road_reference(v,s,region='26110',vehicle_type='passenger_small',category='passenger',
                   distance_km=1.5,fleet_fraction=.2,repetitions=2,transfer_note='Explicit scenario transfer assumption',confirmed=True)
assert abs(ref['reference_total_vkt_km']-84.6)<1e-10
outside=next(r for r in volumes if r.get('observation_status')=='outside_or_unverified_survey_hours' and r['total']==0)
try:
    road_reference(outside,s,region='26110',vehicle_type='passenger_small',category='total',
                   distance_km=1.,fleet_fraction=.2,repetitions=2,transfer_note='Must not accept this zero',confirmed=True)
except ValueError as exc:
    print('Rejected out-of-survey zero:',str(exc))
else:
    raise AssertionError('Out-of-survey zero was accepted')
proxy=province_proxy(activity,'26110',2024,'passenger_small','diesel')
assert proxy['status']=='survey_proxy'
assessment=json.loads((bundle/'join_assessment.json').read_text(encoding='utf-8'))
assert assessment['no_independence_join'] and not assessment['model_connection']['public_fleet_age_fuel_join_available']
print('Independent dimensional check: 141 × 1.5 × 0.2 × 2 =',ref['reference_total_vkt_km'],'vehicle-km')
print('TS province mileage remains a separate survey_proxy; no road fuel/model-month joint distribution was observed.')
'''
]


def main():
    import os
    os.chdir(ROOT)
    namespace={}
    cells=[dict(cell_type='markdown',metadata={},source=[
        '# Regional road observations: executed evidence\n',
        'Public road counts and aggregate speeds are preserved observations. Fleet VKT, fuel/model-month allocation, spatial/temporal transfer and policy response remain explicit assumptions. These cells do not estimate observed policy effects.'])]
    for i,code in enumerate(CELLS,1):
        output=StringIO()
        with redirect_stdout(output):
            exec(compile(code,f'regional_road_review_cell_{i}','exec'),namespace)
        cells.append(dict(cell_type='code',metadata={},execution_count=i,source=code.splitlines(keepends=True),
                          outputs=[dict(output_type='stream',name='stdout',text=output.getvalue().splitlines(keepends=True))]))
        print(output.getvalue(),end='')
    notebook=dict(nbformat=4,nbformat_minor=5,metadata=dict(kernelspec=dict(display_name='Python 3',language='python',name='python3'),
                                                         language_info=dict(name='python')),cells=cells)
    (OUT/'review_evidence.ipynb').write_text(json.dumps(notebook,ensure_ascii=False,indent=2)+'\n',encoding='utf-8',newline='\n')


if __name__=='__main__':
    main()
