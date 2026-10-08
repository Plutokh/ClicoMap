"""Plain-language policy effect matrix and daily activity inputs."""
from copy import deepcopy
import pandas as pd
import streamlit as st
from clicomap.data_access.emission_inventory import SPECIES
from clicomap.planning.multi_species import defaults, sync_profiles, validate_config, joint_model_request
from clicomap.planning.documents import dumps, fingerprint
from clicomap.reporting.multi_species import summary_frame, ledger_csv

STATUS = {'estimated': '계수 입력', 'unaffected': '영향 없음', 'unassessed': '미평가'}
NAMES = {'vehicle_restriction': '차량 운행 제한', 'industrial_control': '사업장 제한', 'ev_transition': '전기차 전환'}


def _enable():
    if st.session_state.get('pw_multi_enabled'):
        for key in ('pw_impact_enabled', 'pw_road_enabled', 'pw_compound_enabled'):
            st.session_state[key] = False


def _optional(value):
    return None if value is None or pd.isna(value) else float(value) / 100


def render_inputs(draft):
    if draft.get('project_kind') != 'short_term':
        return
    with st.expander('함께 변하는 배출물질 · 정책별 근거와 일별 활동', expanded='multi_species' in draft):
        st.session_state.setdefault('pw_multi_enabled', 'multi_species' in draft)
        if not st.checkbox('물질별 배출 원장 사용', key='pw_multi_enabled', on_change=_enable):
            draft.pop('multi_species', None)
            return
        st.caption('한 시군구의 단기 대응 · 한 조치의 NOx·SOx·PM2.5·VOC·NH3·CO·PM10·TSP·BC를 함께 확인합니다. 비용은 기존처럼 조치 단위로 한 번만 계산합니다.')
        st.info('물질별 배출량을 비교합니다. 기존 NOx 전용 민감도와 통합평가는 끄고 사용하세요. 별도 단기 건강편익은 선택 물질의 배출→PM2.5 환산 가정에 따른 참고값이며 공동 화학 반응을 반영하지 않습니다.')
        previous = st.session_state.get('pw_multi_species', draft.get('multi_species', defaults(draft)))
        config = sync_profiles(draft, previous)
        st.session_state.setdefault('pw_multi_overlap', config['overlap'])
        config['overlap'] = st.radio('같은 배출원에 조치가 겹치면', ['reject', 'sequential_assumption'],
            format_func=lambda v: '중복 확인 전 계산 보류' if v == 'reject' else '잔여 배출에 순차 적용하는 가정 사용',
            key='pw_multi_overlap')
        if config['overlap'] == 'sequential_assumption':
            st.warning('대상 차량·시설이 서로 겹치는지 검증한 계산이 아닙니다. 예: 20% 조치 두 개는 잔여량에 적용해 36%라는 가정이 됩니다.')
        st.caption('정책 강도는 위의 조치 카드에 입력한 값입니다. 아래 비중은 차량·시설 수가 아니라 그 대상이 차지하는 배출 비중이고, 효율은 현재 재고에서 추가로 제거되는 비율입니다. 기존 대상 비율·효율을 대체합니다.')
        st.caption('현재는 이 비중·효율을 해당 조치의 각 부문에 공통 적용합니다. 차종·연료·연식·주행거리 또는 시설별 배출자료를 결합한 자동 산정은 아직 제공하지 않습니다.')
        enabled_plans = ['reference'] if draft['reference_mode'] == 'planned' else []
        enabled_plans += ['A', *(['B'] if draft['b_enabled'] else [])]
        for plan in enabled_plans:
            tab = st.container(border=True)
            with tab:
                st.markdown('**' + ('기준 계획' if plan == 'reference' else plan + '안') + '**')
                if not draft['plans'][plan]:
                    st.caption('이 안에 등록한 조치가 없습니다.')
                for i, (record, profile) in enumerate(zip(draft['plans'][plan], config['profiles'][plan])):
                    st.markdown(f'**조치 {i + 1} · {NAMES[record["policy_type"]]}**')
                    rows = [dict(물질=s, 판단=STATUS[e['status']],
                        대상_배출_비중=None if e['emission_share'] is None else e['emission_share'] * 100,
                        추가_제어_효율=None if e['control_efficiency'] is None else e['control_efficiency'] * 100,
                        근거=e['source']) for s, e in profile['species'].items()]
                    key = f'pw_multi_{plan}_{i}_{profile["policy_hash"][:16]}'
                    table = st.data_editor(pd.DataFrame(rows), key=key, hide_index=True, width='stretch',
                        disabled=['물질'], num_rows='fixed', column_config={
                            '판단': st.column_config.SelectboxColumn('판단', options=list(STATUS.values()), required=True),
                            '대상_배출_비중': st.column_config.NumberColumn('대상 배출 비중 (%)', min_value=0., max_value=100.),
                            '추가_제어_효율': st.column_config.NumberColumn('추가 제어 효율 (%)', min_value=0., max_value=100.),
                            '근거': st.column_config.TextColumn('출처·가정', max_chars=2000)})
                    for row in table.to_dict('records'):
                        status = next(k for k, label in STATUS.items() if label == row['판단'])
                        profile['species'][row['물질']] = dict(status=status,
                            emission_share=_optional(row['대상_배출_비중']) if status == 'estimated' else None,
                            control_efficiency=_optional(row['추가_제어_효율']) if status == 'estimated' else None,
                            source='' if pd.isna(row['근거']) else str(row['근거']))
        st.caption('입력하지 않은 물질은 미평가로 유지합니다. 영향 없음을 선택할 때도 근거를 적으세요. 현재 배출자료에 없는 CO·PM10·TSP·BC는 자료 누락으로 표시될 수 있습니다.')
        with st.expander('부문별 평일·주말·공휴일·월별 활동', expanded=False):
            st.caption('가중치 1은 균등 가정입니다. 공식 공휴일을 자동 판정하지 않습니다. 입력한 공휴일은 주말보다 우선하며, 전체 연도 합계가 1이 되도록 계산합니다.')
            for sector, p in config['activity'].items():
                st.markdown('**' + sector + '**')
                prefix = 'pw_multi_activity_' + fingerprint(sector)[:12]
                columns = st.columns(3)
                for column, k, label in zip(columns, ('weekday', 'weekend', 'holiday'), ('평일', '주말', '공휴일')):
                    st.session_state.setdefault(prefix + k, float(p[k]))
                    p[k] = column.number_input(sector + ' · ' + label + ' 가중치', 0., 100., step=.1, key=prefix + k)
                months = st.data_editor(pd.DataFrame({'월': range(1, 13), '활동 가중치': p['monthly']}),
                    key=prefix + 'months', hide_index=True, disabled=['월'], width='stretch',
                    column_config={'활동 가중치': st.column_config.NumberColumn(min_value=0., max_value=100., required=True)})
                p['monthly'] = months['활동 가중치'].tolist()
                st.session_state.setdefault(prefix + 'holidays', ', '.join(p['holidays']))
                holidays = st.text_input(sector + ' · 공휴일 날짜 (쉼표로 구분)', key=prefix + 'holidays')
                p['holidays'] = [s.strip() for s in holidays.split(',') if s.strip()]
                st.session_state.setdefault(prefix + 'source', p['source'])
                p['source'] = st.text_input(sector + ' · 활동 패턴 근거', key=prefix + 'source', max_chars=2000)
        draft['multi_species'] = config
        st.session_state['pw_multi_species'] = deepcopy(config)
        try:
            validate_config(draft)
        except ValueError as exc:
            st.warning(str(exc))


def render_results(calculation, stale=False):
    if 'emission_analysis' not in calculation:
        return
    with st.expander('함께 변하는 배출물질 · 감축량과 빠진 근거', expanded=False):
        if stale:
            st.warning('이전 계산의 물질별 결과입니다. 입력을 바꿨다면 재계산하세요.')
        st.dataframe(summary_frame(calculation), hide_index=True, width='stretch')
        st.caption('기간 합계 t · +변화는 배출 증가, +감축은 배출 감소입니다. 미산출은 0이 아닙니다. 서로 다른 물질이나 입경 분류를 합산하지 않습니다.')
        st.caption('농도·건강 효과와 지역 간 이동은 미산출입니다. 이 원장과 소프트웨어 검사는 실제 정책효과를 검증하지 않습니다.')
        with st.expander('날짜·부문·물질별 계산 원장'):
            st.dataframe(pd.DataFrame(calculation['emission_analysis']['ledger']), hide_index=True, width='stretch')
        request = joint_model_request(calculation)
        st.write('농도모형 연결에 필요한 자료: ' + ' / '.join(request['blockers']))
        a, b = st.columns(2)
        a.download_button('다물질 일별 원장 CSV', ledger_csv(calculation), 'clicomap-multi-species.csv', 'text/csv',
                          disabled=stale, key='pw_multi_csv')
        b.download_button('공동 농도모형 전달 자료 JSON', dumps(request), 'clicomap-joint-model-request.json', 'application/json',
                          disabled=stale, key='pw_multi_request')
