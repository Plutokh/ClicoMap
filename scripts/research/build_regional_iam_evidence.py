"""Reproduce a bounded annual chemistry/health evidence pack from saved sources.

Figure 6 numbers are transcribed labels, never inferred from pixel heights.
The 2019--2022 policy bundle is indivisible: it is not a marginal response matrix.
"""
from hashlib import sha256
from html import unescape
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
DEST = ROOT / 'data/regional_iam/2026-10-30'
REGIONS = {
    'SMA': ('수도권', ['서울', '인천', '경기'], ['11', '28', '41'], -1.8, -2.0),
    'KW': ('강원권', ['강원'], ['42', '51'], -1.0, -1.2),
    'CC': ('충청권', ['대전', '세종', '충북', '충남'], ['30', '36', '43', '44'], -2.1, -2.3),
    'HN': ('호남권', ['광주', '전북', '전남'], ['29', '45', '46', '52'], -1.5, -1.8),
    'YN': ('영남권', ['부산', '대구', '울산', '경북', '경남'], ['26', '27', '31', '47', '48'], -1.6, -1.8),
}


def build():
    manifest = json.loads((DEST/'source_manifest.json').read_text(encoding='utf-8'))
    for source in manifest:
        if sha256((DEST/source['file']).read_bytes()).hexdigest() != source['sha256']:
            raise ValueError('Evidence file changed: ' + source['id'])
    raw = (DEST/'jeong2026.html').read_bytes().decode('utf-8', errors='replace')
    table = next(t for t in re.findall(r'<table\b.*?</table>', raw, re.S) if 'Number of sites' in t)
    performance = []
    for row in re.findall(r'<tr\b.*?</tr>', table, re.S):
        cells = [unescape(re.sub('<[^>]+>', '', v)).strip() for v in re.findall(r'<td\b[^>]*>(.*?)</td>', row, re.S)]
        if len(cells) != 9:
            continue
        performance.append(dict(region=cells[0], sites=int(cells[1]), **dict(zip(
            ['observed_ug_m3', 'modeled_ug_m3', 'mean_bias', 'rmse', 'nmb_pct', 'nme_pct', 'r'], map(float, cells[2:])))))
    if len(performance) != 6 or sum(r['sites'] for r in performance[:-1]) != 462:
        raise ValueError('Published Table 1 changed or incomplete')
    old = json.loads((ROOT/'data/korea_impact/catalog.json').read_text(encoding='utf-8'))
    stroke = next(r for r in old['epidemiology']['rows'] if r['endpoint'] == 'stroke')
    regional = []
    for code, (name, provinces, prefixes, concentration, pwc) in REGIONS.items():
        populations = [p for p in old['population']['provincial'] if p['year'] == 2024 and p['region'] in provinces]
        if len(populations) != len(provinces):
            raise ValueError('Missing demographic region')
        regional.append(dict(id=code, name=name, provinces=provinces, sgg_prefixes=prefixes,
            delta_pm25_area_ug_m3=concentration, delta_pm25_pwc_ug_m3=pwc,
            population_65_plus=sum(p['population'] for p in populations), population_components=populations))
    return dict(schema=1, id='jeong2026_annual_bundle_with_korea_health_transfer_v1',
        title='2019–2022 국내 배출 저감 묶음 · 2022 기상 연간 사례',
        chemistry=dict(source='jeong2026', doi='10.5572/KOSAE.2026.42.2.306',
            model='CAMx 7.1 / SAPRC07 / CF 2-mode / BFM + PSAT', grid_km=9,
            inventory_year=2019, meteorology_year=2022, period_kind='annual_mean',
            boundary='shared_2022_upper_domain_with_observation_adjusted_foreign_emissions',
            application='published_joint_policy_only_no_scaling_no_single_precursor_decomposition',
            source_location='Section 2.2; Table 1; Figure 6 (printed labels)',
            emission_reduction_tonnes={'NOx':409871, 'SOx':143054, 'NH3':32114, 'VOC':313578, 'primary_PM2.5':28750},
            national_area_delta_ug_m3=-1.6, national_pwc_delta_ug_m3=-1.9,
            nitrate_share_pct=50, sna_share_pct=82,
            rounding_ug_m3=.1, raw_ctm_pairs_available=False,
            observation_evaluation='published_aggregate_metrics_not_independently_reproduced',
            policy_causal_validation=False),
        regions=regional, published_performance=performance,
        health=dict(endpoint='stroke', icd10='I60-I69', age_min=65, age_max=130,
            rr_per_10_ug_m3=dict(central=stroke['hr'], low=stroke['lower'], high=stroke['upper']),
            baseline_per_100000_year=old['baseline']['per_100000_year'], demographic_year=2024,
            baseline_geography='national_rate_transferred_to_regions', population_kind='rounded_provincial_projection',
            exposure='all_age_population_weighted_delta_transferred_to_age65_plus',
            time_assumption='sustained_annual_steady_state_no_lag',
            status='conditional_health_transfer_not_observed_policy_outcomes'),
        valuation=dict(price_year=2024, **{key:old['valuation'][key]*old['cpi']['values']['2024']/old['cpi']['values']['2015']
                       for key in ('central','lower','upper')}, unit='million_KRW_per_statistical_death',
                       status='older_VSL_benefit_transfer_CPI_only_not_official_default'),
        sources=manifest, reused_sources=[s for s in old['sources'] if s['id'] in ('oh2025','aged2024','aged2025','shin2017','cpi2024')],
        reused_catalog=dict(path='data/korea_impact/catalog.json',sha256=sha256((ROOT/'data/korea_impact/catalog.json').read_bytes()).hexdigest()),
        limitations=[
            '농도는 공개 CAMx 모사 결과이며 실측 정책효과가 아닙니다. 2019–2022 전체 국내 정책 묶음에 한정합니다.',
            '비용·한계반응·추가 감축 실험이 없어 예산 비례 환산, 개별 정책 분리, 정책 조합 최적화에는 이 사례를 사용하지 않습니다.',
            '2022 기상 하의 노출 변화가 2024 인구에서도 1년 이상 지속된다는 조건부 이전 계산입니다. 실제 2022 사망 감소를 추정한 것이 아닙니다.',
            '전 연령 인구가중 노출을 65세 이상 노출에 대용하고, 전국 사망률을 권역에 이전합니다. 인구는 천 명 단위로 반올림된 추계입니다.',
            '65세 이상 뇌혈관질환 사망만 계산합니다. 다른 사망원인·질환·수명 증가·실내 노출·O3/NO2 건강영향은 포함되지 않습니다.',
            '편익은 통계적 사망위험 변화의 화폐 환산입니다. 실제 지급액·재정 절감·사회적 순편익·B/C가 아닙니다.',
            '지역 합계는 제주를 제외한 16개 시도의 5개 권역입니다. 전국 대표 PWC나 인구를 중복 합산하지 않습니다.',
            '원문 2.2절과 3.3절의 일부 감축률 표기, 수도권 자체 기여의 본문·그림 수치가 다릅니다. 비율/자체기여 환산은 제외하고 총 감축량과 Figure 6 전체 노출변화만 사용합니다.',
            '연구의 462개 측정소 비교는 원 연구 보고값입니다. 원시 모사·관측 쌍이 없어 자체 재검증이나 정책 인과효과 검증으로 표시하지 않습니다.',
        ])


if __name__ == '__main__':
    result = build()
    (DEST/'evidence.json').write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print('5 regions, 5 co-emissions, 6 published performance rows; source hashes checked')
