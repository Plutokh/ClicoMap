"""Nonlinear observed-input candidates, with tail limitations kept visible."""
from hashlib import sha256
import json

import streamlit as st
from clicomap.data_access.paths import REPOSITORY
from .forecast_input_labels import LABELS,SHORT_LABELS

DIRECTORY=REPOSITORY/'data/observed_quantile/2026-11-04'


@st.cache_data(max_entries=2,show_spinner=False)
def _load(signature):
    from clicomap.research_validation.observed_quantile_evidence import load
    return load(DIRECTORY)


def evidence():
    paths=[p for p in DIRECTORY.iterdir() if p.is_file()]
    paths.extend(REPOSITORY/p for p in ['clicomap/research_validation/observed_quantile_evidence.py','clicomap/research_validation/pm_autoregressive.py'])
    return _load(tuple((str(p),sha256(p.read_bytes()).hexdigest()) for p in sorted(paths)))


def render(period):
    result=evidence();metrics=result['study']['metrics'][period];rows=[]
    for name,label in LABELS.items():
        m=metrics[name+'_cqr'];rows.append({'입력':label,'평균오차':round(m['mae'],2),'고농도 편향':round(m['high_bias'],2),
            'P80 초과 포함':f"{m['high_hits']}/{m['high_n']}",'구간 점수':round(m['interval_score'],2),'평균 폭':round(m['width'],2)})
    st.dataframe(rows,height=160,row_height=22,hide_index=True,width='stretch')
    note,details=st.columns([5,1]);m=metrics['pm_only_cqr'];label={'2025':'2025년','2026_Jan_Apr':'2026년1~4월','2026_May_Oct':'2026년5~10월 · 잠정'}[period]
    note.caption(label+f" · 서울25구 · P80 초과 {m['high_n']}건/{m['high_event_dates']}일. 경량 비선형 모형의 범위 보정 후 비교입니다. 평균오차가 좋아져도 고농도 포함은 악화할 수 있어 기본 모형은 유지합니다.")
    with details.popover('후보 근거',width='stretch'):
        tabs=st.tabs(['방법·한계','오차 비교']+(['비용'] if 'runtime' in result else [])+['기록 저장'])
        method,uncertainty=tabs[:2];record=tabs[-1]
        with method:
            st.write('PM의 과거 값·달력·지역에 NO₂·CO·O₃와 온도·이슬점·기압·풍속의 이전 값·3/7일 평균·변화를 추가했습니다. 고정한 비선형 분위수 부스팅 설정으로2024년6월까지 학습하고, 하반기 자료로 범위를 별도 보정했습니다.')
            st.write('같은 날짜·지역을 모두 유지했습니다. 기상은 서울 참조 지점 하나이며, 마지막 행은 가스와 기상 공개가48시간 늦는 가정입니다. 실제 자료 공개 시각은 검증하지 못했습니다.')
            st.caption('목표일 이후 관측을 입력하지 않았고, 2025·2026 점수로 재학습 설정을 고르지 않았습니다. 이미 확인한 기간의 후향 비교이며 정책 농도반응·건강편익 모형이 아닙니다. Timestral 입력 검토와는 학습 방식이 다릅니다.')
        with uncertainty:
            value=result['bootstrap'][period]['gases']['metrics']['mae'];interval=value['ci95']
            st.write(f"가스 추가−PM 단독의 평균오차 차이 {value['point']:.3f}µg/m³, 95% 차이 구간 {interval[0]:.3f}~{interval[1]:.3f}입니다. 음수는 평균오차 감소입니다.")
            st.caption('같은 날짜의 모든 구를 함께7일 블록으로1000회 재표집했습니다. 이 차이 구간은 내일 농도의 예측구간이 아닙니다. 고농도 포함·구간 점수의 차이와 원시/보정 결과는 저장 기록에서 함께 볼 수 있습니다.')
        with record:
            st.download_button('경량 후보 검토 저장',json.dumps(result,ensure_ascii=False,indent=2),'observed-quantile-research.json','application/json',key='outlook_observed_quantile_json',on_click='ignore')
        if 'runtime' in result:
            with tabs[2]:
                rows=[]
                for name,label in LABELS.items():
                    cost=result['runtime']['models'][name];rows.append({'입력':SHORT_LABELS[name],'중앙값(ms)':round(cost['median_ms'],2),'P95(ms)':round(cost['p95_ms'],2)})
                st.dataframe(rows,hide_index=True,width='stretch')
                st.caption('Timestral 입력 비교와 같은24개 지역·날짜를 새 CPU 실행3개에서 방법별216회 교차 측정했습니다. 경량 모형4스레드의 준비된 입력→3개 분위수 예측 시간입니다. 특성 생성·자료 조회·로딩·범위 보정·LLM·화면 시간은 제외합니다.')
