"""Inventory factors for MGO/MDO medium-speed auxiliary diesels on C3 vessels."""

SOURCE = {
    'title': 'US EPA · Port Emissions Inventory Guidance (EPA-420-B-22-011, 2022)',
    'url': 'https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=P1014J1S.TXT',
    'locator': '§3.5.1–3.5.3, §3.5.7 · 표 3.5–3.6, 식 3.3·3.5',
}
SULFUR_CAP = {
    'id': 'kr_eca_distillate_2022_cap',
    'percent': 0.1,
    'scope': '2022년 이후 국내 지정 배출규제해역의 기준 적합 연료를 사용하는 경우',
    'sources': [
        {'title': '국가법령정보센터 · 해양환경관리법 시행령 제42조',
         'url': 'https://law.go.kr/lsLinkCommonInfo.do?chrClsCd=010202&lspttninfSeq=65950',
         'locator': '제42조제1호 · 배출규제해역 연료유 황함유량'},
        {'title': '해양수산부 · 부산항 등 5개 항만, 황산화물 배출규제해역으로 지정',
         'url': 'https://www.mof.go.kr/doc/ko/selectDoc.do?bbsSeq=10&docSeq=35176&menuSeq=971',
         'locator': '2022년 1월 1일부터 지정 해역 내 항해 선박까지 적용 확대 및 정화장치 예외'},
    ],
}
NOX_BY_TIER = {'I': 12.2, 'II': 10.5, 'III': 2.6}
CO_G_PER_SHAFT_KWH = 1.1
HC_G_PER_SHAFT_KWH = 0.4
VOC_HC_RATIO = 1.053
FUEL_G_PER_SHAFT_KWH = 217
PM10_BASE = 0.1545
SULFUR_TO_SULFATE = 0.02247
SULFATE_MASS_RATIO = 7
PM25_PM10_SHARE = 0.92
SULFUR_TO_SO2 = 0.97753
SO2_MASS_RATIO = 2


def assess(tier, efficiency_pct, sulfur_pct, electric_kwh, *, user_nox=None, include_co_voc=False):
    """Return ship-side mass from a selected inventory profile and supplied operating inputs."""
    eta = efficiency_pct / 100
    shaft = electric_kwh / eta
    nox = NOX_BY_TIER[tier]
    factors = {}
    if user_nox is None:
        factors['NOx'] = nox
    if sulfur_pct is not None:
        sulfur_g = FUEL_G_PER_SHAFT_KWH * sulfur_pct / 100
        pm10 = PM10_BASE + sulfur_g * SULFUR_TO_SULFATE * SULFATE_MASS_RATIO
        factors.update({'PM10': pm10, 'PM2.5': pm10 * PM25_PM10_SHARE,
                        'SO₂': sulfur_g * SULFUR_TO_SO2 * SO2_MASS_RATIO})
    source = dict(SOURCE)
    if include_co_voc:
        factors.update(CO=CO_G_PER_SHAFT_KWH, VOC=HC_G_PER_SHAFT_KWH * VOC_HC_RATIO)
        source['locator'] += ' · §3.5.4 표 3.8 (Auxiliary MSD)'
    rows = [dict(pollutant=species, factor_g_shaft_kwh=factor,
                 onsite_kg=shaft * factor / 1000)
            for species, factor in factors.items()]
    return dict(source=source, engine='C3 선박 · 중속 보조디젤 · MGO/MDO',
                tier=tier, nox_g_shaft_kwh=nox, efficiency_pct=efficiency_pct,
                sulfur_pct=sulfur_pct, shaft_kwh=shaft, rows=rows)
