"""Build a concentration comparison for the archived paired CAMx experiment."""

# Jeong et al. (2026), section 3.2, reports the national BASE area mean.
# The regional exposure archive contains contrasts and no absolute values.
EVIDENCE_ID = 'jeong2026_annual_bundle_with_korea_health_transfer_v1'
SOURCE_URL = 'https://doi.org/10.5572/KOSAE.2026.42.2.306'
NATIONAL_BASE_AREA_UG_M3 = 19.3


def published_pair(evidence, region_id, *, population_weighted=False):
    chemistry = evidence['chemistry']
    if (evidence['id'] != EVIDENCE_ID or chemistry['doi'] != '10.5572/KOSAE.2026.42.2.306'
            or chemistry['inventory_year'] != 2019 or chemistry['meteorology_year'] != 2022
            or chemistry['period_kind'] != 'annual_mean'):
        raise ValueError('이 자료에는 검토한 CAMx 시나리오 비교를 적용할 수 없습니다.')
    if region_id == 'ALL':
        label = '전국'
        delta = chemistry['national_pwc_delta_ug_m3' if population_weighted else 'national_area_delta_ug_m3']
    else:
        region = next(row for row in evidence['regions'] if row['id'] == region_id)
        label = region['name']
        delta = region['delta_pm25_pwc_ug_m3' if population_weighted else 'delta_pm25_area_ug_m3']
    if region_id == 'ALL' and not population_weighted:
        baseline = NATIONAL_BASE_AREA_UG_M3
        return label, baseline, round(baseline + delta, 1), delta, True
    return label, 0., delta, delta, False
