"""Select source records and disclose assumptions before road-to-cohort transfer."""
import streamlit as st

from clicomap.data_access.regional_roads import load_regional_roads, for_region, categories, UNIT_LABELS
from clicomap.data_access.policy_research import load_research, attach_lengths, link_candidates


def render(region, profile):
    try:
        volumes,speeds,versions=load_regional_roads()
        research=load_research()
        speeds=attach_lengths(speeds,research)
        versions={**versions,'road_connections':research['versions']}
    except (OSError,ValueError,KeyError) as exc:
        st.error('지역 도로 관측자료를 확인할 수 없습니다: '+str(exc))
        return None,{}
    volumes,speeds=for_region(volumes,region),for_region(speeds,region)
    if not volumes or not speeds:
        st.warning('이 경로는 부산·대구·인천의 확보 범위만 지원합니다. 해당 지역의 도로 관측자료가 없으면 직접 입력 또는 시도 평균 대용을 선택하세요.')
        return None,versions
    st.info('관측 통과대수는 고유 차량 대수나 차량군 주행거리가 아닙니다. 대표 구간거리·연료/연식/규모 배분·반복 및 도로 평균속도의 차량군 전용은 별도 가정입니다.')
    st.caption('지점과 속도 가로축의 방향·공간·시간을 자동 매칭하지 않습니다. 다른 시군구/시기 적용과 승용차·택시 표본의 대표성을 직접 확인하세요.')
    sources=list(dict.fromkeys(r['source_file'] for r in volumes))
    source=st.selectbox('교통량 원문',sources,key='vcr_volume_source')
    group=[r for r in volumes if r['source_file']==source]
    site=st.selectbox('교통량 지점',list(dict.fromkeys(r['location'] for r in group)),key='vcr_site')
    group=[r for r in group if r['location']==site]
    direction=st.selectbox('교통량 방향·차로',list(dict.fromkeys(r['direction'] for r in group)),key='vcr_vdirection')
    group=[r for r in group if r['direction']==direction]
    labels={r['id']:r['window']+' · 원문 행 '+str(r['source_row'])+
            (' · 조사시간 미확인' if r.get('observation_status')=='outside_or_unverified_survey_hours' else '') for r in group}
    vid=st.selectbox('교통량 관측 시간구간',list(labels),format_func=labels.get,key='vcr_volume')
    volume=next(r for r in group if r['id']==vid)
    cats=categories(volume,profile[0])
    category=st.selectbox('배분할 원문 차종',list(cats),format_func=cats.get,key='vcr_category')
    st.write(f"원문 통과량: {volume[category]:g} · {UNIT_LABELS[volume['unit']]} · {volume['period']}")
    if volume.get('observation_status')=='outside_or_unverified_survey_hours':
        st.warning('선택한 시간은 조사시간 밖이거나 미확인입니다. 원문 0이 있어도 계산에 사용할 수 없습니다.')
    allowed=('passenger','general_vehicle') if profile[0].startswith('passenger_small') else ('bus','general_vehicle')
    speeds=[r for r in speeds if r['speed_vehicle_scope'] in allowed]
    scopes=list(dict.fromkeys(r['speed_vehicle_scope'] for r in speeds))
    scope=st.selectbox('속도 자료의 차량 구분',scopes,format_func={'passenger':'승용차 집계','bus':'버스 집계','general_vehicle':'일반차량 집계 · 차량군 전용 가정 필요'}.get,key='vcr_scope')
    speeds=[r for r in speeds if r['speed_vehicle_scope']==scope]
    speed_site=st.selectbox('속도 관측 가로·구간',list(dict.fromkeys(r['location'] for r in speeds)),key='vcr_speed_site')
    group=[r for r in speeds if r['location']==speed_site]
    sdirection=st.selectbox('속도 방향',list(dict.fromkeys(r['direction'] for r in group)),key='vcr_sdirection')
    group=[r for r in group if r['direction']==sdirection]
    labels={r['id']:r['window'] for r in group}
    sid=st.selectbox('속도 관측 시간구간',list(labels),format_func=labels.get,key='vcr_speed')
    speed=next(r for r in group if r['id']==sid)
    value=speed['speed_kmh']
    st.write(f"원문 도로 속도: {value if value is not None else '미확인'} km/h · {speed['period']}")
    st.caption(speed['method']+' · 차량군별 VKT 가중 분포 미확보. 단일 속도 구간으로 적용하는 근사입니다.')
    if value is None or not 5<=value<=120 or speed.get('quality_note'):
        st.warning('미확인·0·미지원 범위 또는 불명확한 속도는 계산에 사용할 수 없습니다.')
    if speed.get('source_length_km') is not None:
        st.caption(f"속도 조사 가로축 전체 길이 {speed['source_length_km']:g} km는 교통량 지점의 대표 구간거리로 자동 사용하지 않습니다.")
        if speed.get('road_length_reference'):
            r=speed['road_length_reference']
            st.caption(f"거리 원문: {r['start']} → {r['end']} · {r['source_file']} PDF {r['source_page']}쪽. 가로명·시종점 대조이며 도로 위상 매칭은 미검증입니다.")
    candidates=[r for r in link_candidates(volume,research) if r['direction_candidate']]
    distance_reference=None
    if candidates:
        mode=st.radio('대표 거리 근거',['직접 입력','공식 도로 링크의 공간 후보'],key='vcr_distance_basis',horizontal=True)
        if mode=='공식 도로 링크의 공간 후보':
            labels={r['id']:f"{r['road_name']} · 링크 {r['link_id']} · {r['length_km']:g} km" for r in candidates}
            cid=st.selectbox('공식 도로 링크 후보',list(labels),format_func=labels.get,key='vcr_link')
            distance_reference=next(r for r in candidates if r['id']==cid)
            st.warning('공식 길이·형상을 확보한 공간 후보입니다. 2024년 검지기-링크 공식 대응은 미확인입니다. 선택한 속도는 별도 가로축의 대용이며 현재 지도 속도는 계산에 사용하지 않습니다.')
            accepted=st.checkbox('2024~2026 도로 형상이 같고 선택한 관측 차로의 교통량이 링크 전 구간에서 일정하다고 가정합니다.',key='vcr_link_confirmed')
            distance_reference={**distance_reference,'spatial_transfer_confirmed':accepted}
    a,b=st.columns(2)
    if distance_reference:
        distance=distance_reference['length_km']
        a.metric('공식 링크 길이 (km)',f'{distance:g}')
    else:
        distance=a.number_input('통과대수에 적용할 대표 구간거리 (km)',min_value=.001,max_value=1000.,value=None,key='vcr_distance')
    fraction=b.number_input('이 연료·제작연월·규모 차량군의 배분 비중 (%)',0.,100.,value=None,key='vcr_fraction')
    note=st.text_area('지점·방향·시간·차량군과 평가 시기로의 전용 근거 또는 가정',key='vcr_note',max_chars=1500)
    confirmed=st.checkbox('원문 관측과 VKT 환산·속도 전용을 구분하고, 선택한 관측 시간구간을 평가일마다 1회 반복하는 가정을 확인했습니다.',key='vcr_confirmed')
    return dict(volume=volume,speed=speed,category=category,distance_km=distance,
                distance_reference=distance_reference,
                fleet_fraction=fraction/100 if fraction is not None else None,
                transfer_note=note,confirmed=confirmed,status='conditional_road_transfer'),versions
