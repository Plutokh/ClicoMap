"""Public reviewed facts for model integration; observations stay synthetic."""
from clicomap.data_access.policy_portfolio import load_portfolio


def resources():
    from clicomap.data_access.seasonal_activity import load_seasonal_activity
    return dict(portfolio=load_portfolio(),seasonal=load_seasonal_activity(),regions=[dict(code='11680',name='서울특별시 강남구'),dict(code='31140',name='울산광역시 남구')])


def request(**updates):
    r=dict(question='예산 내 실행 대수와 단일·복합 정책 비교',region='11680',region_name='서울특별시 강남구',
        start='2026-10-28',years=3,budget_krw=100_000_000,goal='NOx',mode='max_reduction',minimum_tonnes={},
        allow_mix=True,bus_capacity=3,boiler_capacity=60,daily_km=None,speed_kmh=None,vehicle_month=None,
        annual_gas_m3=None,reference_efficiency=None,lead_days=30,confirmed=True,budget_scope='public_support_reserve')
    return r|updates


ADVANCE_OPENING = ('충남 당진시 2026년 1월부터 4월까지 보관 예측으로 PM2.5 35µg/m³ 초과일 대응. '
           '차량 운행제한 일당 2천만원, 도로 살수 일당 800만원. 도로 살수 발동 기준 55µg/m³ 이상. '
           '차량 운행제한은 평일에만, 도로 살수는 주말에만 시행해줘. 같은 날 여러 조치 시행, 차량 운행제한 우선. '
           '예산 5억원, 최신 관측 유지. 분할 지급: 2026-01-01 2억원, 2026-03-01 3억원. 예측 상한 기준. '
           '차량 운행제한은 이틀 전 관측까지, 도로 살수는 전날 관측까지 써서 비교해줘. '
           '차량 운행제한 이틀 전 확정, 예약금 1천만원, 취소 시 500만원 환급. '
           '도로 살수 전날 확정, 예약금 400만원, 취소 시 200만원 환급. '
           '시행일에 전날 관측 예보로 재확인하고 기준 미달이면 취소.')
