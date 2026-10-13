"""Situation and direct-cost panels for the two decision workflows."""
from copy import deepcopy
from datetime import date, datetime, timezone, timedelta

import pandas as pd
import streamlit as st

from clicomap.data_access.paths import DataPaths
from clicomap.data_access.decision_context import observed_patterns, weather_associations, WEATHER_FACTORS
from clicomap.utils.file_revision import file_revision
from clicomap.planning.economics import empty_economics, compare_costs, FIELDS

KST = timezone(timedelta(hours=9))
LABELS = {'investment': '초기 투자비', 'operating': '운영비', 'savings': '절감액', 'disruption': '가동 중단 등 손실'}


def _put(draft, support):
    draft['decision_support'] = support
    st.session_state['pw_decision_support'] = deepcopy(support)


@st.cache_data(max_entries=6, show_spinner=False)
def _load_observed(observation_revision, weather_revision, region):
    if observation_revision[1] is None:
        return None, pd.DataFrame()
    daily = pd.read_parquet(observation_revision[0], columns=['sgg_code', 'date', 'pm25'], filters=[('sgg_code', '==', region)])
    patterns = observed_patterns(daily, region)
    weather = (pd.read_parquet(weather_revision[0], columns=['sgg_code', 'date', *WEATHER_FACTORS],
                              filters=[('sgg_code', '==', region)]) if weather_revision[1] is not None else pd.DataFrame())
    return patterns, weather_associations(daily, weather, region)


def render_context(draft, geo, capss=None):
    """Render historical evidence and an explicit dated baseline; mutate only optional metadata."""
    if draft.get('project_kind') not in ('long_term', 'short_term'):
        return
    annual = draft['project_kind'] == 'long_term'
    title = '과거 농도 추세와 계절 패턴' if annual else '대응 시작 시점의 농도와 예보'
    with st.expander(title, expanded=False):
        if not annual:
            from .current_air import render_current_conditions
            render_current_conditions(draft, geo)
        paths = DataPaths.from_environment()
        try:
            patterns, factors = _load_observed(file_revision(paths.processed / 'pm25_sgg_daily.parquet'),
                                               file_revision(paths.processed / 'weather_sgg_daily.parquet'), draft['region'])
        except (OSError, ValueError, KeyError) as exc:
            patterns, factors = None, pd.DataFrame()
            st.info(f'관측 자료를 확인할 수 없습니다: {exc}')
        if patterns is None or patterns['daily'].empty or not patterns['daily'].pm25.notna().any():
            st.caption('이 지역의 유효한 일별 관측 자료가 없습니다. 대책 입력은 계속할 수 있습니다.')
        else:
            valid = patterns['daily'].dropna(subset=['pm25'])
            first, latest = valid.iloc[0], valid.iloc[-1]
            st.caption(f'보유 관측: {first.date:%Y-%m-%d} ~ {latest.date:%Y-%m-%d} · AirKorea 관측 일평균 · 현재 실시간 값과 구분')
            if annual:
                history = patterns['annual'].rename(columns={'year': '연도', 'pm25': '관측 PM2.5 (µg/m³)',
                    'valid_days': '유효일', 'expected_days': '연간 일수', 'coverage': '관측률'})
                st.line_chart(history.set_index('연도')[['관측 PM2.5 (µg/m³)']])
                st.dataframe(history, hide_index=True, width='stretch')
                seasonal = patterns['seasonal'].rename(columns={'month': '월', 'pm25': '월평균 PM2.5 (µg/m³)', 'years': '충분히 관측된 연수'})
                st.bar_chart(seasonal.set_index('월')[['월평균 PM2.5 (µg/m³)']])
                if patterns['peak_month'] is not None:
                    st.write(f'보유 자료에서 평균 농도가 가장 높은 달은 **{patterns["peak_month"]}월**입니다.')
                else:
                    st.info('12개월 모두에 충분한 관측이 쌓이지 않아 계절 패턴 판단을 보류합니다.')
                st.caption('월별 유효일 75% 이상인 달을 연도별로 동일 가중해 평균합니다. 각 달에 3개 연도 이상이 필요합니다. '
                           '계절 패턴은 관측 요약이며, 수년 주기의 반복이나 미래 농도·정책 효과를 입증하지 않습니다.')
            else:
                st.caption(f'과거 자료 참고: {latest.date:%Y-%m-%d} 일평균 {latest.pm25:.1f} µg/m³. 위의 최신 관측과 별개입니다.')
        if annual:
            if not factors.empty:
                st.write('**농도와 함께 살펴볼 기상 요인**')
                st.dataframe(factors, hide_index=True, width='stretch')
                st.caption('동일 날짜 관측의 순위상관(−1~1), 최소 30쌍. 계절·배출 변화가 섞인 연관성이며 원인 기여도나 정책 효과가 아닙니다.')
            st.caption('배출원 변화, 기상에 따른 이동·확산, 대기 중 2차 생성이 함께 작용합니다. '
                       '자료 근거: [EPA 미세먼지 형성과 패턴](https://www.epa.gov/pmcourse/what-particle-pollution).')
            from .history_replay import render as render_replay
            render_replay(draft['region'], dict(zip(geo.sgg_code, geo.sido_name + ' ' + geo.sgg_short_name)))
            return
        from .history_replay import render as render_replay
        render_replay(draft['region'], dict(zip(geo.sgg_code, geo.sido_name + ' ' + geo.sgg_short_name)))
        with st.expander('직접 입력·저장된 기준 농도 (선택)', expanded=False):
            st.caption('자동 조회를 사용할 때는 직접 입력할 필요가 없습니다. 특정 상황을 가정하거나 기록한 값을 수정할 때 사용하세요.')
            _baseline_inputs(draft)
        from .official_forecast import render_official_forecast
        render_official_forecast(draft, geo)


def _baseline_inputs(draft):
    support = deepcopy(draft.get('decision_support', {'version': 1}))
    saved = support.get('baseline', {})
    region = draft['region']
    baseline = saved if saved.get('region') == region else {}
    a, b = st.columns(2)
    initial = baseline.get('pm25')
    value = a.number_input('계획의 기준 PM2.5 (µg/m³)', min_value=0., max_value=5000., value=float(initial) if initial is not None else None,
                           step=1., placeholder='미입력', key=f'pw_ds_pm25_{region}')
    day = b.date_input('농도 기준일', value=date.fromisoformat(baseline['date']) if baseline else datetime.now(KST).date(), key=f'pw_ds_date_{region}')
    source = st.text_input('농도 출처 · 측정 지점 · 평균 시간', value=baseline.get('source', ''), max_chars=500,
                           placeholder='예: 에어코리아 ○○측정소, 24시간 평균', key=f'pw_ds_source_{region}')
    if day is None:
        st.warning('농도 기준일을 선택해 주세요. 마지막으로 저장된 참고값은 유지합니다.')
        return
    if value is not None or source:
        support['baseline'] = {'pm25': value, 'date': day.isoformat(), 'source': source, 'region': region}
        _put(draft, support)
        if not source.strip():
            st.warning('농도의 출처와 평균 시간을 적어 주세요. 기록한 값의 출처를 확인할 수 없습니다.')
        if day != datetime.now(KST).date():
            st.caption(f'{day} 기준 입력입니다. 오늘의 실시간 농도로 표시하지 않습니다.')
    elif saved.get('region') == region:
        support.pop('baseline', None)
        _put(draft, support)
    elif saved:
        st.caption('이전에 입력한 농도는 다른 지역의 값입니다. 선택 지역의 기준 농도를 새로 입력해 주세요.')


def render_economics(draft, *, blocked=False, calculation=None):
    if draft.get('project_kind') not in ('long_term', 'short_term'):
        return
    if 'compound_comparison' in draft:
        st.caption('비용 카드와 예산 판정에는 복합 비교의 공공 집행비를 사용합니다. 아래 복합 비용·근거에서 금액을 수정하세요. 기존 비용 설정은 보관됩니다.')
        return
    support = deepcopy(draft.get('decision_support', {'version': 1}))
    config = deepcopy(support.get('economics', empty_economics()))
    annual = draft['project_kind'] == 'long_term'
    with st.expander('직접 비용과 절감액 비교', expanded=False):
        config['enabled'] = st.checkbox('비용 비교 사용', value=config['enabled'], key='pw_ds_cost_enabled')
        if config['enabled']:
            method = 'legacy'
            if annual:
                method = st.radio('비용 산정 방식', ['activity', 'legacy'],
                    index=0 if 'activity' in config else 1, horizontal=True, key='pw_cost_method',
                    format_func=lambda v: '차량·설비 실행량 기준' if v == 'activity' else '기존 감축량 기준 / 직접 총액')
            if method == 'activity':
                from .activity_cost_inputs import inputs
                config.pop('representative', None)
                config['activity'] = inputs(config, draft)
                from clicomap.planning.activity_costs import NOTICE as purchase_notice
                from clicomap.planning.ev_subsidies import NOTICE as subsidy_notice, notice as cost_notice
                if config['note'] in (purchase_notice, subsidy_notice):
                    config['note'] = cost_notice(config['activity'])
                    if st.session_state.get('pw_ds_cost_note') in (purchase_notice, subsidy_notice):
                        st.session_state['pw_ds_cost_note'] = config['note']
                st.session_state['pw_activity_saved'] = deepcopy(config['activity'])
                automatic = False
            else:
                config.pop('activity', None)
                automatic = st.checkbox('감축량과 대표 단가로 자동 산정', value='representative' in config, key='pw_cost_auto')
            if automatic:
                from .representative_inputs import cost_inputs
                config['representative'] = cost_inputs(config)
                st.session_state['pw_cost_reference'] = deepcopy(config['representative'])
            else:
                config.pop('representative', None)
            st.caption('단위: 백만원(1 = 100만원). 선택한 기준계획보다 추가로 발생하는 금액을 대안 전체에 대해 입력합니다. '
                       '건강 편익·사회적 비용은 포함하지 않습니다. 정책 복사는 비용을 복사하지 않습니다.')
            if method == 'activity':
                st.caption('자동 비용은 실제 도입 연도별로 투자비를 계산하고 설치 수량의 연평균으로 운영비·절감액을 계산합니다. '
                           '기준계획의 비용을 차감합니다. 아래 직접 입력액은 해당 항목의 자동 비용을 대체합니다.')
            st.caption('직접 총액 입력: 초기 투자비는 시작 시점에 한 번, 나머지는 평가기간의 매년 같은 금액으로 계산합니다.' if annual
                       else '모든 금액은 선택한 단기 평가기간 전체의 합계입니다. 일별 금액을 넣지 마세요.')
            from clicomap.reporting.calculation_explanation import ECONOMIC_NOTES
            with st.expander('할인·감가상각·비건강 절감액은 어떻게 다룰까요?'):
                for note in ECONOMIC_NOTES:
                    st.write(note)
            if annual:
                config['discount_pct'] = st.number_input('연 할인율 (%)', 0., 100., value=float(config['discount_pct']), step=.5, key='pw_ds_discount',
                    help='사용자 가정입니다. 0%는 할인하지 않는다는 뜻입니다. 반복 금액은 매년 말 발생하는 것으로 계산합니다.')
            plans = ('A', 'B') if draft['b_enabled'] else ('A',)
            for column, plan in zip(st.columns(len(plans)), plans):
                with column:
                    st.markdown(f'**{plan}안 비용**')
                    for field in FIELDS:
                        suffix = ' · 매년' if annual and field != 'investment' else ' · 합계'
                        initial = config['plans'][plan][field]
                        config['plans'][plan][field] = st.number_input(f'{LABELS[field]}{suffix} (백만원)', min_value=0., max_value=1e12,
                            value=float(initial) if initial is not None else None, step=1., placeholder='미입력', key=f'pw_ds_cost_{plan}_{field}')
            config['note'] = st.text_area('비용 산정 근거', value=config['note'], max_chars=4000, key='pw_ds_cost_note',
                placeholder='견적, 적용 범위, 기준 가격연도, 포함·제외한 비용을 적어 주세요.')
        if config['enabled'] or 'economics' in support:
            support['economics'] = config
            _put(draft, support)
        if not config['enabled']:
            st.caption('비용을 모르는 상태에서 0원으로 계산하지 않습니다. 입력하면 대안별 합계를 바로 비교할 수 있습니다.')
            return
        try:
            current_calculation = calculation if calculation and calculation['input'] == draft else None
            results = compare_costs(draft, current_calculation)
        except ValueError as exc:
            st.warning(str(exc))
            return
        rows = []
        for result in results:
            if not result['complete']:
                if result.get('reasons'):
                    st.warning(f'{result["plan"]}안: ' + ' / '.join(result['reasons']))
                else:
                    st.caption(f'{result["plan"]}안: 시나리오를 계산하면 대표 단가로 비용을 채웁니다.' if 'representative' in config
                           else f'{result["plan"]}안 미산출: ' + ', '.join(LABELS[key] for key in result['missing']) + '을 입력해 주세요. 해당 비용이 없으면 0을 입력하세요.')
            else:
                rows.append({'대안': result['plan'], '총비용 (백만원)': result['total_cost'], '총절감액 (백만원)': result['total_savings'],
                             '순비용 (백만원)': result['net_cost'], '현재가치 순비용 (백만원)': result['present_cost']})
        if rows:
            frame = pd.DataFrame(rows)
            st.dataframe(frame, hide_index=True, width='stretch')
            st.caption('현재 입력 기준 · 순비용 = 투자비 + 운영비 + 손실 − 절감액. 음수는 순절감입니다. '
                       '기간·대책·규모를 바꾸면 비용 가정도 다시 확인하세요. 배출 감축 결과와 별도로 계산됩니다.')
            from clicomap.planning.drafts import evaluation_window
            start, end = evaluation_window(draft)
            exported = frame.assign(평가시작=start, 평가종료=end, 할인율=config['discount_pct'] if annual else 0.,
                                    비용기준='기준계획 대비 대안 전체 증분비용')
            for field in FIELDS:
                resolved = {r['plan']: r.get('amounts', config['plans'][r['plan']]) for r in results if r['complete']}
                if 'activity' in config:
                    totals = {r['plan']: sum(f[field] for f in r['cashflows']) for r in results if r['complete']}
                    exported[LABELS[field] + ' (기간 합계 백만원)'] = [totals[row['대안']] for row in rows]
                else:
                    exported[LABELS[field] + (' (매년 백만원)' if annual and field != 'investment' else ' (합계 백만원)')] = [resolved[row['대안']][field] for row in rows]
            if 'activity' in config:
                import json
                from clicomap.planning.ev_subsidies import notice
                exported['산정조건'] = notice(config['activity'])
                exported['수량·단가가정'] = json.dumps(config['activity'], ensure_ascii=False)
                details = {r['plan']: r for r in results if r['complete']}
                exported['수량·연도별비용'] = [json.dumps(details[row['대안']], ensure_ascii=False) for row in rows]
            if 'representative' in config:
                from clicomap.planning.representative import NOTICE
                exported['산정조건'] = NOTICE
                exported['비용기준'] = '선택 지역 감축량 × 참고 단가; 직접 입력액 우선; 절감·손실 기본 0은 제외 가정'
                exported['단가가정'] = str(config['representative'])
            st.download_button('비용 비교 CSV 저장', exported.to_csv(index=False).encode('utf-8-sig'), 'clicomap-cost-comparison.csv', 'text/csv', key='pw_ds_cost_csv', disabled=blocked)
