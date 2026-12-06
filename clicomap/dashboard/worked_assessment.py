"""Render worked estimates with the same precision as the calculation record."""

import streamlit as st

from clicomap.reporting.shore_cost_boundary import format_value


def _shuttle_chart(rows):
    import altair as alt

    base=alt.Chart(alt.Data(values=rows)).encode(
        x=alt.X('월:O',title=None,axis=alt.Axis(labelAngle=0)),color=alt.Color('대안:N',title=None))
    boarding=base.mark_line(point=True).encode(y=alt.Y('예상 탑승(인통행):Q',title='예상 탑승 (인통행)'),
        tooltip=['월:O','대안:N','예상 탑승(인통행):Q'])
    emissions=base.mark_line(strokeDash=[5,3]).encode(y=alt.Y('직접 배기관 순감축(kg):Q',title='직접 배기관 순감축 (kg)'),
        tooltip=['월:O','대안:N','직접 배기관 순감축(kg):Q'])
    chart=(boarding+emissions).resolve_scale(y='independent').properties(height=195)
    st.altair_chart(chart,width='stretch')
    st.caption('실선은 탑승, 점선은 직접 배기관 순감축입니다.')


def _classroom_chart(paths, unit):
    import altair as alt

    from clicomap.planning.classroom_ventilation import ARMS

    rows=[{'경과 시간':point['time'],'농도':point['level'],'운전안':ARMS[arm]}
          for arm,path in paths.items() for point in path['curve']]
    chart=alt.Chart(alt.Data(values=rows)).mark_line().encode(
        x=alt.X('경과 시간:Q',title='재실 시작 후 시간(h)'), y=alt.Y('농도:Q',title=unit),
        color=alt.Color('운전안:N',legend=alt.Legend(orient='top')),
        tooltip=['운전안:N','경과 시간:Q','농도:Q']).properties(height=190)
    st.altair_chart(chart,width='stretch')


def render(result):
    label_number = format_value
    if result['kind']=='bus_priority':
        from clicomap.planning.bus_priority import number as label_number

    pump_power = None
    power_view = result['kind']=='pump_replacement' and result['adapter_request']['fields']['mode']=='power'
    if power_view:
        pump_power = result['document']['work']['power']
    st.subheader('하수 펌프 소비전력량' if power_view else result['title'])
    st.caption(result['summary'])
    if metrics:=result['metrics']:
        if pump_power and pump_power['energy'] is not None:
            metrics = [metrics[-1],*metrics[:-1]]
        for col,row in zip(st.columns(len(metrics)),metrics,strict=True):
            col.metric(row['label'],f"{label_number(row['value'])} {row['unit']}",help=row['basis'])
    tables = result['tables']
    monthly = result['document']['work']['monthly'] if result['kind']=='bus_lifecycle' else []
    segments = result['document']['work']['battery']['segments'] if result['kind']=='sweeper_transition' and '충전 사이 에너지' in tables else []
    excavator = {}
    if result['kind']=='excavator_upgrade' and result['adapter_request']['fields']['view']=='compare':
        work = result['document']['work']
        if work['engine_saved'] is not None and work['fuel_saved'] is not None:
            fuel_label = '유류비 보조안' if result['adapter_request']['fields'].get('price_only') else '연료 변경안'
            excavator = {'엔진 교체안':work['engine_saved'],fuel_label:work['fuel_saved']}
    quarry = tables.get('노면 재비산 대조',[]) if result['kind']=='quarry_transport' else []
    pumps = []
    if result['kind']=='pump_replacement' and not power_view:
        pumps = [row for row in tables['장비별 운전·감축·정전 제약'] if row['직접 감축(kg)'] is not None]
    coal = tables.get('월별 처리·미처리 시나리오',[]) if result['kind']=='coal_transfer' else []
    cycling = [row for row in tables.get('월별 이용 시나리오',[]) if row['기준 이용량'] is not None]
    cycling = cycling if len(cycling)>1 else []
    shuttle=[row for row in tables.get('월별 탑승과 순감축',[]) if row['예상 탑승(인통행)'] is not None]
    classroom = []
    hvac = tables.get('준공 사례 · 계량과 모형 대조',[]) if result['kind']=='building_hvac' else []
    room = result['document']['work']['arms'] if result['kind']=='community_air' else {}
    school=[]
    if result['kind']=='school_exposure':
        from clicomap.planning.school_exposure import ARMS

        work=result['document']['work']
        if '시각을 맞춘 교실·외기 관측' in tables:
            school=[{'경과 시간(h)':row['hour'],'PM2.5':row[key],'대안':label}
                    for row in work['aligned'] for key,label in (('outside','외기 관측'),('inside','교실 관측'))]
        elif work['paths']:
            step=result['adapter_request']['fields']['step']
            school=[{'경과 시간(h)':(r['interval']-.5)*step,'PM2.5':r['mean'],'대안':ARMS[arm]}
                    for arm,path in work['paths'].items() for r in path['rows']]
    if result['kind']=='classroom_ventilation':
        work=result['document']['work']
        channels=(('CO₂ 시간대','ppm',work['co']),('PM2.5 시간대','µg/m³',work['pm']))
        if result['adapter_request']['fields'].get('mode')!='high':
            channels=channels[::-1]
        classroom=[(name,unit,paths) for name,unit,paths in channels if paths]
    energy_chart = pump_power and pump_power['energy'] is not None
    charts = (['시간별 누적 소비전력량'] if energy_chart else
              ['월별 누적 감축'] if monthly else ['구간별 에너지'] if segments else ['대안별 감축'] if excavator or pumps
              else ['노면 재비산 비교'] if quarry else ['월별 이송과 미처리'] if coal else ['월별 이용 비교'] if cycling
              else ['월별 탑승·감축 그래프'] if shuttle else ['관측과 검증일'] if hvac else ['이용시간별 PM2.5'] if room
              else ['시간대별 PM2.5'] if school else [name for name,_,_ in classroom])
    labels = charts + [*tables,'출처·적용 범위']
    tabs = st.tabs(labels) if len(labels)>1 else [st.container()]
    if energy_chart:
        with tabs[0]:
            duration = result['adapter_request']['fields']['hours']
            points = [{'운전시간':0,'소비전력량':0}]
            if duration:
                points.append({'운전시간':duration,'소비전력량':pump_power['energy']})
            st.line_chart(points,x='운전시간',y='소비전력량',x_label='운전시간 (h)',
                          y_label='누적 소비전력량 (kWh)',height=190)
            st.caption('입력한 유량·전양정·종합효율을 운전시간 동안 일정하게 적용했습니다.')
    if monthly:
        with tabs[0]:
            st.line_chart([{'경과 개월':row['month'],'교체안':row['replace_pm'],'장치안':row['dpf_pm']} for row in monthly],
                          x='경과 개월',y=['교체안','장치안'],y_label='누적 직접 PM10 감축 (kg)',height=190)
    if segments:
        with tabs[0]:
            st.bar_chart([{'운행 구간':str(row['segment']),'시작 잔량':row['start'],'필요량':row['demand']} for row in segments],
                          x='운행 구간',y=['시작 잔량','필요량'],y_label='한파 사용가능 에너지 (kWh)',height=180,stack=False)
    if excavator:
        with tabs[0]:
            species = result['adapter_request']['fields']['species']
            st.bar_chart([{'대안':name,'감축량':mass} for name,mass in excavator.items()],x='대안',y='감축량',
                         y_label=f'직접 {species} 감축 (kg/년)',height=180)
    if quarry:
        with tabs[0]:
            st.bar_chart(quarry,x='대안',y='재비산(kg)',height=180)
    if pumps:
        with tabs[0]:
            st.bar_chart(pumps,x='교체안',y='직접 감축(kg)',color='정전 제약',height=180)
    if coal:
        with tabs[0]:
            st.bar_chart(coal,x='월',y=['운반차(톤)','컨베이어(톤)','미처리(톤)'],height=190,y_label='물량 (톤)',stack=True)
    if cycling:
        with tabs[0]:
            bounded=any(row['강수 반영 하한']!=row['강수 반영 상한'] for row in cycling)
            if bounded:
                chart=cycling
                series=['기준 이용량','강수 반영 하한','강수 반영 상한']
            else:
                chart=[{'월':row['월'],'기준 이용량':row['기준 이용량'],'강수 반영':row['강수 반영 하한']} for row in cycling]
                series=['기준 이용량','강수 반영']
            st.bar_chart(chart,x='월',y=series,stack=False,height=190,y_label='월별 자전거 이용 (건)')
    if shuttle:
        with tabs[0]:
            _shuttle_chart(shuttle)
    if hvac:
        with tabs[0]:
            observed=[row for row in hvac if row['역할']=='후속 검증']
            st.line_chart(observed,x='날짜',y=['계량 전력(kWh)','설계 효율(kWh)','보정 효율(kWh)'],
                          y_label='냉방 설비 계량과 예측 (kWh)',height=190)
            st.caption('2018년 9월 19·20일로 보정하고 22·27일의 공표 계량과 비교했습니다.')
    if room:
        with tabs[0]:
            names=result['document']['names']
            series=[{'이용 시작 후 시간':row['time'],'PM2.5':row['value'],'운전안':names[arm]}
                    for arm,data in room.items() for row in data['curve']]
            st.line_chart(series,x='이용 시작 후 시간',y='PM2.5',color='운전안',y_label='PM2.5 (µg/m³)',height=190)
    if school:
        with tabs[0]:
            st.line_chart(school,x='경과 시간(h)',y='PM2.5',color='대안',y_label='PM2.5 (µg/m³)',height=190)
            st.caption('시각 보정 후 공통 관측 구간' if work['aligned'] and '시각을 맞춘 교실·외기 관측' in tables
                       else '같은 시간대의 대안별 교실 구간 평균. 재실 여부는 노출 적분에 적용합니다.')
    for tab,(_,unit,paths) in zip(tabs,classroom):
        with tab:
            _classroom_chart(paths,unit)
    for title,tab in zip(tables,tabs[len(charts):]):
        with tab:
            st.dataframe(tables[title],hide_index=True,width='stretch',height=220,row_height=30)
    with tabs[-1]:
        for note in result['limitations']:
            st.caption(note)
        for source in result['document']['source_snapshot']['sources']:
            st.link_button(source['title'],source['url'])
