"""Synthetic assistant data; never a real Gangnam policy effect fixture."""
import pandas as pd
from clicomap.planning.contracts import PlanningInputs


def spec():
    return dict(region='11680', region_name='서울특별시 강남구', start='2026-11-02', days=2,
        base_year=2023, target_group='전체 차량', target_share=100., restriction=50., compliance=80.,
        excluded=0., daily_start_hour=0, daily_end_hour=24, time_share=100.,
        source_note='합성 검사용 가정 · 실제 정책효과 아님', cost_fixed=1., cost_daily=.2,
        cost_source='추가 공공 집행비의 합성 견적', price_year=2024, health_mode='none', population=100000.,
        population_source='합성 인구 10만명', pm25_per_1000_tpy=1., assumptions_confirmed=True,
        question='서울 강남구에서 차량통행을 이틀 규제할 때 비용과 건강편익 알려줘')


def inputs():
    codes = ('11110', '11680')
    capss = pd.DataFrame([dict(sgg_code=code, year=2023, sector=sector,
        nox_tpy=365. if sector == '도로이동오염원' else 0.)
        for code in codes for sector in ['도로이동오염원', '에너지산업 연소', '제조업 연소', '생산공정']])
    edges = pd.DataFrame([dict(source_sgg=a, receptor_sgg=b, distance_km=10., bearing_deg=90., adjacent=False)
                          for a in codes for b in codes if a != b])
    return PlanningInputs(codes, {'response_model': 'synthetic_assistant_test'}, capss, edges)


def regions():
    return [dict(code='11680', name='서울특별시 강남구'), dict(code='11110', name='서울특별시 종로구'),
            dict(code='11140', name='서울특별시 중구'), dict(code='26110', name='부산광역시 중구'),
            dict(code='31140', name='울산광역시 남구'), dict(code='29155', name='광주광역시 남구')]
