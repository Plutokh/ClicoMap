"""A dated utility rate for screening household fuel expense under known conditions."""
from decimal import Decimal


EFFECTIVE_DATE = '2026-11-01'
DISTRICTS = {'11680', '11710', '11740'}  # 코원 공급권역에 속하는 강남·송파·강동
RATE_KRW_PER_MJ = Decimal('22.5268')
HEAT_MJ_PER_NM3 = (Decimal('41.0'), Decimal('44.4'))
RATE_PER_NM3 = tuple(RATE_KRW_PER_MJ*heat for heat in HEAT_MJ_PER_NM3)
SOURCES = (
    ('코원에너지서비스 서울 주택용 난방 요금표', 'https://www.skens.com/koone/rate/guide.do'),
    ('코원에너지서비스 공급권역', 'https://www.skens.com/koone/content/view.do?cate=company&m1=intro&m2=supplystate'),
    ('한국가스공사 도시가스 열량제도', 'https://www.kogas.or.kr/site/koGas/1040500000000'),
)
BASIS = ('2026-11-01 공시단가 22.5268원/MJ 고정 가정 · 공급열량 41.0~44.4MJ/Nm³ · '
         '모형 가스량을 표준 부피로 환산한 경우 · 기본료·부가세·복지할인 제외')


def available(request):
    return (request['gas_price_krw_m3'] is None and request['region'] in DISTRICTS
            and request['start'] >= EFFECTIVE_DATE)


def cost_range(volume):
    return sorted(float(Decimal(str(volume))*rate) for rate in RATE_PER_NM3)
