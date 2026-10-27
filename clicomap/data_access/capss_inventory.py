"""Current inventory admission; original workbooks and saved plans stay immutable."""
from hashlib import sha256
import json
from pathlib import Path

import pandas as pd
from clicomap.planning.capss_inventory import (
    YEAR,BAD_WORKBOOK_SHA256,COLUMNS,KEYS,COUNTS,ROW_COLUMNS,NOTICE,MISSING,canonical_bytes,row_identity)

BUNDLE_SHA256 = '880c3c65e27b867ddb69eb79dc7521c09d8b7f1afd8e70c9c8b12e16a9a4fead'
VERSION = 'capss_2020_official_reported_subtotals_v1'


def read_bundle(revision):
    if revision is None or revision[1] is None:
        return None
    payload = Path(revision[0]).read_bytes()
    if sha256(payload).hexdigest() != BUNDLE_SHA256:
        raise ValueError('2020년 CAPSS 교정 자료의 검수 지문이 다릅니다. 원문과 판본을 다시 확인하세요.')
    doc = json.loads(payload)
    if doc['version'] != VERSION or doc['year'] != YEAR or doc['unit'] != 't/year':
        raise ValueError('2020년 CAPSS 교정 자료 계약이 다릅니다.')
    return doc


def version(revision):
    doc = read_bundle(revision)
    if doc is None:
        return {'status': 'correction_unavailable_known_bad_source_quarantined'}
    return {'status': 'reported_subtotals', 'version': VERSION, 'bundle_sha256': BUNDLE_SHA256,
            'workbook_sha256': doc['source']['sha256'], 'source_url': doc['source']['url'],
            'unit': doc['unit'], 'scope': doc['scope'], 'year': YEAR,
            'physical_inventory_complete': False, 'missing_causes_confirmed': False}


def read_inventory(legacy_revision, correction_revision=None, *, region=None):
    legacy = pd.read_parquet(legacy_revision[0]) if legacy_revision[1] is not None else None
    doc = read_bundle(correction_revision)
    quarantined = False
    if legacy is not None and {'year', 'source_sha256'} <= set(legacy):
        bad = legacy.year.eq(YEAR) & legacy.source_sha256.eq(BAD_WORKBOOK_SHA256)
        quarantined = bool(bad.any())
        if quarantined:
            legacy = legacy.loc[~bad].copy()
    if doc is None:
        result = legacy
        if result is not None and quarantined:
            result.attrs['capss_2020'] = {'status': 'quarantined', 'notice': MISSING}
    else:
        corrected = pd.DataFrame(doc['rows'])
        corrected['source_file'] = doc['source']['path']
        corrected['source_sha256'] = doc['source']['sha256']
        corrected['source'] = 'CAPSS official detailed workbook; reported subtotals'
        corrected['quality_flag'] = 'reported_inventory_subtotal'
        corrected['is_interpolated'] = False
        corrected['is_aggregated'] = True
        corrected['review_role'] = 'reported_subtotals_from_official_detail'
        result = corrected if legacy is None else pd.concat([legacy.loc[legacy.year.ne(YEAR)], corrected], ignore_index=True)
        result.attrs['capss_2020'] = {'status': 'reported_subtotals', 'notice': NOTICE, **version(correction_revision)}
    if result is not None and region is not None:
        result = result.loc[result.sgg_code.eq(str(region))].copy()
    if result is not None and doc is not None:
        result.attrs['capss_2020']['rows_sha256'] = row_identity(result.loc[result.year.eq(YEAR)])
    return result
