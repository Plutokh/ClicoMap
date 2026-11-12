"""Translate a dated observation comparison into user-facing evidence."""
from statistics import fmean

from clicomap.data_access import cheongju_incinerator as data
from clicomap.data_access import cheongju_incinerator_annual as annual_data


DAILY_TABLE = '청주 소각로 일별 공개 기록'
PAIR_TABLE = '청주 두 소각로의 같은 날 비교'
PAIR_DAYS_TABLE = '청주 요청 물질의 날짜별 대조'
COVERAGE_TABLE = '청주 소각로별 자료 범위'
ANNUAL_TABLE = '청주 두 소각로의 연간 처리량·유지관리비'
LIMIT = ('굴뚝 농도 차이는 같은 날짜의 관측입니다. 배출량을 구하려면 같은 시간의 배출가스 유량과 가동시간이 필요합니다. '
         '정책 감축량이나 비용효과는 시행일·운영일지·실제 지출과 비교 기준을 대조한 뒤 평가할 수 있습니다.')
ANNUAL_LIMIT = ('전국 폐기물 통계의 유지관리비는 두 소각로를 합한 연간 명목 금액입니다. '
                '톤당 비용은 같은 연도의 유지관리비를 처리량으로 나눴습니다. 호기별·일별 비용과 가동 조정 추가 지출에는 별도 장부가 필요합니다.')
PERMIT_LIMIT = '2021년의 시설명과 허가일 표기가 이후 원표와 달라, 2022년 이후와의 증감 계산에서 제외했습니다.'


def review(selection):
    evidence = data.summarize(selection)
    label, unit = data.MEASURES[selection['measure']]
    comparison = next((row for row in evidence['comparisons'] if row['key'] == selection['measure']), None)
    measures = selection.get('measures')
    coverage = evidence['coverage']
    summary = []
    if measures and (len(measures) < 2 or measures[0] != selection['measure'] or len(set(measures)) != len(measures)
                     or any(key not in data.MEASURES for key in measures)):
        raise ValueError('요청한 청주 굴뚝 농도 항목을 확인해 주세요.')
    if comparison and measures:
        by_measure = {row['key']: row for row in evidence['comparisons']}
        values = [f"{by_measure[key]['label']} 1호기 {by_measure[key]['furnace_1']:g}, "
                  f"2호기 {by_measure[key]['furnace_2']:g} {by_measure[key]['unit']}" for key in measures]
        summary.append(f"두 소각로의 같은 날 {comparison['days']}일 평균입니다. {' · '.join(values)}.")
    elif comparison:
        summary.append(f"두 소각로의 같은 날 {comparison['days']}일을 비교했습니다. {label} 평균은 "
                       f"1호기 {comparison['furnace_1']:g}, 2호기 {comparison['furnace_2']:g}{unit}입니다.")
    elif len(coverage) == 1 and coverage[0]['usable_days']:
        row = coverage[0]
        if measures:
            usable = [day for day in evidence['days'] if day['status'] == data.OBSERVED]
            values = [f"{data.MEASURES[key][0]} {round(fmean(day[key] for day in usable), 3):g} {data.MEASURES[key][1]}" for key in measures]
            summary.append(f"{row['furnace']}의 유효 관측 {row['usable_days']}일 평균입니다. {' · '.join(values)}.")
        else:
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
    if measures and tuple(selection['furnaces']) == data.FURNACES:
        by_date = {}
        for row in evidence['days']:
            day = by_date.setdefault(row['date'], {'날짜': row['date']})
            furnace = row['furnace']
            day[f'{furnace} 상태'] = row['status']
            for key in measures:
                name, unit = data.MEASURES[key]
                day[f'{furnace} {name} ({unit})'] = row[key]
        tables[PAIR_DAYS_TABLE] = list(by_date.values())
    return evidence, tables, summary


def annual_review(selection):
    rows = annual_data.series(selection['years'])
    table = [dict(연도=row['year'], 처리량_톤=row['treated_tonnes'], 유지관리비_백만원=row['maintenance_million_krw'],
                  톤당_유지관리비_원=row['maintenance_krw_per_tonne'], 공표_시설명=row['facility'], 공표_주소=row['address'],
                  공표_허가일=row['permit_date_as_reported'], 원표_행=row['row'],
                  비교_범위='두 호기 표기 일치' if row['comparable'] else '시설명·허가일 대조 필요', 출처=row['source'])
             for row in rows]
    summary = []
    if rows:
        last = rows[-1]
        summary.append(f"청주권 광역소각시설의 {last['year']}년 처리량은 {last['treated_tonnes']:,.1f}톤, "
                       f"유지관리비는 {last['maintenance_million_krw'] / 100:,.2f}억 원, 톤당 약 {last['maintenance_krw_per_tonne']:,}원입니다.")
        compared = [row for row in rows if row['comparable']]
        if len(compared) > 1:
            first, last = compared[0], compared[-1]
            growth = 100 * (last['treated_tonnes'] / first['treated_tonnes'] - 1)
            cost_change = last['maintenance_million_krw'] - first['maintenance_million_krw']
            cost_text = f'{cost_change:+,}백만원 변했습니다.' if cost_change else '공표값이 같습니다.'
            summary.append(f"{first['year']}년 대비 {last['year']}년 처리량은 {growth:+.1f}%이고, 유지관리비는 {cost_text}")
    missing = sorted(set(selection['years']) - {row['year'] for row in rows})
    if missing:
        names = ', '.join(map(str, missing))
        summary.append(f'청주의 {names}년 연간 처리량·유지관리비는 연결된 원표에서 확인하지 못했습니다.')
    return rows, table, summary
