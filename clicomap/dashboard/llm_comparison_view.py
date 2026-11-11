"""Show one fixed, answer-blind forecast trial and its first actual external reply."""
import csv
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st

from .theme import style_fig


DATA = Path(__file__).resolve().parents[2]/'data/model_comparison/2026-11-11'
LABELS = {'chatgpt_web': 'ChatGPT 웹 Default', 'timestral_pm': 'Timestral 28M 단독', 'persistence': '직전 관측 유지'}


@st.cache_data(show_spinner=False)
def load():
    manifest = json.loads((DATA/'manifest.json').read_text(encoding='utf-8'))
    bodies = {name: (DATA/name).read_text(encoding='utf-8') for name in manifest}
    if any(sha256(body.encode()).hexdigest() != manifest[name] for name, body in bodies.items()):
        raise ValueError('보관한 외부 답안과 비교 자료의 식별값을 확인하지 못했습니다.')
    return dict(packet=json.loads(bodies['input-packet.json']), truth=json.loads(bodies['scoring-key.json']),
                replies=json.loads(bodies['external-replies.json']), report=json.loads(bodies['comparison.json']),
                protocol=json.loads(bodies['protocol.json']), receipt=json.loads(bodies['chatgpt-receipt.json']),
                downloads=bodies)


def case_rows(evidence):
    rows = []
    for key, value in evidence['truth']['cases'].items():
        predictions = dict(value['local'], **{model: reply['predictions'][key] for model, reply in evidence['replies'].items()})
        rows.append(dict(case_id=key, region=value['region'], date=value['date'], observed=value['observed'], **predictions))
    return rows


def export(evidence):
    rows = case_rows(evidence)
    stream = StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode('utf-8-sig')


def case_figure(evidence, key):
    values = next(row['pm25'] for row in evidence['packet']['cases'] if row['case_id'] == key)
    row = next(row for row in case_rows(evidence) if row['case_id'] == key)
    chart = go.Figure()
    chart.add_scatter(x=list(range(-95, 1)), y=values, name='입력 관측', mode='lines+markers',
                      marker=dict(size=3), connectgaps=False, line=dict(color='#69868e'))
    for model, color, symbol in [('timestral_pm', '#35745e', 'circle'), ('persistence', '#ad7d38', 'square'),
                                  ('chatgpt_web', '#7567a5', 'triangle-up')]:
        chart.add_scatter(x=[1], y=[row[model]], name=LABELS[model], mode='markers',
                          marker=dict(color=color, size=10, symbol=symbol))
    chart.add_scatter(x=[1], y=[row['observed']], name='실제 다음날', mode='markers',
                      marker=dict(color='#29343a', size=10, symbol='diamond'))
    chart.add_hline(y=evidence['protocol']['high_threshold'], line_dash='dot', line_color='#b07756')
    chart.update_layout(height=170, yaxis_title='PM2.5 (µg/m³)', margin=dict(l=5, r=5, t=15, b=5),
                        legend=dict(orientation='h', y=1.28), xaxis=dict(range=[-14, 1.8], title='예측일 전날 = 0'))
    return style_fig(chart)


def render():
    try:
        evidence = load()
    except (OSError, ValueError) as exc:
        st.info(str(exc))
        return
    report = evidence['report']
    st.caption('6개 지역의 고정한 24문항 · 동일한 96일 PM2.5 배열로 다음날을 예측 · ChatGPT 실제 웹 답안 1회')
    display = st.segmented_control('비교 보기', ('전체 점수', '문항별 대조'), default='전체 점수', required=True,
                                   label_visibility='collapsed')
    if display == '문항별 대조':
        choices, scope = st.columns([3, 1])
        high_only = scope.checkbox('고농도일만')
        rows = case_rows(evidence)
        if high_only:
            rows = [row for row in rows if row['observed'] > evidence['protocol']['high_threshold']]
        by_key = {row['case_id']: row for row in rows}
        regions = evidence['protocol']['regions']
        key = choices.selectbox('비교 문항', list(by_key),
                                format_func=lambda item: f'{item} · {regions[by_key[item]["region"]]} · {by_key[item]["date"]}')
        st.plotly_chart(case_figure(evidence, key), theme=None, width='stretch', key='cw_llm_comparison_case',
                        config={'displayModeBar': False})
        row = by_key[key]
        st.caption(f'실제 {row["observed"]:.2f} · ' + ' · '.join(f'{LABELS[model]} {row[model]:.2f}' for model in LABELS) + ' µg/m³')
        st.caption('입력 시계열의 최근 14일과 예측일을 확대해 표시했습니다. 지역·날짜·다음날 관측은 외부 질문에서 숨겼습니다.')
    else:
        scores = []
        for model, values in sorted(report['results'].items(), key=lambda pair: pair[1]['matched']['mae']):
            metrics = values['matched']
            scores.append({'예측 방식': LABELS[model], '응답 문항': values['answered'],
                           '평균오차 (µg/m³)': round(metrics['mae'], 2), '평균 편향 (µg/m³)': round(metrics['bias'], 2),
                           '고농도 놓침': f'{metrics["high_missed"]}/{metrics["high_days"]}',
                           '평상시 오탐': f'{metrics["ordinary_false_alarms"]}/{metrics["cases"]-metrics["high_days"]}'})
        st.dataframe(scores, hide_index=True, width='stretch')
        st.caption('평균오차는 작을수록, 평균 편향은 0에 가까울수록 좋습니다. 음수 편향은 과소예측입니다. 고농도 기준은 관측 35µg/m³ 초과입니다.')
        st.caption('이 24문항에서는 ChatGPT의 평균오차가 가장 작았습니다. 고농도일 6건 중 ChatGPT와 Timestral은 각각 5건을 놓쳤습니다.')
    with st.popover('실험 조건과 원본'):
        st.write('2026년 1~4월 매월 15일과 여섯 지역을 점수를 보기 전에 정했습니다. '
                 '모든 입력은 익명 사례 번호와 96일 관측 배열입니다. 정답과 기존 예측은 별도 보관한 뒤 채점했습니다.')
        st.write('ChatGPT 웹의 비로그인 Default 응답을 첫 시도에서 보존했습니다. 내부 모델 버전은 화면에서 공개되지 않았습니다. '
                 '질문에는 검색·외부 도구 사용 금지를 명시했습니다.')
        st.write('문항별 입력이 겹치고 같은 날짜의 지역들이 연관되어 있습니다. 표본은 24건이고 고농도일은 6건입니다. '
                 '전체 서비스의 정책효과·건강편익이나 다른 기간의 성능은 별도 검증이 필요합니다.')
        st.write('비교표의 Timestral은 단독 시계열 예측입니다. ClicoMap의 정책 계산과 다른 예측 방식의 성능은 각각의 검증 결과로 확인합니다.')
        st.caption('Claude 비교는 연결 준비 후 같은 입력으로 진행합니다.')
        st.download_button('외부에 보낸 익명 입력 JSON', evidence['downloads']['input-packet.json'],
                           'llm-comparison-blind-input.json', 'application/json', on_click='ignore')
        st.download_button('실제 ChatGPT 원본 답안', evidence['downloads']['chatgpt-raw.txt'],
                           'chatgpt-first-web-reply.txt', 'text/plain', on_click='ignore')
        st.download_button('문항별 관측·예측 CSV', export(evidence), 'llm-comparison-observed-predicted.csv',
                           'text/csv', on_click='ignore')
