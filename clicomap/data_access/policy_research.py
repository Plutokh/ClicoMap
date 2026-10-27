"""Load reviewed indexes without treating research references as executable effects."""
import csv
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
BUNDLE=ROOT/'data/road_policy_expansion/2026-10-22'


def load_research(path=BUNDLE):
    path=Path(path)
    audit=json.loads((path/'audit.json').read_text(encoding='utf-8'))
    names=('source_manifest.json','road_segments.csv','speed_segment_matches.csv',
           'vds_link_candidates.json','fleet_marginals.csv','policy_catalog.json')
    for name in names:
        if sha256((path/name).read_bytes()).hexdigest()!=audit['outputs'][name]:
            raise ValueError('정책·도로 연결 근거 해시가 변경됐습니다: '+name)
    def rows(name):
        return list(csv.DictReader((path/name).open(encoding='utf-8',newline='')))
    segments=rows('road_segments.csv')
    manifest=json.loads((path/'source_manifest.json').read_text(encoding='utf-8'))
    sources={r['name']:r for r in manifest['sources']}
    for row in segments:
        row['length_km']=float(row['length_km'])
        row['source_sha256']=sources[row['source_file']]['sha256']
        row['source_url']=sources[row['source_file']]['source_page']
    return dict(segments=segments,matches=rows('speed_segment_matches.csv'),
                candidates=json.loads((path/'vds_link_candidates.json').read_text(encoding='utf-8')),
                fleet=rows('fleet_marginals.csv'),
                catalog=json.loads((path/'policy_catalog.json').read_text(encoding='utf-8')),
                audit=audit,versions={name:audit['outputs'][name] for name in names})


def attach_lengths(speeds, research):
    """Only unique source-label matches enrich a speed record; never infer point VKT."""
    out=deepcopy(speeds)
    lookup={r['speed_id']:r for r in research['matches']}
    segments={r['id']:r for r in research['segments']}
    for row in out:
        match=lookup.get(row['id'],{})
        if match.get('status')=='source_labels_match':
            segment=deepcopy(segments[match['segment_id']])
            row['source_length_km']=segment['length_km']
            row['road_length_reference']=segment
    return out


def link_candidates(volume, research):
    return [deepcopy(r) for r in research['candidates']
            if volume['id'].startswith(r['volume_prefix']) and volume['region_code']==r['region_code']]
