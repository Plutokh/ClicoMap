from streamlit.testing.v1 import AppTest


def test_road_observation_conditions_calculation_download_and_stale():
    app=AppTest.from_string('''
import pandas as pd
from clicomap.dashboard.vehicle_cohorts import render
geo=pd.DataFrame({'sgg_code':['26110','27110','11110'],'sido_name':['부산광역시','대구광역시','서울특별시'],'sgg_short_name':['중구','중구','종로구']})
render({'fields':{'region':'26110','start':'2026-11-02','days':2},'text':'부산 차량 규제 질문'},geo)
''',default_timeout=30).run()
    app.radio(key='vc_activity_mode').set_value('도로 관측자료로 조건부 환산').run()
    assert not app.exception
    app.selectbox(key='vcr_volume').set_value('BS-14-14').run()
    app.selectbox(key='vcr_category').set_value('passenger').run()
    app.number_input(key='vcr_distance').set_value(1.5)
    app.number_input(key='vcr_fraction').set_value(20.)
    app.text_area(key='vcr_note').set_value('가정: 다른 지점·기간의 속도 대표성, 차량군 배분, 반복과 평가 시기 전용')
    app.checkbox(key='vcr_confirmed').check()
    app.text_input(key='vc_model').set_value('2010-01')
    app.number_input(key='vc_policy_total').set_value(60.)
    app.number_input(key='vc_temperature').set_value(15.)
    app.number_input(key='vc_pol_speed1').set_value(40.)
    app.number_input(key='vc_pol_share').set_value(100.)
    app.text_input(key='vc_device_note').set_value('추가 장치 없음 가정')
    app.text_area(key='vc_note').set_value('조건부 시험: 정책 VKT·속도와 제작연월 가정')
    app.checkbox(key='vc_confirmed').check()
    next(b for b in app.button if b.label=='차량군 주행·배출계수로 계산').click().run()
    assert not app.exception and not app.error
    record=app.session_state['vc_record']
    assert round(record['result']['cohorts'][0]['reference_total_vkt_km'],5)==84.6
    assert record['result']['cohorts'][0]['road_observation_provenance']['fleet_vkt_observed'] is False
    assert record['versions']['regional_roads']['bundle']=='regional_roads_2026-10-22'
    assert {'vc_html','vc_csv','vc_json'} <= {b.key for b in app.get('download_button')}
    app.number_input(key='vcr_distance').set_value(2.).run()
    assert 'vc_html' not in {b.key for b in app.get('download_button')}
    app.selectbox(key='vc_region').set_value('27110').run()
    assert not app.exception and app.selectbox(key='vcr_site').value=='신천대로'
    app.selectbox(key='vc_region').set_value('11110').run()
    assert not app.exception and any('확보 범위' in w.value for w in app.warning)
