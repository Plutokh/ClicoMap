"""Observed-input research next to the unchanged historical demo outlook."""
from hashlib import sha256
import json

import streamlit as st
from clicomap.data_access.paths import REPOSITORY
from .forecast_input_labels import LABELS,SHORT_LABELS

DIRECTORY=REPOSITORY/'data/timestral_covariates/2026-11-04'


@st.cache_data(max_entries=2,show_spinner=False)
def _load(signature):
    from clicomap.research_validation.covariate_evidence import load
    return load(DIRECTORY)


def evidence():
    paths=[p for p in DIRECTORY.iterdir() if p.is_file()]
    paths.extend(REPOSITORY/p for p in ['clicomap/research_validation/covariate_evidence.py',
        'clicomap/research_validation/pm_autoregressive.py','clicomap/research_validation/timestral_covariate_inputs.py'])
    return _load(tuple((str(p),sha256(p.read_bytes()).hexdigest()) for p in sorted(paths)))


def render(period):
    result=evidence();metrics=result['study']['metrics'][period];tails=result['tails'][period];rows=[]
    for name,label in LABELS.items():
        m=metrics['fixed_'+name];tail=tails['fixed_'+name]
        rows.append({'입력':label,'P80 초과 포함':f"{m['high_hits']}/{m['high_n']}",'구간 점수':round(m['interval_score'],2),'평균 폭':round(m['width'],2),
            '35 초과 포함':f"{tail['over35_hits']}/{tail['over35_n']}"})
    st.dataframe(rows,height=160,row_height=22,hide_index=True,width='stretch')
    note,details=st.columns([5,1]);m=metrics['fixed_pm_only']
    label={'2025':'2025년','2026_Jan_Apr':'2026년1~4월','2026_May_Oct':'2026년5~10월 · 잠정'}[period]
    center='중심=전일 PM 대용값' if period=='2026_May_Oct' else '기존 중심 유지'
    text=label+f" · 서울25구 · P80 초과 {m['high_n']}건/{m['high_event_dates']}일 · {center}. 원시 범위의 후향 비교이며 구간 점수는 낮을수록 양호합니다. 공개 지연은 가정이며 기본 전망은 유지합니다."
    if period=='2026_May_Oct':text+=' 35µg/m³ 초과25건은 같은1일이며 모두 범위 밖이었습니다.'
    note.caption(text)
    with details.popover('입력 근거',width='stretch'):
        inputs,points,cost,record=st.tabs(['자료·한계','중심 예측','계산비용','기록 저장'])
        with inputs:
            st.write('직전96일 PM에 과거 NO₂·CO·O₃ 또는 온도·이슬점·기압·풍속을 추가했습니다. 원래 Timestral28M 가중치는 고정했고, 목표일 관측·기상을 입력하지 않았습니다.')
            st.write('기상은 NOAA 서울 참조 지점 하나입니다. UTC 하루의 종료 시각을 KST 예측 시점과 맞췄으며, 구별 기상이나 당시 실제 공개 시각을 검증한 자료는 아닙니다. 48시간 지연 조건은 가스와 기상을 함께 늦춘 가정입니다.')
            st.caption('2026년 가스·여름가을 PM은 잠정자료입니다. 이미 검토한2025·2026 기간의 후향 비교이며, 같은 날짜 여러 구는 독립 사건이 아닙니다. 건강편익·정책 인과효과 검증과 구분합니다.')
            if period=='2026_May_Oct':st.caption('이 기간의 고정 중심은 전일 PM 대용값입니다. 새 기상 입력은 Timestral의 범위에만 추가한 비교이며, 기존 기상 기반 중심 모형과의 직접 비교가 아닙니다.')
        with points:
            table=[]
            for name,label in LABELS.items():
                m=metrics['native_'+name]
                table.append({'입력':SHORT_LABELS[name],'평균오차':round(m['mae'],2),'고농도 편향':round(m['high_bias'],2)})
            st.dataframe(table,hide_index=True,width='stretch')
            st.caption('Timestral 자체 중앙값입니다. 음의 고농도 편향은 과소예측입니다. 본문 표의 고정 중심과 구분하며, 단위는 µg/m³입니다. 원시·2024년 하반기 자료로 보정한 범위의 전체 지표는 저장 기록에서 확인할 수 있습니다.')
        with cost:
            table=[]
            for name,label in LABELS.items():
                m=result['runtime']['models'][name];table.append({'입력':SHORT_LABELS[name],'중앙값(ms)':round(m['median_ms'],2),'P95(ms)':round(m['p95_ms'],2)})
            st.dataframe(table,hide_index=True,width='stretch')
            st.caption('같은24개 입력·새 CPU 실행3개에서 방법별216회 교차 측정했습니다. 준비된 모델의 전체 예측 비용이며 자료 조회·로딩·LLM·화면 시간은 제외합니다. 현재 데모는 보관한 과거 예측을 표시합니다.')
        with record:
            st.write('세 기간의 입력 규칙·관측 출처·원시/보정 범위·점수·고농도·비용 비교를 함께 저장합니다.')
            st.download_button('기상·가스 입력 검토 저장',json.dumps(result,ensure_ascii=False,indent=2),'timestral-observed-inputs-research.json','application/json',key='outlook_covariate_json',on_click='ignore')
