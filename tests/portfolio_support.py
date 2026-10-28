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
