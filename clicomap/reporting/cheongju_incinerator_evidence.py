"""Translate a dated observation comparison into user-facing evidence."""
from clicomap.data_access import cheongju_incinerator as data


DAILY_TABLE = '청주 소각로 일별 공개 기록'
PAIR_TABLE = '청주 두 소각로의 같은 날 비교'
COVERAGE_TABLE = '청주 소각로별 자료 범위'
LIMIT = ('굴뚝 농도 차이는 같은 날짜의 관측입니다. 배출량을 구하려면 같은 시간의 배출가스 유량과 가동시간이 필요합니다. '
         '정책 감축량이나 비용효과는 시행일·운영일지·실제 지출과 비교 기준을 대조한 뒤 평가할 수 있습니다.')


def review(selection):
    evidence = data.summarize(selection)
    label, unit = data.MEASURES[selection['measure']]
    comparison = next((row for row in evidence['comparisons'] if row['key'] == selection['measure']), None)
    coverage = evidence['coverage']
    summary = []
    if comparison:
        summary.append(f"두 소각로의 같은 날 {comparison['days']}일을 비교했습니다. {label} 평균은 "
                       f"1호기 {comparison['furnace_1']:g}, 2호기 {comparison['furnace_2']:g}{unit}입니다.")
    elif len(coverage) == 1 and coverage[0]['usable_days']:
        row = coverage[0]
        summary.append(f"{row['furnace']}의 {label} 평균은 {row['measure_average']:g}{unit}입니다. "
                       f"농도를 비교할 수 있는 {row['usable_days']}일의 기록을 사용했습니다.")
    elif any(row['recorded_days'] for row in coverage):
        summary.append('선택 기간의 원자료는 아래에 표시했습니다. 농도 평균을 비교할 수 있는 날짜 쌍을 확보하지 못했습니다.'
                       if len(coverage) == 2 else '선택 기간에는 원자료가 있지만 농도 평균을 계산할 수 있는 날짜가 없습니다.')
    else:
        summary.append('선택 기간과 호기의 공개 일별 기록을 확보하지 못했습니다.')
    issues = [row for row in evidence['days'] if row['status'] in (data.ZERO_THROUGHPUT, data.ZERO_CONCENTRATIONS)]
    if issues:
        summary.append(f'처리량이 0이거나 농도 5종이 모두 0인 {len(issues)}건의 원값은 보존하고 농도 평균에서 제외했습니다.')
    if any(row['requested_days'] != row['recorded_days'] for row in coverage):
        summary.append('요청 기간 중 기록이 없는 날은 자료 범위 표에서 확인할 수 있습니다.')
    tables = {
        COVERAGE_TABLE: [dict(호기=row['furnace'], 요청일수=row['requested_days'], 자료_범위내_일수=row['covered_days'],
                              기록일수=row['recorded_days'], 범위내_기록_없음=row['no_record_days'],
                              처리량_0인_날=row['zero_throughput_days'], 양의_처리량에_농도_전부_0인_날=row['all_zero_concentration_days'],
                              공표_처리량_합계_톤=row['recorded_tonnes'] if row['recorded_days'] else None,
                              농도_집계일수=row['usable_days']) for row in coverage],
        PAIR_TABLE: [dict(지표=row['label'], 단위=row['unit'], 비교일수=row['days'],
                          호기1_평균=row['furnace_1'], 호기2_평균=row['furnace_2'],
                          일별_차이_중앙값_2호기_빼기_1호기=row['median_difference']) for row in evidence['comparisons']],
        DAILY_TABLE: [dict(날짜=row['date'], 호기=row['furnace'], 확인상태=row['status'], 처리량_톤=row['treated_tonnes'],
                           NOx_ppm=row['nox_ppm'], SOx_ppm=row['sox_ppm'], HCl_ppm=row['hcl_ppm'],
                           CO_ppm=row['co_ppm'], 먼지_mg_m3=row['dust_mg_m3']) for row in evidence['days']],
    }
    return evidence, tables, summary
