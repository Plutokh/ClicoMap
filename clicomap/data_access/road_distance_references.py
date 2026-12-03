"""Published screening inputs with their original measurement boundaries."""

from statistics import mean

from .sector_public_reference import load_road_operations


DISTANCE_SOURCE = {
    'title': '서울연구원 도로청소 개선방안 43쪽 표 2-23 · 환경공단 매뉴얼 작업거리',
    'url': 'https://www.codil.or.kr/filebank/original/RK/OTKCRK190797/OTKCRK190797.pdf?stream=T',
}
DISTANCE_KM = (30,40)


def effect_reference():
    from clicomap.planning.sector_public_reference import ROAD_DUST_TONNES, ROAD_INVENTORY, ROAD_PM10_FRACTION

    activity = load_road_operations()['annual_activity']
    annual_kg = ROAD_DUST_TONNES*1_000*ROAD_PM10_FRACTION
    annual_km = mean(activity['cleaning_km_by_vehicle'].values())
    return dict(value=annual_kg/annual_km, annual_kg=annual_kg, annual_km=annual_km, sources=[
        {'title':'KIST 미세먼지 인사이트 13쪽 · 신규 분진흡입장비 보급 산정계수','url':ROAD_INVENTORY},
        {'title':'대전도시공사 분진흡입차 7대 작업거리 · 2019-08~2020-07','url':activity['url']},
    ])


def cost_reference():
    rental = load_road_operations()['rental']
    return dict(value=rental['contract_krw']/rental['contract_workdays'], contract=rental['contract_krw'],
                days=rental['contract_workdays'], sources=[
        {'title':'울산항만공사 2026년 분진흡입차 계약 금액','url':rental['contract_url']},
        {'title':'나라장터 과업지시서 · 계약 작업일수','url':rental['spec_url']},
    ])
