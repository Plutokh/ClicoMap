"""Verified 2025 summaries; keep the method break and marginal grain visible."""
from pathlib import Path
import json
import xml.etree.ElementTree as ET
from urllib.parse import urlsplit
from .paths import REPOSITORY
from .replay_predictions import digest,code_digest
from clicomap.planning.vehicle_activity import PROVINCES
from clicomap.utils.file_revision import file_revision

FOLDER=Path('data/vehicle_activity/2026-10-25')


def revisions(repository=REPOSITORY):
    root=Path(repository);folder=root/FOLDER
    files=[folder/name for name in ('source_manifest.json','reused_sources.json','reviewed_activity.json','audit.json')]
    for manifest in ('source_manifest.json','reused_sources.json'):
        path=folder/manifest
        if path.exists():files += [root/s['path'] for s in json.loads(path.read_text('utf-8'))['sources']]
    files += [root/f'clicomap/{part}/vehicle_activity.py' for part in ('data_access','planning','reporting')]
    return tuple(file_revision(p) for p in files)


def load_activity(region,repository=REPOSITORY):
    root=Path(repository).resolve();folder=root/FOLDER;province=PROVINCES.get(str(region)[:2])
    if not isinstance(region,str) or len(region)!=5 or not region.isdigit() or province is None:
        raise ValueError('주행거리 측정치 요약의 적용 시군구를 확인하세요.')
    manifest=json.loads((folder/'source_manifest.json').read_text('utf-8'));reused=json.loads((folder/'reused_sources.json').read_text('utf-8'))
    audit=json.loads((folder/'audit.json').read_text('utf-8'))
    if (manifest.get('version')!=1 or reused.get('version')!=1 or audit.get('version')!=1 or
        audit.get('method')!='2025_published_measurement_summary' or audit.get('method_break_year')!=2025 or
        any(audit.get(k) is not False for k in ('annual_total_available','joint_age_fuel_size_vkt_available','district_road_vkt_observed','sample_counts_available')) or
        digest(folder/'source_manifest.json')!=audit['source_manifest_sha256'] or
        digest(folder/'reused_sources.json')!=audit['reused_sources_sha256']):
        raise ValueError('2025년 주행거리 산출방식·원문 검수 기록이 다릅니다.')
    for source in manifest['sources']:
        path=(root/source['path']).resolve();url=urlsplit(source['url'])
        if (not path.is_relative_to((folder/'raw').resolve()) or url.scheme!='https' or url.hostname!='tmacs.kotsa.or.kr' or
            digest(path)!=source['sha256'] or path.stat().st_size!=source['bytes']):
            raise ValueError('2025년 주행거리 공식 원문·해시가 다릅니다.')
    for s in reused['sources']:
        path=(root/s['path']).resolve()
        if (not path.is_relative_to(root) or digest(path)!=s['sha256'] or path.stat().st_size!=s['bytes']):
            raise ValueError('재사용한 주행거리 자료·열 정의가 다릅니다.')
    if digest(folder/'reviewed_activity.json')!=audit['output_sha256']:
        raise ValueError('검수된 주행거리 요약 원장이 변경됐습니다.')
    panel=json.loads((folder/'reviewed_activity.json').read_text('utf-8'))
    if panel.get('version')!=1 or len(panel['rows'])!=audit['rows']:
        raise ValueError('주행거리 측정치 요약 행수가 다릅니다.')
    selected=[r for r in panel['rows'] if r['region']==province]
    schema=next(s for s in manifest['sources'] if s['id']=='fuel_layout')
    labels={n.attrib.get('dataField'):n.attrib.get('headerText') for n in ET.fromstring((root/schema['path']).read_text('utf-8').lstrip()).iter('DataGridColumn')}
    raw_index={}
    for s in manifest['sources']:
        if s.get('observation_year')!=2025:continue
        records=json.loads((root/s['path']).read_text('utf-8'))
        for r in records:
            key=(s['id'],r['SEQ'])
            if key in raw_index:raise ValueError('주행거리 원문 SEQ가 중복됐습니다.')
            raw_index[key]=(s,r)
    for r in selected:
        s,original=raw_index[(r['source_id'],r['source_row'])]
        fuel=s['dimension']=='fuel'
        if (r['value']!=original.get(province) or r['source_value_present']!=(province in original) or r['region_name']!=labels[province] or
            r['year']!=int(original['YEAR']) or r['use']!=original['CAR_USE_NM'] or
            r['vehicle_type']!=original['CAR_CLS_NM'] or r['dimension']!=s['dimension'] or r['unit']!=s['unit'] or
            r['category']!=(original.get('FUEL_CLS_NM','계') if fuel else original.get('CAR_PPSE_NM','계')) or
            r['size']!=('' if fuel else original.get('CAR_DTL_CLS_NM','계')) or
            r['source_file']!=s['path'] or r['source_sha256']!=s['sha256'] or r['source_zero']!=(original.get(province)==0) or
            r['aggregate_row']!=(r['vehicle_type']=='계' or r['category']=='계' or not fuel and r['size']=='계')):
            raise ValueError('주행거리 검수 셀과 원문 지역·SEQ·수치가 다릅니다.')
    source=dict(evidence_stage='2025_published_measurement_summary',method_break_year=2025,
        manifest_sha256=digest(folder/'source_manifest.json'),audit_sha256=digest(folder/'audit.json'),
        panel_sha256=audit['output_sha256'],verified_sources=manifest['sources'],reused_sources=reused['sources'],
        annual_total_available=False,joint_age_fuel_size_vkt_available=False,district_road_vkt_observed=False,sample_counts_available=False,
        code_sha256={f'clicomap/{part}/vehicle_activity.py':code_digest(root/f'clicomap/{part}/vehicle_activity.py') for part in ('data_access','planning','reporting')})
    return dict(version=1,region=region,province=province,rows=selected,source_version=source)
