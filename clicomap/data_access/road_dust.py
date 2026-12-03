"""Read immutable collection facts without turning cleaning distance into traffic VKT."""
from hashlib import sha256
import json
from pathlib import Path
import re

from clicomap.planning.paved_road_reference import PavedRoadFactorsRequired

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = ROOT/'data/road_dust/2026-10-24'


def load_road_dust(path=BUNDLE):
    path=Path(path)
    audit=json.loads((path/'audit.json').read_text('utf-8'))
    if set(audit['outputs'])!={'records.json','source_manifest.json'}:
        raise ValueError('도로먼지 근거 구성 오류')
    for name,digest in audit['outputs'].items():
        if sha256((path/name).read_bytes()).hexdigest()!=digest:
            raise ValueError('도로먼지 근거 해시 불일치: '+name)
    records=json.loads((path/'records.json').read_text('utf-8'))
    manifest=json.loads((path/'source_manifest.json').read_text('utf-8'))
    for rows in (records['trips'],records['roads'],manifest['sources']):
        if len({r['id'] for r in rows})!=len(rows):
            raise ValueError('도로먼지 근거 ID 중복')
    versions=dict(audit['outputs'])
    for name in ('planning/road_dust.py','reporting/road_dust.py'):
        versions[name]=sha256((ROOT/'clicomap'/name).read_bytes()).hexdigest()
    return dict(records=records,manifest=manifest,versions=versions,audit=audit)


def assess_with_paved_reference(assess, fields, reference=None):
    try:
        return assess(fields),None
    except PavedRoadFactorsRequired:
        if reference is None:
            try:
                bundle=load_road_dust()
            except (OSError, ValueError) as error:
                raise ValueError('포장도로 AP-42 공개 계수를 확인할 수 없어 재비산 질량 계산을 보류합니다.') from error
            reference=dict(factors=bundle['records']['dry_paved_ef'], records_sha256=bundle['versions']['records.json'])
        elif (not isinstance(reference,dict) or type(reference.get('factors')) is not dict
              or not re.fullmatch(r'[0-9a-f]{64}',str(reference.get('records_sha256')))):
            raise ValueError('저장된 포장도로 계수와 자료 지문을 확인해 주세요.')
        return assess(fields,paved_factors=reference['factors']),reference
