"""Offline, source-preserving regional registry context; never infer absent targets."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import pandas as pd
from clicomap.pipeline.common import RegionMapper, boundaries

PAGES = dict(factory='15105482', general='15085886', national='15085874', urban='15085880', agro='15085878')


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(raw, output):
    geo = boundaries()
    mapper = RegionMapper(geo)
    sources = []
    for name, page in PAGES.items():
        path = raw / ('factories.zip' if name == 'factory' else name + '.csv')
        html = raw / (name + '.html')
        title = re.search(r'<title>(.*?)</title>', html.read_text(encoding='utf-8'), re.S).group(1).strip()
        match = re.search(r'"contentUrl"\s*:\s*"([^"]+)"', html.read_text(encoding='utf-8'))
        sources.append(dict(id=name, title=title, page_url=f'https://www.data.go.kr/data/{page}/fileData.do',
            download_url=match.group(1) if match else 'https://www.data.go.kr/cmm/cmm/fileDownload.do?atchFileId=FILE_000000007694518&fileDetailSn=1&insertDataPrcus=N',
            raw_path=str(path.relative_to(ROOT)).replace('\\', '/'), sha256=digest(path),
            metadata_path=str(html.relative_to(ROOT)).replace('\\', '/'), metadata_sha256=digest(html),
            as_of='2025-12-31' if name == 'factory' else '2026-06-30'))
    frozen = ROOT / 'data/policy_targets/2026-10-15/regional_context.json'
    if frozen.exists():
        expected = {r['id']: r for r in json.loads(frozen.read_text(encoding='utf-8'))['sources']}
        for row in sources:
            if row['sha256'] != expected[row['id']]['sha256'] or row['metadata_sha256'] != expected[row['id']]['metadata_sha256']:
                raise ValueError('Frozen policy target source changed; create a separately reviewed source version')
    with zipfile.ZipFile(raw / 'factories.zip') as z:
        names = [n for n in z.namelist() if n.endswith('20251231.csv')]
        if len(names) != 1:
            raise ValueError('Expected one pinned factory CSV')
        factories = pd.read_csv(z.open(names[0]), encoding='cp949', keep_default_na=False)
    if len(factories) != 220705 or factories['순번'].duplicated().any():
        raise ValueError('Pinned factory source row/key contract changed')
    prefixes = factories['공장주소'].str.split().map(lambda v: ' '.join(v[:3]))
    lookup = {v: mapper.resolve(v) for v in prefixes.unique()}
    factories['region'] = prefixes.map(lookup)
    factories['inside_complex'] = factories['단지명'].str.strip().ne('')
    complexes = []
    for kind in ('general', 'national', 'urban', 'agro'):
        frame = pd.read_csv(raw / (kind + '.csv'), encoding='cp949', keep_default_na=False)
        frame.columns = frame.columns.str.strip()
        frame['region'] = [mapper.resolve(a + ' ' + b) for a, b in zip(frame['시도'], frame['시군'])]
        frame['kind'] = kind
        complexes.append(frame)
    complexes = pd.concat(complexes, ignore_index=True)
    rows = []
    for code in sorted(geo.sgg_code.astype(str)):
        f, c = factories.loc[factories.region.eq(code)], complexes.loc[complexes.region.eq(code)]
        rows.append(dict(region=code, factory_records=int(len(f)), inside_complex_factory_records=int(f.inside_complex.sum()),
            complex_records_exact=int(len(c)), factory_as_of='2025-12-31', complex_as_of='2026-06-30',
            # A factory list excludes non-factory industry, has unresolved addresses,
            # and is not a historical census of CAPSS policy sources.
            absence_certified=False))
    quality = dict(factory_rows=len(factories), factory_duplicate_serials=int(factories['순번'].duplicated().sum()),
        factory_unmapped=int(factories.region.isna().sum()), factory_missing_addresses=int(factories['공장주소'].str.strip().eq('').sum()),
        factory_duplicate_descriptions=int(factories.duplicated(['회사명', '단지명', '생산품', '공장주소']).sum()),
        regions_with_factory_records=sum(r['factory_records'] > 0 for r in rows),
        complex_rows=len(complexes), complex_unmapped=int(complexes.region.isna().sum()),
        complex_suppressed_running=int(complexes['가동업체(개)'].astype(str).str.contains('X', case=False).sum()),
        complex_unparsed_running=int(pd.to_numeric(complexes['가동업체(개)'].astype(str).str.replace(',', ''), errors='coerce').isna().sum()),
        certified_absent_regions=0)
    result = dict(schema_version=1, retrieved_date='2026-10-15', sources=sources, quality=quality,
        scope='registry_context_not_complete_policy_target_census', regions=rows,
        absence_evidence=[],
        limitations=['등록공장과 산업단지 기록은 정책 대상·물질별 배출량과 일대일 대응하지 않음',
            '2025/2026년 자료를 2018~2023년 배출재고의 대상 부재 근거로 소급하지 않음',
            '주소 미연결·단지 밖 공장·비공개 X·상하위 단지 중복을 0으로 바꾸지 않음',
            '전국 대기배출시설 인허가 파일 서버는 2026-10-15 HTTP 403으로 확보하지 못함'])
    output.mkdir(parents=True, exist_ok=True)
    target = output / 'regional_context.json'
    target.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (output / 'manifest.json').write_text(json.dumps(dict(schema_version=1, sha256=digest(target))) + '\n', encoding='utf-8')
    from clicomap.planning.policy_readiness import assess_targets
    inventory_path = ROOT / 'clicomap/data/processed/capss_sector_yearly.parquet'
    inventory = pd.read_parquet(inventory_path)
    audit = []
    for kind in ('industrial_control', 'ev_transition', 'vehicle_restriction'):
        for pollutant in ('NOx', 'SOx', 'PM2.5', 'VOC', 'NH3'):
            for row in assess_targets(inventory, sorted(geo.sgg_code.astype(str)), 2023, kind, pollutant, result):
                audit.append(dict(region=row['region'], year=2023, policy_type=kind, pollutant=pollutant,
                    inventory_status=row['status'], target_presence=row['target_presence'],
                    missing_sectors=';'.join(row['missing_sectors'])))
    pd.DataFrame(audit).to_csv(output / 'readiness_audit.csv', index=False, encoding='utf-8')
    (output / 'audit_manifest.json').write_text(json.dumps(dict(capss_sha256=digest(inventory_path),
        audit_sha256=digest(output / 'readiness_audit.csv')), indent=2) + '\n', encoding='utf-8')
    print(json.dumps(quality, ensure_ascii=False))


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--raw', type=Path, default=ROOT / 'clicomap/data/raw/policy_targets_2026-10-15')
    p.add_argument('--output', type=Path, default=ROOT / 'data/policy_targets/2026-10-15')
    a = p.parse_args()
    build(a.raw, a.output)
