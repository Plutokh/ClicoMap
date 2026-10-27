"""Review 2025 measurement summaries at their real marginal/aggregate grain."""
from pathlib import Path
import hashlib,json,math
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from scripts.research.collect_vehicle_activity import CatalogueParser
OUT=ROOT/'data/vehicle_activity/2026-10-25'
REGIONS=dict(zip(('ALL','SEOUL','BUSAN','DAEGU','INCHEON','GWANGJU','DAEJEON','ULSAN','SEJONG','GYEONGGI','GANGWON','CHUNGBUK','CHUNGNAM','JEONBUK','JEONNAM','GYEONGBUK','GYEONGNAM','JEJU'),
    ('전국','서울','부산','대구','인천','광주','대전','울산','세종','경기','강원','충북','충남','전북','전남','경북','경남','제주')))


def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def write(name,value):
    (OUT/name).write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n','utf-8',newline='\n')


def main():
    manifest=json.loads((OUT/'source_manifest.json').read_text('utf-8'))
    reused=json.loads((OUT/'reused_sources.json').read_text('utf-8'))
    for s in manifest['sources']+reused['sources']:
        p=ROOT/s['path']
        if sha(p)!=s['sha256'] or p.stat().st_size!=s['bytes']:raise ValueError('Source differs: '+s['id'])
    for s in [s for s in manifest['sources'] if s['id'].endswith('catalogue')]:
        text=(ROOT/s['path']).read_text('utf-8');c=CatalogueParser();c.feed(text)
        if (['2025','2025년'] not in c.options['year'] or '2025년부터 연간주행거리 없음' not in text or
            '2025년부터는 일평균 주행거리 측정치를 가공없이 제공' not in text):
            raise ValueError('2025 method/daily-only notice not verified')
    layouts=[next(s for s in reused['sources'] if s['id']=='reused_size_layout'),
             next(s for s in manifest['sources'] if s['id']=='fuel_layout')]
    for s in layouts:
        columns={n.attrib.get('dataField'):n.attrib.get('headerText') for n in ET.fromstring((ROOT/s['path']).read_text('utf-8').lstrip()).iter('DataGridColumn')}
        if any(columns.get(key)!=name for key,name in REGIONS.items()):raise ValueError('Regional schema labels differ')
    rows=[];profiles=[];unknown=[]
    for s in manifest['sources']:
        if 'observation_year' not in s:continue
        records=json.loads((ROOT/s['path']).read_text('utf-8'));seen=set();first=len(rows)
        if len(records)!=(25 if s['dimension']=='fuel' else 34):raise ValueError('Marginal table row count changed')
        for r in records:
            if r['YEAR']!='2025' or r['CAR_USE_NM']!=s['use'] or type(r['SEQ']) is not int:
                raise ValueError('Wrong year/use/row sequence')
            allowed=set(REGIONS)|{'YEAR','CAR_USE_NM','CAR_CLS_NM','FUEL_CLS_NM','CAR_PPSE_NM','CAR_DTL_CLS_NM','TYPE','SEQ'}
            if set(r)-allowed or 'ALL' not in r:raise ValueError('Unreviewed activity schema')
            vehicle=r['CAR_CLS_NM'];category=r.get('FUEL_CLS_NM','계') if s['dimension']=='fuel' else r.get('CAR_PPSE_NM','계')
            size='' if s['dimension']=='fuel' else r.get('CAR_DTL_CLS_NM','계')
            key=(vehicle,category,size)
            if key in seen:raise ValueError('Duplicate marginal identity')
            seen.add(key)
            for region,name in REGIONS.items():
                value=r.get(region)
                if value is not None and (type(value) not in (float,int) or not math.isfinite(value) or value<0):
                    raise ValueError('Unreviewed numeric activity')
                rows.append(dict(year=2025,region=region,region_name=name,use=s['use'],dimension=s['dimension'],vehicle_type=vehicle,
                    category=category,size=size,unit='km/vehicle/day',value=value,
                    aggregate_row=vehicle=='계' or category=='계' or s['dimension']=='type_size' and size=='계',
                    source_zero=value==0,source_value_present=region in r,source_id=s['id'],source_file=s['path'],source_row=r['SEQ'],source_sha256=s['sha256']))
        part=rows[first:]
        profiles.append(dict(source_id=s['id'],source_rows=len(records),derived_cells=len(part),zero_cells=sum(r['source_zero'] for r in part),
            missing_cells=sum(r['value'] is None for r in part),omitted_region_cells=sum(not r['source_value_present'] for r in part)))
    if len({(r['year'],r['region'],r['use'],r['dimension'],r['vehicle_type'],r['category'],r['size']) for r in rows})!=len(rows):
        raise ValueError('Duplicate matrix key')
    write('reviewed_activity.json',dict(version=1,rows=rows))
    audit=dict(version=1,source_manifest_sha256=sha(OUT/'source_manifest.json'),reused_sources_sha256=sha(OUT/'reused_sources.json'),
        builder_sha256=sha(Path(__file__)),output_sha256=sha(OUT/'reviewed_activity.json'),rows=len(rows),profiles=profiles,
        provinces=17,regions_including_national=18,method='2025_published_measurement_summary',
        pre2025_method='weighted_survey_estimate',method_break_year=2025,annual_total_available=False,
        joint_age_fuel_size_vkt_available=False,district_road_vkt_observed=False,sample_counts_available=False,
        zero_interpretation='Source zero retained; cannot distinguish absent fleet vs absent sample. Not an applicable positive proxy.',
        aggregate_interpretation='계 rows overlap detail rows. Means cannot be summed; sample counts/weights not published here.',
        application='Optional province-category proxy only with explicit acknowledgement; never splice growth with pre2025 estimates.')
    write('audit.json',audit)
    print(json.dumps({k:v for k,v in audit.items() if k in ('rows','profiles','method','method_break_year','annual_total_available')},ensure_ascii=False))


if __name__=='__main__':main()
