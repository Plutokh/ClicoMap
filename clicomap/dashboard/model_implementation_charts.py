"""Compact plots for the actual values in the model implementation view."""

from math import expm1, log

import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st

from .theme import palette, style_fig


def pathway_timeline(audit, species, key, comparison):
    rows = audit['rows']
    months = [row['month'] for row in rows]
    colors = palette()
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=.20, row_heights=[.54, .46],
                        subplot_titles=(f'누적 {species} 감축량', '월별 지출과 월말 잔액'))
    fig.add_trace(go.Scatter(x=months, y=[row['upper'] for row in rows], name='가정별 최댓값', mode='lines',
                             line=dict(color=colors['accent'], width=1, dash='dot'),
                             hovertemplate='최댓값 %{y:,.2f} kg<extra></extra>'), row=1, col=1)
    fig.add_trace(go.Scatter(x=months, y=[row['lower'] for row in rows], name='가정별 최솟값', mode='lines',
                             fill='tonexty', fillcolor='rgba(43,116,99,.13)',
                             line=dict(color=colors['accent'], width=2.6),
                             hovertemplate='최솟값 %{y:,.2f} kg<extra></extra>'), row=1, col=1)
    for field, label, color in (('install', '설치비', '#839cb1'), ('operate', '운영비', '#b8c8cf')):
        fig.add_trace(go.Bar(x=months, y=[row[field]/1e6 for row in rows], name=label,
                             marker_color=color, hovertemplate=label+' %{y:,.2f} 백만원<extra></extra>'), row=2, col=1)
    fig.add_trace(go.Scatter(x=months, y=[row['cash']/1e6 for row in rows], name='월말 잔액', mode='lines',
                             line=dict(color=colors['text'], width=2.3),
                             hovertemplate='잔액 %{y:,.2f} 백만원<extra></extra>'), row=2, col=1)
    if comparison and comparison['gap'] > .01:
        fig.add_trace(go.Scatter(x=months, y=[value/1e6 for value in comparison['old_balances']],
                                 name='이전 일정 재적용 잔액', mode='lines',
                                 line=dict(color='#a65439', width=1.6, dash='dash'),
                                 hovertemplate='이전 일정 %{y:,.2f} 백만원<extra></extra>'), row=2, col=1)
        fig.add_hline(y=0, row=2, col=1, line=dict(color=colors['text_muted'], width=1, dash='dot'), layer='below')
    fig.update_layout(height=324, margin=dict(l=18, r=18, t=29, b=47), barmode='stack', hovermode='x unified',
                      legend=dict(orientation='h', y=-.23, font=dict(size=10)), font=dict(size=11))
    fig.update_annotations(font_size=13, xanchor='left', x=0)
    positions = sorted({0, len(months)-1, *(n for n in range(0, len(months), max(1, (len(months)+4)//5)))})
    fig.update_xaxes(type='category', tickmode='array', tickvals=[months[i] for i in positions])
    fig.update_yaxes(title='kg', automargin=True, row=1, col=1)
    fig.update_yaxes(title='백만원', automargin=True, row=2, col=1)
    st.plotly_chart(style_fig(fig), width='stretch', theme=None, key=key, config={'displayModeBar': False})


def pathway_scenarios(scenarios, key):
    labels = [f'가정 {index}' for index in range(1, len(scenarios)+1)]
    values = [item['kg'] for item in scenarios]
    worst = min(values)
    p = palette()
    fig = go.Figure(go.Bar(x=labels, y=values, marker_color=[p['accent'] if value == worst else '#95a9bb' for value in values],
                           customdata=[[row['label']] for row in scenarios],
                           hovertemplate='%{customdata[0]}<br>%{y:,.2f} kg<extra></extra>'))
    _show(fig, key, 'kg')


def concentration_pair(baseline, policy, *, absolute, key, labels=('정책 미적용 · BASE', '정책 적용 · POLICY'),
                       decimals=1):
    colors = palette()
    value_format = f'.{decimals}f'
    fig = go.Figure(go.Bar(x=labels, y=[baseline, policy], marker_color=['#8b9caa', colors['accent']],
                          text=[format(value, value_format) if absolute or value == 0 else f'{value:+.1f}'
                                for value in (baseline, policy)],
                          textposition='outside', cliponaxis=False,
                          hovertemplate='%{x}<br>%{y:'+value_format+'} µg/m³<extra></extra>'))
    bounds = [0, max(.25, max(baseline, policy)*1.25)] if absolute else [
        min(-.25, baseline*1.34, policy*1.34), max(.25, baseline*1.34, policy*1.34)]
    fig.update_layout(height=217, margin=dict(l=8, r=10, t=14, b=12), showlegend=False,
                      yaxis=dict(title='농도 (µg/m³)' if absolute else '기준 대비 변화 (µg/m³)',
                                 range=bounds, zeroline=True, zerolinecolor=colors['text_muted'], automargin=True),
                      font=dict(size=12))
    st.plotly_chart(style_fig(fig), width='stretch', theme=None, key=key, config={'displayModeBar': False})


def _show(figure, key, unit, *, x_title=None, legend=False):
    figure.update_layout(height=136, margin=dict(l=7, r=9, t=8, b=3), showlegend=legend,
                         yaxis=dict(title=unit, automargin=True), xaxis=dict(title=x_title, automargin=True),
                         font=dict(size=11))
    st.plotly_chart(style_fig(figure), width='stretch', theme=None, key=key,
                    config={'displayModeBar': False, 'scrollZoom': False})


def forecast(result, trace, index):
    doc = result['document']
    values = doc['forecast']
    ink, accent = palette()['text'], palette()['accent']
    unit = 'µg/m³'
    if index == 0:
        points = doc['history']
        figure = go.Figure(go.Scatter(x=[row['date'] for row in points], y=[row['pm25'] for row in points],
                                      mode='lines', line=dict(color=accent), connectgaps=False))
        figure.update_xaxes(tickformat='%m/%d', nticks=4)
        st.caption(f"이전 30일 관측 · 전일 {values['previous']:.2f} {unit}")
    elif index == 1:
        if trace and trace['method'] != 'persistence':
            changes = [('과거 PM₂.₅', trace['prior_pm']), ('달력', trace['calendar']), ('기상', trace['weather'])]
            if trace['floor']:
                changes.append(('0 하한', trace['floor']))
            labels = ['절편', *(label for label, _ in changes), '중심']
            terms = [trace['intercept'], *(value for _, value in changes), 0.]
            figure = go.Figure(go.Waterfall(x=labels, y=terms, measure=['absolute', *['relative']*len(changes), 'total'],
                                           increasing=dict(marker=dict(color=accent)), decreasing=dict(marker=dict(color='#b96d36')),
                                           totals=dict(marker=dict(color=ink)), connector=dict(line=dict(color=ink)),
                                           hovertemplate='%{x} %{y:+.2f} µg/m³<extra></extra>'))
            st.caption(f"{trace['method']} · 예측 중심 {values['center']:.2f} {unit}")
        else:
            st.caption(f"전일 관측 {values['previous']:.2f} · 중심 예측 {values['center']:.2f} {unit}")
            if trace:
                st.caption('지속성 모형은 전일 관측을 중심 예측에 사용합니다.')
            else:
                st.caption('이 날짜의 Timestral 분위수는 중간값에서 확인할 수 있습니다.')
            return
    else:
        day = doc['target_date']
        figure = go.Figure(go.Scatter(x=[day], y=[values['center']], mode='markers', marker=dict(color=accent, size=12, symbol='diamond'),
                                      error_y=dict(type='data', symmetric=False, array=[values['upper']-values['center']],
                                                   arrayminus=[values['center']-values['lower']], color=accent, thickness=2, width=11),
                                      hovertemplate='중심 %{y:.2f} µg/m³<extra></extra>'))
        observed = values['observed']
        if observed is not None:
            figure.add_scatter(x=[day], y=[observed], mode='markers', marker=dict(color='#b96d36', size=10, symbol='circle-open'),
                               hovertemplate='실제 관측 %{y:.2f} µg/m³<extra></extra>')
        figure.update_xaxes(type='category')
        suffix = f" · 관측 {observed:.2f}" if observed is not None else ''
        st.caption(f"범위 {values['lower']:.2f}–{values['upper']:.2f}{suffix} {unit}")
    _show(figure, f'cw_model_forecast_chart_{index}', unit)


def voc(document, index):
    values = document['result']
    if index == 0:
        for row in document['rows'][:2]:
            for side, label in (('base', '기준'), ('policy', '대안')):
                inputs = row[side]['input_snapshot']
                units = ('L', 'g/L') if inputs['basis'] == 'volume' else ('kg', '질량%')
                fraction = inputs['airborne_pct']
                rate = f'{fraction:g}%' if fraction is not None else '분율 미확보'
                quantity, content = (f'{inputs[key]:,.6g} {unit}' if inputs[key] is not None else '미확보'
                                     for key, unit in zip(('quantity', 'content'), units))
                st.caption(f'{label} · {quantity} × {content} × {rate}')
        return
    if index == 2:
        contained = values['conditional_contained_voc_change_kg']
        release = values['conditional_air_voc_change_kg']
        if contained is not None:
            st.caption(f'함유 VOC 감축 {contained:,.4g} kg')
        st.caption(f'조건부 방출 감축 {release:,.4g} kg' if release is not None else '조건부 방출 감축 · 분율 미확보')
        return
    figure = go.Figure()
    labels = ['함유 VOC', '공기방출 VOC']
    for side, label, color in (('base', '기준', palette()['accent']), ('policy', '대안', '#b96d36')):
        figure.add_bar(x=labels, y=[values[side+'_contained_voc_kg'], values[side+'_conditional_air_voc_kg']],
                       name=label, marker_color=color, hovertemplate=label+' %{y:.2f} kg<extra></extra>')
    figure.update_layout(barmode='group', legend=dict(orientation='h', y=1.13))
    st.caption('기준과 대안의 함유량 → 공기방출량 · kg')
    _show(figure, 'cw_model_voc_chart', 'kg', legend=True)


def research_curve(knots, concentrations, reference_pct, alternative_pct, output, *, key='cw_model_research_curve_chart'):
    figure = go.Figure(go.Scatter(x=knots, y=concentrations, mode='lines+markers', line=dict(color=palette()['accent']),
                                  hovertemplate='모사 %{x:g}% · %{y:.5f} µg/m³<extra></extra>', showlegend=False))
    for pct, label, field, symbol in (
        (reference_pct, '기준안', 'reference_delta_from_inventory_ug_m3', 'circle-open'),
        (alternative_pct, '적용안', 'alternative_delta_from_inventory_ug_m3', 'diamond'),
    ):
        figure.add_scatter(x=[pct], y=[output[field]], name=label, mode='markers',
                           marker=dict(color='#b96d36', size=10, symbol=symbol),
                           hovertemplate=label+' %{x:g}% · %{y:.5f} µg/m³<extra></extra>', showlegend=False)
    _show(figure, key, '기준 대비 µg/m³', x_title='감축률 (%)')


def calendar_activity(document):
    rows = document['unit_response']['monthly_unit_activity']
    months = [f"{row['year']}-{row['month']:02d}" for row in rows]
    selected = next((plan for plan in document['candidates'] if plan['id'] == document['display_plan_id']), None)
    colors = (palette()['accent'], '#b96d36')
    if selected and selected['quantities'][0] and not selected['quantities'][1]:
        unit = 'km/대'
        series = [('월별 보증거리 내 주행', 'reference_vkt_km')]
        st.caption('차량 대당 주행거리 · 준비 완료 이후')
    else:
        unit = 'm³/대'
        series = [('전국 월별 비중', 'seasonal_reference_gas_m3'), ('일별 균등', 'uniform_reference_gas_m3')]
        st.caption('보일러 대당 기준 가스 · 두 사용량 가정')
    figure = go.Figure()
    for (label, field), color in zip(series, colors):
        figure.add_scatter(x=months, y=[row[field] for row in rows], name=label,
                           mode='lines+markers', line=dict(color=color),
                           hovertemplate=label+' %{x} · %{y:.2f} '+unit+'<extra></extra>')
    figure.update_xaxes(nticks=4)
    figure.update_layout(legend=dict(orientation='h', y=1.16))
    _show(figure, 'cw_model_calendar_activity', unit, legend=len(series) > 1)


def current_comparison(trace):
    kind = trace['kind']
    if kind == 'switches':
        from fractions import Fraction
        from clicomap.planning.forecast_response_weight import MAX_WEIGHT
        from clicomap.reporting.forecast_switch_proof import series
        weight = trace['weight']
        center = weight if weight is not None else trace['current_weight']
        extent = min(Fraction(MAX_WEIGHT),max(Fraction(1),center*2))
        points = sorted({Fraction(0),extent,*(p for p in trace['points'] if p <= extent)})
        values = series(trace['profiles'],points)
        figure = go.Figure()
        for profile,y in zip(trace['profiles'],values,strict=True):
            selected = profile['key'] in trace['selected']
            color = (palette()['accent'] if trace['selected'].index(profile['key'])%2==0 else '#b96d36') if selected else '#9aa9b3'
            figure.add_scatter(x=list(map(float,points)),y=y,name=profile['label'],mode='lines',
                line=dict(width=2 if selected else 1,color=color),
                opacity=1 if selected else .4,hovertemplate=profile['label']+'<br>%{x:g}배 · %{y:g}점<extra></extra>')
        if weight is not None:
            figure.add_vline(x=float(weight),line_dash='dot',line_color='#b96d36')
        st.caption('같은 운영 원장의 배수별 부담 점수 · 비용과 별도')
        _show(figure,'cw_model_current_comparison','점',x_title='미대응 부담 배수')
        return
    if kind == 'values':
        st.caption(trace['title'])
        figure = go.Figure(go.Bar(x=trace['labels'], y=trace['values'], marker_color=palette()['accent']))
        _show(figure, 'cw_model_current_comparison', trace['unit'])
        return
    if kind in ('burden', 'missed_peak'):
        from clicomap.assistant.forecast_response_weight_question import caption
        from clicomap.reporting.forecast_action_rule_replay import short_model

        rows = trace['rows']
        if kind == 'missed_peak':
            rows = [row for row in rows if row.get('peak') is not None]
        if not rows:
            st.caption('고농도일 미대응이 없어 비교할 미대응 관측 농도가 없습니다.')
            return
        labels = [(row['label'].split('·')[0].strip() if 'label' in row else short_model(row['model']) if row['model'] else '기준 예보')
                  + ('<br>'+row['rule'] if 'rule' in row else '') for row in rows]
        keys = [(row['model'], row['rule']) if 'rule' in row else row['model'] for row in rows]
        values = [float(row['score']) if kind == 'burden' else row['peak']['observed'] for row in rows]
        figure = go.Figure(go.Bar(x=labels, y=values,
            marker_color=[palette()['accent'] if key == trace['selected'] else '#9aa9b3' for key in keys],
            customdata=[caption(row['score']) if kind == 'burden' else str(row['peak']['observed']) for row in rows],
            hovertemplate='%{x}<br>%{customdata}<extra></extra>'))
        st.caption('같은 예산의 예보별 부담 점수 · 비용과 별도' if kind == 'burden' else '미대응일의 최고 실제 관측 · 미대응이 있는 예보')
        _show(figure, 'cw_model_current_comparison', '점' if kind == 'burden' else 'µg/m³')
        return
    if kind == 'cash_gate':
        labels, values = ['당시 가용액', '추가 필요액'], [trace['available']/1e6, trace['required']/1e6]
        st.caption(trace['when']+' · 선택 조치가 사용 가능한 계정')
        unit = '백만원'
    elif kind == 'settlement':
        labels, values = ['예약금', '환급', '남은 비용'], [trace[key]/1e6 for key in ('hold', 'refund', 'spent')]
        st.caption('선택한 날짜·조치의 모의 예약 정산')
        unit = '백만원'
    else:
        labels, values, unit = ['판단 예보', '발동 기준'], [trace['signal'], trace['threshold']], 'µg/m³'
        st.caption('판단에 쓴 예보와 기준 · 사후 관측은 별도')
    figure = go.Figure(go.Bar(x=labels, y=values, marker_color=[palette()['accent'], '#9aa9b3', '#b96d36'][:len(labels)]))
    _show(figure, 'cw_model_current_comparison', unit)


def replay_budget(rows):
    dates = [row['date'] for row in rows]
    figure = go.Figure()
    fields = [('총예산 잔액', 'remaining_krw')]
    if 'available_krw' in rows[0]:
        fields.append(('가용 현금' if 'held_krw' in rows[0] else '지급된 미사용액', 'available_krw'))
    for label, field in (('예약 중', 'held_krw'), ('환급 대기', 'pending_refund_krw')):
        if any(row.get(field, 0) for row in rows):
            fields.append((label, field))
    for (label, field), color in zip(fields, (palette()['accent'], '#b96d36', '#71839a', '#997a54')):
        figure.add_scatter(x=dates, y=[row[field] / 1_000_000 for row in rows], name=label, mode='lines',
                           line=dict(color=color, shape='hv'),
                           hovertemplate=label+' %{x} · %{y:,.2f}백만원<extra></extra>')
    figure.update_xaxes(tickformat='%m/%d', nticks=4)
    figure.update_layout(legend=dict(orientation='h', y=1.16))
    st.caption('시나리오 날짜별 자금 상태 · 입력비용 가정' if 'held_krw' in rows[0] else '시나리오 날짜별 집행 후 잔액 · 가정 비용')
    _show(figure, 'cw_model_replay_budget', '백만원', legend=len(fields) > 1)


def health(document, rows, index):
    names = {r['id']: r['name'] for r in document['evidence']['regions']}
    if not rows:
        return
    row = rows[0]
    name = names[row['권역']]
    delta = row['정책−기준 농도 (µg/m³)']
    baseline = row['비교 기저 사망 (명/년)']
    risk = row['위험비 (10 µg/m³당)']
    if index == 0:
        st.caption(f"{name} · 인구 {row['인구 (명)']:,.0f}명 · 정책−기준 {delta:+.2f} µg/m³")
        st.caption(f'기저 예상 사망 {baseline:,.2f}명/년 · 위험비 {risk:.3f}')
    elif index == 1:
        lo, hi = min(-1., delta*1.25), max(1., delta*1.25)
        points = [lo+(hi-lo)*i/29 for i in range(30)]
        response = [-baseline*expm1(log(risk)/10*x) for x in points]
        figure = go.Figure(go.Scatter(x=points, y=response, mode='lines', line=dict(color=palette()['accent'])))
        figure.add_scatter(x=[delta], y=[row['조건부 회피 사망 (명/년)']], mode='markers',
                           marker=dict(color='#b96d36', size=9), hovertemplate='공개 사례 %{x:+.2f} · %{y:.2f}명/년<extra></extra>')
        st.caption(f'{name} · 식의 감응도와 공개 사례 적용점')
        _show(figure, 'cw_model_health_response', '명/년', x_title='농도 차이 (µg/m³)')
    else:
        values = [r['조건부 회피 사망 (명/년)'] for r in rows]
        st.caption(f'선택 권역 조건부 회피 사망 합계 {sum(values):,.2f}명/년')
        if len(rows) > 1:
            figure = go.Figure(go.Bar(x=[names[r['권역']] for r in rows], y=values, marker_color=palette()['accent']))
            _show(figure, 'cw_model_health_output', '명/년')


def road_comparison(result):
    figure = go.Figure()
    accent = palette()['accent']
    x_title = None
    if result['kind'] == 'road_hourly_case':
        from clicomap.reporting.road_hourly_case import HOURLY, POLLUTANTS

        rows = result['tables'][HOURLY]
        pollutant = POLLUTANTS[result['adapter_request']['fields'].get('pollutant') or 'pm25']
        for label, color in (('도로변', accent), ('측정소', '#b96d36')):
            figure.add_scatter(x=[r['현장 시각'] for r in rows], y=[r[label+' '+pollutant] for r in rows],
                               mode='lines+markers', connectgaps=False, name=label, line=dict(color=color),
                               customdata=[r['측정소 원문 시각'] if label == '측정소' else r['현장 시각'] for r in rows],
                               hovertemplate=label+' %{customdata} · %{y:.2f} µg/m³<extra></extra>')
        figure.add_vline(x='09:00', line_dash='dot', line_color=palette()['text_muted'])
        figure.update_xaxes(nticks=5)
        st.caption(f'{pollutant} · 현장 시각 정렬 · 점선은 전후 구분에서 제외한 09:00')
    else:
        from clicomap.reporting.road_cleaning_study import PAIRS

        rows = result['tables'][PAIRS]
        for label, color in (('청소 전', accent), ('청소 후', '#b96d36')):
            figure.add_scatter(x=list(range(1, len(rows)+1)), y=[r[label+' (µg/m³)'] for r in rows],
                               mode='markers', name=label, marker_color=color, customdata=[r['도로'] for r in rows],
                               hovertemplate=label+' %{customdata} · %{y:.2f} µg/m³<extra></extra>')
        x_title = '공개 측정 구간 순서'
        st.caption('PM10 · 같은 구간의 청소 전후 측정')
    figure.update_layout(legend=dict(orientation='h', y=1.15))
    _show(figure, 'cw_model_road_chart', 'µg/m³', x_title=x_title, legend=True)
