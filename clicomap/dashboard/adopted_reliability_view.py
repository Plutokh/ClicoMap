"""Compare the adopted forecast with observations from a later period."""
import pandas as pd
import streamlit as st

from clicomap.data_access.pm_outlook_local import load_local_holdout
from clicomap.data_access.pm_outlook_seasonal import load_summer
from clicomap.reporting.outlook_validation import monthly_csv, threshold_summary


DISTRICTS = {'41115': '수원 팔달구', '47130': '경주'}


def extension_scores(evaluation, may, names):
    rows = []
    unavailable = []
    if may is not None:
        try:
            summer = load_summer(may[0], may[1])
            seoul = pd.concat([may[0], summer], ignore_index=True)
            rows.append(dict(region='서울 25개 구', **threshold_summary(seoul)))
        except (OSError, ValueError, KeyError, TypeError):
            unavailable.append('서울 25개 구')
    else:
        unavailable.append('서울 25개 구')
    try:
        local, _, _ = load_local_holdout(evaluation)
    except (OSError, ValueError, KeyError, TypeError):
        unavailable.extend(DISTRICTS.values())
    else:
        for code, fallback in DISTRICTS.items():
            region = local.loc[local.region.eq(code)]
            rows.append(dict(region=names.get(code, fallback), **threshold_summary(region)))
    return rows, unavailable


def render_extension(evaluation, may, names):
    choices = ('5~7월 검증', '8~10월 경주 검증', '8~10월 서울 강수 민감도')
    period = st.segmented_control('추가 평가 기간', choices, default=choices[0], required=True,
                                  label_visibility='collapsed', key='adopted_extension_period')
    if period != choices[0]:
        from .adopted_autumn_view import render

        render('gyeongju' if period == choices[1] else 'seoul', evaluation, names)
        return
    st.caption('2026년 5~7월 · 이전 평가와 겹치지 않는 기간에 같은 다음날 예측 모형을 적용했습니다.')
    rows, unavailable = extension_scores(evaluation, may, names)
    if unavailable:
        st.info(f'검증 자료를 열 수 없는 지역 · {", ".join(unavailable)}')
    if not rows:
        return
    st.dataframe([
        {'지역': row['region'], '예측·관측 짝': f'{row["observed"]:,}건',
         '평균 절대오차 (µg/m³)': f'{row["mae"]:.2f}' if row['observed'] else '유효 관측 없음',
         '전체 범위 포함': f'{row["within"]/row["observed"]:.1%}' if row['observed'] else '유효 관측 없음',
         '짝 중 35 초과 관측': f'{row["high"]}건 · {row["high_dates"]}일',
         '35 초과 범위 포함': f'{row["high_within"]}/{row["high"]}건' if row['high'] else '해당 관측 없음',
         '35 초과 중심 포착': f'{row["high_point"]}/{row["high"]}건' if row['high'] else '해당 관측 없음'}
        for row in rows
    ], hide_index=True, width='stretch')
    st.caption('확정 전 관측을 사용했습니다. 서울의 여러 구에서 같은 날 35 µg/m³를 초과하면 날짜는 한 번만 셉니다.')
    details, export = st.columns([1, 2], vertical_alignment='center')
    with details.popover('관측 기준과 일별 자료'):
        st.write('서울은 서울시 정수 일평균, 수원·경주는 에어코리아 시간 자료의 일평균입니다. '
                 '서울의 포함률은 25개 구 관측 건수 기준입니다.')
        st.write('일별 관측과 예상 범위는 「지역별 관측 대조」와 「서울 월별 대조」에서 확인할 수 있습니다.')
    export.download_button('5~7월 검증 집계 CSV', monthly_csv(rows), 'adopted-outlook-may-july-validation.csv',
                           'text/csv', key='adopted_extension_csv', on_click='ignore')
