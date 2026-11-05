"""Historical fine-tuning evidence; does not replace the default forecast."""
from hashlib import sha256
import json

import streamlit as st
from clicomap.data_access.paths import REPOSITORY

DIRECTORY=REPOSITORY/'data/timestral_adaptation/2026-11-04'


@st.cache_data(max_entries=2,show_spinner=False)
def _load(signature):
    from clicomap.research_validation.adaptation_evidence import load
    return load(DIRECTORY)


def evidence():
    paths=[p for p in DIRECTORY.iterdir() if p.is_file()]
    paths.extend(REPOSITORY/p for p in ['clicomap/research_validation/adaptation_evidence.py','clicomap/research_validation/timestral_adaptation.py','clicomap/research_validation/pm_autoregressive.py'])
    signature=tuple((str(p),sha256(p.read_bytes()).hexdigest()) for p in sorted(paths))
    return _load(signature)


def render(period):
    result=evidence();study=result['study'];metrics=study['metrics'][period]
    rows=[]
    for name,label in [('fixed_original','기존 결합 범위'),('fixed_natural','출력부 학습'),('fixed_original_cqr','기존 + 범위 보정'),('fixed_natural_cqr','학습 + 범위 보정')]:
        m=metrics[name]
        rows.append({'방법':label,'평균오차':round(m['mae'],2),'고농도 포함':f"{m['high_hits']}/{m['high_n']}건",'구간 점수':round(m['interval_score'],2),'평균 폭':round(m['width'],2)})
    st.dataframe(rows,height=142,row_height=22,hide_index=True,width='stretch')
    left,right=st.columns([5,1])
    label={'2025':'2025년','2026_Jan_Apr':'2026년1~4월','2026_May_Oct':'2026년5~10월 · 잠정자료'}[period]
    m=metrics['fixed_original']
    note=label+f" · 서울25개 구 · P80초과 {m['high_n']}건/{m['high_event_dates']}일. 중심 농도는 유지했습니다. 고농도3배 학습은 선택 기간의 구간 점수 기준을 통과하지 못해 제외했고, 기본 모형도 유지합니다."
    if period=='2026_May_Oct':note+=' 35µg/m³ 초과 급상승25건(같은1일)은 모두 원시 범위 밖이었습니다.'
    left.caption(note)
    with right.popover('학습 근거',width='stretch'):
        method,events,record=st.tabs(['학습·한계','급상승·비용','기록 저장'])
        with method:
            st.write('학습2018–2023 → 모델 선택2024년 상반기 → 범위 보정2024년 하반기. 2025·2026 자료는 이전 연구에서 이미 확인한 기간으로, 새 독립 검증은 아닙니다. 한 날짜의 여러 구를 독립 고농도 사건으로 세지 않습니다.')
            st.write('표는 관측 건수를 합산한 지표입니다. 고농도는 지역별 과거 P80 초과이며, 평균오차와 폭·점수의 단위는 µg/m³입니다. 범위 보정의 효과와 미세조정의 효과를 구분하려고4개 방법을 함께 표시합니다.')
            if period=='2026_May_Oct':st.write('이 기간의 중심은 전일 농도 대용값입니다. 기상자료를 쓰는 기존 중심 모형과의 직접 비교가 아닙니다.')
            st.caption('학습은 Timestral의21개 분위수를 대상으로 했고, 기존 중심+분위수 차이 조합을 별도로 평가했습니다. 중심을 유지하므로 점예측 편향의 개선으로 설명하지 않습니다. 정책 인과효과·건강편익의 검증도 별도입니다.')
        with events:
            tail=[r for r in result['tails']['metrics'] if r['period']==period and r['threshold']=='35' and r['model']=='fixed_natural']
            if tail:
                t=tail[0];st.write(f"관측35µg/m³ 초과는 {t['event_cases']}건/{t['event_dates']}개 날짜이며, 학습한 원시 범위에 포함된 것은 {t['interval_hits']}건입니다. 전날35 이하에서 상승한 {t['onset_cases']}건 중 포함은 {t['onset_interval_hits']}건입니다.")
            cost=[]
            for name,label in [('original','원본'),('natural','출력부 학습')]:
                m=result['runtime']['models'][name];cost.append({'방법':label,'예측 중앙값(ms)':round(m['median_ms'],2),'P95(ms)':round(m['p95_ms'],2),'반복':m['requests']})
            st.dataframe(cost,hide_index=True,width='stretch')
            st.caption('같은24개 입력·새 프로세스3개에서 모델별216회를 교차 측정했습니다. CPU6스레드의 준비된 모델 추론이며 자료 조회·로딩·LLM·화면 시간은 제외합니다. 출력부 학습은 본체 계산을 재사용해 약9.5초였고, 별도 본체 결과 준비에는 약285초가 들었습니다.')
        with record:
            st.write('세 비교 기간의 조건·지표·고농도 기준·학습 선택·계산시간을 함께 저장합니다. 기본 전망은 유지한 연구 기록입니다.')
            st.download_button('미세조정 검토 기록 저장',json.dumps(result,ensure_ascii=False,indent=2),'timestral-adaptation-research.json','application/json',key='outlook_adaptation_json',on_click='ignore')
