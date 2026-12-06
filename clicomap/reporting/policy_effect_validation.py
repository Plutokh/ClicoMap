"""Reproduce fixed historical contrasts without promoting them to model defaults."""

import json
from hashlib import sha256
from math import isfinite
from statistics import mean, median

from clicomap.data_access import boryeong_shutdown, farm_interventions, paired_daily_pm25, road_cleaning_study, samcheonpo_shutdown
from clicomap.data_access.paths import DataPaths, REPOSITORY
from clicomap.planning.documents import fingerprint


KIND = 'policy_effect_validation'
PROTOCOL_PATH = REPOSITORY / 'data/policy_effect_validation/protocol.json'
CASE_NAMES = {
    'seoul-rotation': '서울 차량 2부제',
    'daejeon-cleaning': '대전 도로청소',
    'buyeo-recharge': '부여 액비순환',
}
PUBLIC_QUESTION = '실제 시행 사례의 정책 효과 검증을 보여줘.'


def _boryeong(question):
    protocol, evidence, outcome = boryeong_shutdown.load()
    case_id = boryeong_shutdown.CASE_ID
    period = ' ~ '.join(protocol['policy'])
    scored_rows = [row for row in outcome['daily'] if all(row[key] is not None for key in ('without', 'applied', 'observed'))]
    example = scored_rows[0]
    errors, placebo, effect = outcome['evaluation'], outcome['placebo'], outcome['effect']
    low, high = effect['placebo_sensitivity']
    title = boryeong_shutdown.TITLE
    unit = 'µg/m³'
    inputs = [
        _input('가동중단', f'{period} · 2기 · 합계 {sum(evidence["units_mw"]):,} MW', '산업부 발표와 환경부 사후평가 · 정격용량'),
        _input('배출 삭감', '총먼지 37 t · SOx 967 t · NOx 1,615 t', '국가 배출량과 TMS 기반 정부 4개월 집계'),
        _input('실제 대기 관측', '보령 대천2동 · 일 유효 관측 ≥18시간', '에어코리아 534481 확정 시간자료'),
        _input('미시행 농도 입력', '대전 유성·청주 흥덕·전주 덕진 평균과 보령 당일 기상',
               f'2018년 1–2월·7–9월 {outcome["fit_days"]}일 · 당일 ERA5'),
        _input('시행 농도 보정', f'3–4월 평균 잔차 {outcome["applied_shift"]:+.2f} {unit}', '5–6월 관측 제외'),
    ]
    scored_dates = {row['date'] for row in scored_rows}
    rows = [_row(row['date'], row['date'], row['without'], row['applied'], row['observed'],
                 scored=row['date'] in scored_dates) for row in outcome['daily']]
    stats = _stats(rows)
    limits = ('관측과 추정의 차이에는 다른 배출원, 대체발전, 계절 차이와 비교 지역으로의 유입이 섞일 수 있습니다. '
              '호기별 일별 발전량과 굴뚝 배출 원자료는 확인되지 않았습니다.')
    case = dict(id=case_id, title=title, endpoint='대기 PM2.5', scope='보령 대천2동 · 2018년 3–6월', period=period,
                unit=unit, style='shutdown', rows=rows, stats=stats, inputs=inputs, limits=limits,
                calculation=(f'{example["date"]} · max(0, 미시행 {example["without"]:.2f} '
                             f'{outcome["applied_shift"]:+.2f}) = 시행 추정 {example["applied"]:.2f} {unit} · '
                             f'관측 {example["observed"]:.2f} {unit}'),
                treated='비조치일 비교 지역·기상 회귀에 3~4월 관측 잔차 평균을 더해 5~6월 시행 농도를 추정합니다.',
                sources=[_link(source['label'], source['url']) for source in evidence['source_notices']],
                operation=evidence, analysis={key: outcome[key] for key in (
                    'fit_days', 'early_days', 'applied_shift', 'coefficients', 'evaluation', 'effect', 'placebo')},
                daily_inputs=outcome['daily'], periods={key: protocol[key] for key in (
                    'policy', 'baseline_fit', 'baseline_holdout', 'applied_fit', 'applied_holdout')},
                threshold=protocol['placebo']['detection_threshold_ug_m3'], source_sha256=outcome['inputs_sha256'])
    summary = (f'{title} · 발전기 2기 가동중단과 TMS 기반 배출 삭감이 확인됐습니다. '
               f'보령 대천2동의 5~6월 관측−미시행 추정은 평균 {effect["observed_minus_without"]:+.2f} {unit}입니다. '
               f'위약 민감도 {low:+.2f}~{high:+.2f} {unit}, '
               f'미시행 {len(placebo["windows"])}주 중 {placebo["false_positive_windows"]}주에서 감축처럼 보였습니다. '
               f'시행 보정 후 평균 절대오차는 {errors["applied"]["without"]:.2f} → {errors["applied"]["applied"]:.2f} {unit}였습니다. '
               '이 관측 비교로는 가동중단의 순효과를 분리하기 어렵습니다.')
    result = dict(kind=KIND, title=f'정책 효과 검증 · {title}', summary=summary,
                  inputs=[dict(label=item['label'], value=item['value'], unit='', basis='사례 입력', source=item['basis'])
                          for item in inputs],
                  metrics=[dict(label=label, value=round(stats[key], 2), unit=unit, basis='보령 대천2동 · 5~6월 독립 평가')
                           for key, label in (('without', '미시행 농도 추정'), ('applied', '시행 농도 추정'), ('observed', '실제 관측'))],
                  tables={}, rows=[], adapter_request=dict(question=question, fields={'validation_case': case_id}),
                  document=dict(version=protocol['version'], protocol_sha256=outcome['protocol_sha256'],
                                evaluation_scope='2018년 5~6월 독립 평가 · 위약은 10~12월 · 순효과 판단 보류',
                                sign_convention='관측−미시행 추정이 음수이면 관측 농도가 추정보다 낮습니다.',
                                method=case['treated'], source_snapshot={'sources': case['sources']},
                                data_versions={'비교 절차 SHA-256': outcome['protocol_sha256'],
                                               '일별 입력 SHA-256': outcome['inputs_sha256'], **outcome['sources_sha256']},
                                cases={case_id: case}, unavailable=[], selected=case_id), limitations=[limits])
    result['seal'] = fingerprint(result)
    return result


def _samcheonpo(question):
    spec, fact, report, daily, _ = samcheonpo_shutdown.load()
    case_id = samcheonpo_shutdown.CASE_ID
    first, last = spec['applied_holdout']
    rows = [_row(row['date'], row['date'], float(row['without']), float(row['wind_adjusted']), float(row['observed']))
            for row in daily if first <= row['date'] <= last
            and all(row[key] for key in ('without', 'wind_adjusted', 'observed'))]
    stats = _stats(rows)
    worked = rows[0]
    hours = next(row for row in daily if row['date'] == worked['period'])
    solo = report['daily']
    assessment = solo['holdout']
    calculation = (f"{worked['period']} · max(0, 미시행 {worked['without']:.2f} + "
                   f"({solo['wind_full_exposure_shift']:+.3f}) × {hours['aligned_hours']}/{hours['wind_hours']}) = "
                   f"{worked['applied']:.2f} µg/m³ · 관측 {worked['observed']:.2f}")
    limits = ('월 발전량과 정부의 기간 배출 집계는 다른 시간 단위의 근거입니다. '
              '일별 호기 발전량과 배출 질량은 미확보 상태이며, 이 농도 대조에서 순효과를 판단하기 어렵습니다.')
    emissions = fact['period_emission_reduction_tonnes']
    inputs = [
        _input('가동중단', '2018-03-01부터 2018-06-30까지 · 1·2호기', '정부 시행 발표'),
        _input('1·2호기 전력 생산량', '3·4·5·6월 호기별 0 MWh', '남동발전 월별 원장'),
        _input('기간 배출 감축', f"총먼지 {emissions['tsp']} t · SOₓ {emissions['sox']} t · NOₓ {emissions['nox']:,} t",
               '정부 TMS·국가 배출량 기반 산정'),
        _input('대기 관측', '통영 무전동·하동읍 확정 PM₂.₅', '에어코리아 시간 관측'),
        _input('풍향·농도 보정', f"3~4월 적합 · 풍향 계수 {solo['wind_full_exposure_shift']:+.3f} µg/m³",
               '발전소 기준 ERA5 바람 · 음수만 허용한 노출시간 보정'),
    ]
    reason = ('순천·진주·김해 PM₂.₅와 통영 기상으로 미시행 추정을 계산하고, '
              '대기 관측과 풍향을 이용해 5~6월을 따로 검증했습니다.')
    case = dict(id=case_id, title=f'{samcheonpo_shutdown.TITLE} · 보령과 비교', endpoint='대기 PM₂.₅',
                scope='통영 무전동·하동읍', period='2018-03-01 ~ 2018-06-30', unit='µg/m³', style='shutdown_comparison',
                rows=rows, stats=stats, inputs=inputs, limits=limits, calculation=calculation,
                sources=fact['source_notices'], treated=reason, source_sha256=report['ledgers']['daily.csv'])
    summary = (f"삼천포 1·2호기 발전량은 3~6월 호기별 매월 0 MWh였습니다. 5~6월 {assessment['days']}일의 "
               f"평균 절대오차는 보정 전 {assessment['mae']['without']:.2f}, 고정 보정 {assessment['mae']['fixed']:.2f}, "
               f"풍향 보정 {assessment['mae']['wind_adjusted']:.2f} µg/m³입니다. 보령과 같은 화면에서 비교했습니다. "
               '일별 발전·굴뚝 질량은 미확보 상태입니다.')
    result = dict(kind=KIND, title=case['title'], summary=summary,
                  inputs=[dict(label=item['label'], value=item['value'], unit='', basis='사례 입력', source=item['basis'])
                          for item in inputs],
                  metrics=[dict(label=label, value=round(assessment['mae'][key], 2), unit=case['unit'],
                                basis=f"통영 무전동 · 동일 평가 {assessment['days']}일") for key, label in
                           (('without','보정 전 MAE'), ('fixed','고정 보정 MAE'), ('wind_adjusted','풍향 보정 MAE'))],
                  tables={}, rows=[], adapter_request=dict(question=question, fields={'validation_case': case_id}),
                  document=dict(version=spec['version'], protocol_sha256=report['protocol_sha256'],
                                evaluation_scope='2018년 5~6월 독립 검증', sign_convention='MAE가 작을수록 관측에 가까운 추정',
                                method=reason, source_snapshot={'sources': case['sources']},
                                data_versions=report['ledgers'],
                                cases={case_id: case}, unavailable=[], selected=case_id), limitations=[limits])
    result['seal'] = fingerprint(result)
    return result


def _link(title, url):
    return dict(title=title, url=url)


def _input(label, value, basis):
    return dict(label=label, value=value, basis=basis)


def _row(label, period, without, applied, observed, *, reference=None, scored=True):
    for value in (without, applied, observed, reference):
        if value is not None and (not isfinite(value) or value < 0):
            raise ValueError('검증 농도·배출값의 단위와 범위를 확인하세요.')
    if scored and any(value is None for value in (without, applied, observed)):
        raise ValueError('평가 행에서 추정 또는 관측이 누락되었습니다.')
    return dict(label=label, period=period, without=without, applied=applied,
                observed=observed, reference=reference, scored=scored)


def _stats(rows):
    scored = [row for row in rows if row['scored']]
    errors = [row['applied'] - row['observed'] for row in scored]
    contrasts = [row['reference'] - row['observed'] for row in scored if row['reference'] is not None]
    return dict(n=len(scored), without=mean(row['without'] for row in scored), applied=mean(row['applied'] for row in scored),
                observed=mean(row['observed'] for row in scored), modeled_reduction=mean(row['without']-row['applied'] for row in scored),
                original_mae=mean(abs(row['without']-row['observed']) for row in scored),
                mae=mean(map(abs, errors)), bias=mean(errors),
                observed_contrast=mean(contrasts) if len(contrasts) == len(scored) else None)


def _seoul(spec):
    paths = DataPaths(REPOSITORY / 'clicomap/data', DataPaths.from_environment().output_root)
    case = paired_daily_pm25.load_rotation_case(paths)
    count, records = paired_daily_pm25.rotation_average(case)
    if list(case['issued_days']) != spec['evaluation_dates'] or [r['date'] for r in records] != spec['context_dates']:
        raise ValueError('서울 시행일·관측 기간이 고정한 평가 범위와 다릅니다.')
    rows = [_row(r['date'], r['date'], r['base'], r['applied'], r['observed'],
                 scored=r['date'] in spec['evaluation_dates']) for r in records]
    first = next(r for r in rows if r['scored'])
    quiet = [r for r in rows if not r['scored']]
    quiet_mae = mean(abs(r['without'] - r['observed']) for r in quiet)
    source = case['source']
    return dict(rows=rows, style='timeline', period='2018-01-13 ~ 2018-01-18',
                scope=f'{count}개 공통 자치구의 실제 조치일 3일 평균',
                inputs=[_input('공통 자치구', f'{count} / {len(case["districts"])}개', '각 날짜에 유효 관측 18시간 이상'),
                        _input('평가 날짜', ', '.join(spec['evaluation_dates']), '공식 조치 기록'),
                        _input('차량 운행·배출 감소율', f'{case["assumed_vehicle_reduction"]:.0%}', '한국환경연구원 모의 가정'),
                        _input('비조치일 기준 모의 MAE', f'{quiet_mae:.2f} µg/m³', '기간 맥락 · 비교 대조군으로 쓰지 않음')],
                calculation=f"{first['label']} · 미적용 {first['without']:.3f} + 모의 변화 {first['applied']-first['without']:+.3f} = 적용 {first['applied']:.3f} µg/m³",
                sources=[_link('한국환경연구원 · 기준 및 2부제 모의 표 2-54·2-57', source['report']),
                         _link('에어코리아 · 최종 확정 관측', source['observation']),
                         *(_link('공식 조치 기록 '+date, url) for date, url in zip(spec['evaluation_dates'], source['notices'], strict=True))])


def _daejeon(spec):
    study = road_cleaning_study.read(road_cleaning_study.PATH)
    measurements = study['measurements']
    day = spec['evaluation_date']
    eligible = [r for r in measurements if r['province'] != '대전' and r['date'] < day and r['vehicle'] == '분진흡입']
    selected = sorted((r for r in measurements if r['province'] == '대전' and r['district'] == '유성구' and
                       r['date'] == day and r['vehicle'] == '분진흡입'), key=lambda r: r['row'])
    if (not eligible or [r['row'] for r in selected] != spec['evaluation_rows'] or
            any(not isfinite(r['before']) or r['before'] <= 0 or not isfinite(r['after']) or r['after'] < 0
                for r in eligible + selected)):
        raise ValueError('도로 청소 관측의 지역·기간 또는 농도 범위가 다릅니다.')
    ratio = median(r['after'] / r['before'] for r in eligible)
    rows = [_row(r['road'], day, r['before'], r['before'] * ratio, r['after'], reference=r['before']) for r in selected]
    example = rows[1]
    return dict(rows=rows, style='sites', period=day, scope='2022년 3월 15일 · 유성구 4구간 평균',
                contrast_label='실제 청소 전−후 관측 차이', reference_label='청소 전 관측',
                inputs=[_input('평가 구간', ', '.join(r['road'] for r in selected), '붙임 2 · 대전 유성구'),
                        _input('참고 구간', f'{len(eligible)}개', '대전 외 시도·같은 차종·평가일 이전'),
                        _input('참고 구간 원표 행', ', '.join(str(r['row']) for r in eligible), '환경부 붙임 2'),
                        _input('청소 후/전 비율 중앙값', f'{ratio:.6f}', '참고 구간에서만 산출')],
                calculation=f"{example['label']} · 전 농도 {example['without']:g} × {ratio:.6f} ≈ 적용 {example['applied']:.2f} µg/m³",
                sources=[_link('환경부·한국환경공단 · 집중관리도로 청소 전후 (붙임 2)', study['source']['url'])])


def _buyeo(spec):
    dataset = farm_interventions.load_farm_interventions()
    records = {case['id']: case for case in dataset['records']['cases']}
    fall, summer = (records[spec[key]] for key in ('training_record', 'evaluation_record'))
    if (fall['context']['dates'][-1] >= summer['context']['dates'][0] or
            any(case['kind'] != 'daily' or case['original_hours_per_unit'] != 24 or
                case['original_unit'] != spec['unit'] or case['control_mean'] <= 0 for case in (fall, summer))):
        raise ValueError('부여의 평가 기간 또는 돈방 일평균 단위가 다릅니다.')
    ratio = fall['treatment_mean'] / fall['control_mean']
    period = ' ~ '.join(summer['context']['dates'])
    rows = [_row('2017년 가을 참고', ' ~ '.join(fall['context']['dates']), None, None, fall['treatment_mean'],
                 reference=fall['control_mean'], scored=False),
            _row('2018년 여름 평가', period, summer['control_mean'], summer['control_mean'] * ratio,
                 summer['treatment_mean'], reference=summer['control_mean'])]
    manifest = {item['id']: item for item in dataset['manifest']['sources']}
    return dict(rows=rows, style='campaigns', period=period, scope='2018년 7월 여름 현장 적용 · 기간평균',
                contrast_label='실제 비교−처리 돈방 관측 차이', reference_label='미적용 비교 돈방 관측',
                inputs=[_input('가을 비교/처리 돈방', f"{fall['control_mean']:g} / {fall['treatment_mean']:g} g/두/일", '가을 논문 일평균'),
                        _input('여름 비교 돈방 입력', f"{summer['control_mean']:g} g/두/일", '동기간 실제 비교 돈방'),
                        _input('여름 관측 표본', f"비교 {summer['control_n']}일 · 처리 {summer['treatment_n']}일", '돈방 반복은 각 1개')],
                calculation=f"{summer['control_mean']:g} × ({fall['treatment_mean']:g} ÷ {fall['control_mean']:g}) = {rows[1]['applied']:.2f} g/두/일",
                sources=[_link('2017년 가을 현장 연구 · 일평균 표', manifest[fall['source_id']]['canonical_url']),
                         _link('2018년 여름 현장 연구 · 일평균 표', manifest[summer['source_id']]['canonical_url'])])


def amount(value, unit):
    return f'{abs(value):.2f} {unit}'


def direction(value):
    return '감소' if value > 0 else '증가' if value < 0 else '변화 없음'


def effect_text(value, unit):
    return f'{amount(value, unit)} {direction(value)}'


def finding(case):
    stats, unit = case['stats'], case['unit']
    if case['id'] == 'seoul-rotation':
        return (f"적용 모의 평균 절대오차 {stats['mae']:.2f} {unit} · "
                f"미적용 모의 {stats['original_mae']:.2f} {unit}")
    label = case['contrast_label']
    return (f'{label} {effect_text(stats["observed_contrast"], unit)} · '
            f'적용 추정 평균 절대오차 {stats["mae"]:.2f} {unit}')


def verdict(case):
    stats = case['stats']
    if case['id'] == 'seoul-rotation':
        gap = stats['mae'] - stats['original_mae']
        difference = '더 컸습니다' if gap > 0 else '더 작았습니다' if gap < 0 else '같았습니다'
        return f'적용 모의의 관측 오차가 미적용 모의보다 {difference}.'
    if direction(stats['modeled_reduction']) != direction(stats['observed_contrast']):
        return '추정과 관측의 변화 방향이 달랐습니다.'
    return '추정과 관측의 변화 방향이 같았습니다.'


def build(question, selected=None):
    if selected == boryeong_shutdown.CASE_ID:
        return _boryeong(question)
    if selected == samcheonpo_shutdown.CASE_ID:
        return _samcheonpo(question)
    if selected is not None and selected not in CASE_NAMES:
        raise ValueError('지원하는 실제 시행 사례를 선택해 주세요.')
    content = PROTOCOL_PATH.read_bytes()
    protocol = json.loads(content)
    loaders = {'seoul-rotation': _seoul, 'daejeon-cleaning': _daejeon, 'buyeo-recharge': _buyeo}
    if (protocol['version'] != 'public-policy-effect-replay-v1' or
            [item['id'] for item in protocol['cases']] != list(CASE_NAMES)):
        raise ValueError('정책 효과 검증의 고정 절차를 확인하세요.')
    cases = {}
    unavailable = []
    for spec in protocol['cases']:
        case_id = spec['id']
        try:
            if sha256((REPOSITORY / spec['source_file']).read_bytes()).hexdigest() != spec['source_sha256']:
                raise ValueError('보존 원장 해시 불일치')
            data = loaders[case_id](spec)
        except (OSError, KeyError, TypeError, ValueError):
            unavailable.append(case_id)
            continue
        cases[case_id] = {**spec, **data, 'stats': _stats(data['rows'])}
    if not cases or (selected is not None and selected not in cases):
        raise ValueError('요청한 사례의 보존 원장이나 고정한 범위를 확인할 수 없습니다.')
    chosen = cases[selected or next(iter(cases))]
    stats, unit = chosen['stats'], chosen['unit']
    summary = (f"{chosen['title']} · {chosen['scope']}. 미적용 기준 대비 적용 추정 {effect_text(stats['modeled_reduction'], unit)}. "
               f"{verdict(chosen)} {finding(chosen)}. {chosen['limits']}")
    metrics = [dict(label=label, value=round(stats[key],2), unit=unit, basis=chosen['scope']) for key,label in
               (('without','미적용 추정'), ('applied','적용 추정'), ('observed','실제 관측'), ('mae','적용 추정 평균 절대오차'))]
    inputs = [dict(label='평가할 실제 사례',value=chosen['title'],unit='',basis='고정 비교 범위',source=chosen['scope']),
              *(dict(label=row['label'],value=row['value'],unit='',basis='고정 비교 입력',source=row['basis']) for row in chosen['inputs'])]
    protocol_hash = sha256(content).hexdigest()
    result = dict(kind=KIND, title=f"정책 효과 검증 · {chosen['title']}", summary=summary,
                  inputs=inputs, metrics=metrics, tables={}, rows=[],
                  adapter_request=dict(question=question, fields={'validation_case': selected}),
                  document=dict(version=protocol['version'], protocol_sha256=protocol_hash,
                                evaluation_scope=protocol['evaluation_scope'], sign_convention=protocol['sign_convention'],
                                method=chosen['treated'], source_snapshot={'sources': chosen['sources']},
                                data_versions={'비교 절차 SHA-256': protocol_hash, '사례 원장 SHA-256': chosen['source_sha256']},
                                cases=cases, unavailable=unavailable, selected=chosen['id']),
                  limitations=[chosen['limits'], protocol['evaluation_scope']])
    result['seal'] = fingerprint(result)
    return result


def validate_result(result):
    request = result['adapter_request']
    if build(request['question'], request['fields']['validation_case']) != result:
        raise ValueError('보존한 시행 사례와 비교 결과가 일치하지 않습니다.')
