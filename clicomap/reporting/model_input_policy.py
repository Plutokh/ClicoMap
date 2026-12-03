"""Explain how the active model fills, holds, and derives consequential inputs."""

from .worked_model import _n


def _entry(name, treatment, value, influence):
    return {'입력·변수': name, '처리 방식': treatment, '현재 적용': value, '어디에 작용하나': influence}


def _voc_material(doc, fields):
    from clicomap.assistant.voc_intake import VOLUME_FIELD, VOLUME_LABELS

    segment = doc['rows'][0]
    base, policy = (segment[side]['input_snapshot'] for side in ('base', 'policy'))
    result = doc['result']
    volume = base['basis'] == 'volume'
    quantity_unit, content_unit = ('L', 'g/L') if volume else ('kg', '질량%')
    divisor = '1,000' if volume else '100'
    shared_quantity = 'quantity' in fields and not {'base_quantity', 'policy_quantity'} & fields.keys()

    quantity = f"기준 {_n(base['quantity'])} · 대안 {_n(policy['quantity'])} {quantity_unit}"
    content = f"기준 {_n(base['content'])} · 대안 {_n(policy['content'])} {content_unit}"
    fractions = []
    air_reference = doc['reference_snapshot'].get('airborne_reference')
    for label, key, side in (('기준', 'base_airborne', base), ('대안', 'policy_airborne', policy)):
        fraction = side['airborne_pct']
        value = f'{_n(fraction)}%' if fraction is not None else '추가 확인'
        if air_reference and fraction is not None and fields.get(key) is None:
            value += ' (EPA AP-42 무방지 도장 가정)'
        fractions.append(f'{label} {value}')
    air_change = result['conditional_air_voc_change_kg']
    contained = f"기준 {_n(result['base_contained_voc_kg'])} · 대안 {_n(result['policy_contained_voc_kg'])} kg"
    reference = VOLUME_LABELS.get(fields.get(VOLUME_FIELD)) if volume else None
    fraction_basis = ('공개 참고값 · 명시한 예비 조건' if air_reference else
                      '추가 확인 · 기본값 없음' if air_change is None else '요청 가정')
    return [
        *([_entry('함유량·사용량의 공통 부피 기준','사용자 확인',reference,'같은 상태의 도료 부피를 함유량의 분모와 사용량에 적용합니다.')] if reference else []),
        _entry('같은 작업 범위의 사용량', '양쪽 공통 요청값' if shared_quantity else '필수 입력', quantity,
               '기준 또는 대안 중 하나만 바꾸면 다른 쪽 사용량은 유지합니다.'),
        _entry('제품별 VOC 함유량', '필수 입력', content,
               f'사용량과 곱하고 {divisor}으로 나눕니다. L와 kg을 바꾸려면 해당 제품의 밀도가 필요합니다.'),
        _entry('공기배출분율', fraction_basis,
               ' · '.join(fractions), '분율은 같은 쪽의 공기방출량만 바꿉니다. 양쪽 값이 있으면 감축량과 목표를 비교할 수 있습니다.'),
        _entry('함유 VOC', '파생값', contained,
               '사용량이나 함유량을 바꾸면 이 값과 공기방출량을 다시 계산합니다. 분율만 바꾸면 이 값은 유지됩니다.'),
        _entry('공기방출 VOC 변화', '파생 출력', f'{_n(air_change)} kg · 기준−대안' if air_change is not None else '양쪽 분율 확인 후 계산',
               '각각 함유량 × 분율을 계산해 차이를 구합니다. 입력 하나를 고정하면 다른 하나에 비례합니다.'),
        _entry('지역 PM2.5 농도·건강편익', '별도 근거 필요', '물질 조성·광화학·확산·노출',
               '대상 기간의 배출과 기상에 맞춘 대기모의 및 건강 평가에 사용합니다.'),
    ]


def _portfolio(doc, fields):
    request, units = doc['request'], doc['unit_response']
    resolved = units['resolved']
    entered=lambda key: '요청값' if request.get(key) is not None else '예비 검토 가정'
    target=' · '.join(f'{key} {_n(value)}t' for key,value in request['minimum_tonnes'].items()) or '최소 감축량 제약 미설정'
    rows=[_entry('평가 지역·기간','필수 입력',f"{request['region_name']} · {request['start']}부터 {request['years']}년",'시도 대용값과 평가 가능한 운영일을 선택'),
          _entry('예산·물질별 목표','요청값',f"{_n(request['budget_krw'],0)+'원' if request['budget_krw'] is not None else '상한 미설정'} · {target}",'가용 조합과 목표 달성 여부'),
          _entry('버스 하루 주행거리','요청값' if request['daily_km'] is not None else '시도 공개관측 대용',f"{_n(resolved['daily_km'])}km/대/일",'가동일·보증거리 한도를 거쳐 대당 총 주행량에 반영'),
          _entry('버스 속도',entered('speed_kmh'),', '.join(_n(speed) for speed in resolved['speeds_kmh'])+'km/h','속도별 배출함수에 별도로 대입하고 시나리오별 효과를 비교'),
          _entry('보일러 기준 연료량',entered('annual_gas_m3'),f"{_n(resolved['annual_reference_gas_m3'])}m³/년",'가동일로 안분한 뒤 같은 열수요를 만드는 대안 연료량으로 변환'),
          _entry('보일러 기준 효율',entered('reference_efficiency'),f"{_n(resolved['reference_efficiency']*100)}%",'열효율 비율로 대안 연료량을 다시 계산')]
    case_speed={case['id']:case['speed_kmh'] for case in units['scenarios']}
    nox=[f"{_n(case_speed[row['case_id']])}km/h → {_n(row['weighted_ef_g_km'])}g/km"
         for row in units['bus_detail'] if row['pollutant']=='NOx']
    if nox:
        rows.insert(4,_entry('버스 NOx 배출계수','파생값',' · '.join(nox),
                             '기준 차량 제작군과 속도로 배출계수를 다시 계산하고 대당 주행량·열화계수에 적용'))
    for action in units['actions']:
        name=action['name']
        key='bus_capacity' if action['id']=='bus_pm_nox' else 'boiler_capacity'
        capacity=action['capacity']
        if capacity is None:
            rows.append(_entry(name+' 물량 상한','별도 근거 필요','관내 적격 재고·시공 상한 미확보',
                               '수학적으로 필요한 수량을 역산하며, 실제 시행 가능 여부를 확인하려면 현장 상한이 필요'))
        else:
            treatment='요청값' if request[key] is not None else '조건부 파생값'
            note='사용자가 제시한 조합의 실행 상한' if request[key] is not None else '현장 상한이 빠진 예비검토에서 예산÷대당 지원금을 내림해 사용'
            rows.append(_entry(name+' 물량 상한',treatment,f'{capacity:,}대 · '+action['capacity_basis'],note))
    rows.extend([_entry('대당 운영거리·연료량','파생값',f"버스 {_n(units['unit_vehicle_vkt_km'])}km · 보일러 대안 {_n(units['scenario_total_gas_m3'])}m³",'일정·연료량·기존 효율을 바꾸면 중간값과 감축량을 함께 재계산'),
                 _entry('설치 준비기간','요청값' if 'lead_days' in fields else '예비 검토 가정',f"{resolved['lead_days']}일",'가동 시작일과 효과가 집계되는 기간을 결정'),
                 _entry('사업장 실측·대기 농도','별도 근거 필요','지원대상·현장 효율과 대기모의','직접배출 kg에서 실제 지역 농도나 주민 노출로 환산하려면 추가 분석')])
    return rows


def _neighbor(request,work):
    from clicomap.planning.neighbor_pm import CITIES, GROUPS, HALF_WIDTH, MIN_HOURS, MIN_WIND

    return [
        _entry('날짜','필수 입력', ' ~ '.join(request['period']) if request.get('period') else '기간 확인 중','두 측정소의 같은 한국 날짜를 맞춤. ‘겨울’만 나오면 월·일을 되물음'),
        _entry('측정소 그룹','요청값' if 'group' in request else '기본 비교 범위',', '.join(GROUPS[key][0] for key in work['groups']),'해안과 도심·내륙을 각각 계산'),
        _entry('제외 방향·바람 지역','요청값 / 기본 비교 지역',f"{work['excluded_direction'] or '방향 제외 없음'} · {CITIES[work['wind_city']]} ERA5",'‘반대 바람’의 방향은 재확인. 기본 바람 기준은 서산이며 변경 가능'),
        _entry('유효 기준','모형 기준',f"PM {MIN_HOURS}시간 이상 · 바람 24시간, {MIN_WIND}m/s 이상 · 방향 ±{HALF_WIDTH}°",'결측과 약풍으로 분류할 수 없는 날짜를 비교 목적에 맞춰 제외'),
        _entry('일별 PM·풍향','공개 관측 / 재분석 대용',f"PM 원자료 {work['pm_days']}일 · 완비 바람 {work['wind_days']}일",'일평균과 바람 필터에 사용. 방향을 바꾸면 선택 날짜와 평균이 함께 바뀜'),
        _entry('평균 농도 차이','파생 출력','당진−서산 · 동일 날짜','각 측정소 평균의 차이와 바람 제외 전후 변화를 재계산'),
        _entry('시설 가동·배출량','별도 근거 필요','일별 사업장 원장 미연결','사업장 감축 효과는 같은 날의 가동·유량·배출 및 배출원별 대기모의가 필요'),
    ]


def _shared_asset(fields):
    mode={'included':'기존 비용에 포함','incremental':'거리 단가로 가산'}.get(fields.get('travel_mode'),'확인 중')
    return [
        _entry('참여 도시·운영일','필수 입력',f"{fields.get('area_a',{}).get('short','')} · {fields.get('area_b',{}).get('short','')} · {fields.get('days','확인 중')}일",'지역별 비용과 같은 작업량을 비교할 운영기간을 고정'),
        _entry('공차거리·배출계수','필수 입력', '차고지별 두 지역 및 관할 밖의 km/일 · 차량 g/km','공차거리와 계수를 곱해 이동 위치별 직접 PM10을 계산. 관할 밖 거리 누락은 재확인'),
        _entry('일일 비용·분담률','필수 입력',f"공차비 {mode} · 공동비 첫 도시 {fields['share_a']:g}%" if 'share_a' in fields else '공동비 분담 미확인','별도 이동비이면 거리·단가·부담주체의 변경을 반영. 이미 포함된 경우 추가 지출 0원'),
        _entry('PM10 순감축·운영비','파생 출력','두 차고지의 같은 장비·청소거리 사용','차고지가 바뀌면 공차 배출과 비용만 변동. 청소 회피량은 같은 작업 조건에서 유지'),
    ]


def _regional_iam(result):
    doc=result['document'];comparison=doc.get('sensitivity');public=doc.get('assessment')
    if public is None:
        return [_entry(row['label'],'사용자 요청 확인',str(row['value']),'권역·기간·집단과 정확히 일치하는 자료 확인') for row in result['inputs'] if row['value']!='미지정']+[
            _entry(row['단계'],'계산 조건',row['현재상태'],row['필요자료']) for row in result['tables']['이번 질문에 필요한 연결']]
    request=(comparison['assessment'] if comparison else public)['request']
    evidence=doc['evidence'];selected=doc['context']['selected_region'];chem=evidence['chemistry']
    affected=comparison['input']['key'] if comparison else None
    region=next((row['name'] for row in evidence['regions'] if row['id']==selected),'5개 수용 권역')
    exposures=[row for row in request['exposures']['central'] if selected in ('ALL',row['region'])]
    changes=' · '.join(f"{row['delta_pm25_ug_m3']:+g}" for row in exposures)
    population=sum(row['population'] for row in request['population'] if selected in ('ALL',row['region']))
    change_type=lambda key,basis:'사용자 가정 · 민감도' if affected==key else basis
    return [
        _entry('수용 권역과 집단','사용자 선택 · 공개근거 범위',f"{region} · {request['age_min']}세 이상 · I60–I69",
               '권역과 연령·건강 종말점이 달라지면 새 노출·인구·기저 사망률과 일치하는 역학근거 필요'),
        _entry('지역별 배출·기상·경계','공개 대기모의 고정',f"2019 기준과 2022 배출 조건 · {chem['meteorology_year']} 기상 · {chem['grid_km']}km 격자",
               '2차 생성과 지역 간 이동은 공개 CAMx 공동 모사에 포함. 감축량이나 예산이 바뀌면 이를 농도로 비례 환산할 수 없으며 짝 모의 필요'),
        _entry('인구가중 연평균 PM2.5 차이',change_type('exposure','공표 모의 · 연령 이전 가정'),f'{changes} µg/m³',
               '대안−기준 농도를 건강식의 지수항에 전달. 전체 연령 노출을 고령층에 이전'),
        _entry('기준 인구·연간 기저 사망률','공개 인구 · 전국율 이전',f"{population:,}명 · {_n(request['population'][0]['baseline_per_100000_year'])}명/10만명·년",
               '인구와 기저율을 곱해 기준 기대 사망 규모 계산. 비교할 때 고정'),
        _entry('중심 위험비',change_type('risk','국내 장기 코호트 계수'),f"{_n(request['risk']['central'],6)}배/{_n(request['risk']['increment_ug_m3'])}µg/m³",
               'ln(위험비)÷노출 증가폭으로 로그 계수를 계산. 위험비가 달라지면 건강·화폐 환산이 모두 변동'),
        _entry('통계적 사망위험 가치',change_type('valuation','2024 물가 보정 · 가치 이전 가정'),f"{_n(request['valuation']['central'],4)}백만원/명",
               '기준 가격·할인 조건에서 회피 사망과 곱해 화폐만 환산. 농도와 회피 사망은 같은 값 유지'),
        _entry('회피 사망·편익','파생 출력','연간 중심값 · 할인율 0%',
               '농도와 위험비는 지수 응답, 화폐 환산만 선형. 단기 영향·전 연령·다른 종말점은 별도 근거')]


def _forecast(result, record, trace, evaluation):
    from datetime import date, timedelta

    doc=result['document']; forecast=doc['forecast']; target=doc['target_date']
    cutoff=(date.fromisoformat(target)-timedelta(days=1)).isoformat()
    entries=[
        _entry('지역·예보 대상일','필수 입력',f"{doc['region_name']} · {target}",
               '보관한 시군구·대상일의 1일 앞 전망을 고릅니다. 지역·날짜가 모호하면 다시 묻습니다.'),
        _entry('마지막 입력 관측','보관 관측 · 전일 마감',f"{cutoff} · {_n(forecast['previous'],5)} µg/m³",
               '지속성 중심은 이 값 자체입니다. Ridge에서는 지연값과 이동평균 등에서 사용합니다.'),
    ]
    if trace:
        features=trace['features']; filled=trace['filled_features']
        entries.append(_entry('중심 예측 모형','학습 당시 선택 · 고정',trace['method'],
                              '이 날짜의 중심 예측만 계산합니다. 질문의 조건으로 지역 모형과 계수를 다시 선택하거나 학습하지 않습니다.'))
        if trace['method']!='persistence':
            count=sum(key.startswith('pm_') for key in features)
            weather=next((key for key in features if key.endswith('_lag_1') and not key.startswith('pm_')),None)
            entries.append(_entry('관측·달력·기상 특성','파생 · 보관 입력',f'PM 계열 {count}개 · 전체 {len(features)}개',
                                  '지연·이동평균, 계절·주말과 이전 기상을 학습 척도로 표준화해 중심값에 합산합니다.'))
            if weather:
                used=filled.get(weather,features[weather])
                basis='ERA5 특성 · 학습 중앙값' if weather in filled else 'ERA5 재분석으로 만든 전일 특성'
                entries.append(_entry(weather,basis,_n(used,5),
                                      f"이 모형의 중심값 기여 {_n(trace['contributions'][weather],5)} µg/m³. 발표 당시 기상 입력의 입수 시각은 미기록입니다."))
        example=next(iter(filled.items()),None)
        entries.append(_entry('특성 결측','학습 중앙값 사용' if example else '이 행의 원장 확인',
                              f'{len(filled)}개 · 예: {example[0]} → {_n(example[1],5)}' if example else '대체된 특성 0개',
                              '결측에만 학습 당시 값을 넣습니다. 대상일 관측이나 사용자 질문으로 채우지 않습니다.'))
    else:
        entries.append(_entry('중심 계산의 특성·결측','상세 원장 연결 필요','보관 전망에서 전일 농도 확인',
                              '이 행의 특성 원장과 학습 중앙값을 대조해야 결측 보정 수를 확인할 수 있습니다.'))
    if record is not None and evaluation:
        window=evaluation['protocol']['timestral_context_days']
        quantiles=' · '.join(f'{key} {_n(record[key],5)}' for key in ('q05','q50','q95'))
        entries.append(_entry('예측구간의 분위수','파생 출력 · 보관 추론',f'직전 {window}일 · {quantiles} µg/m³',
                              'q05와 q95에서 q50을 뺀 상대 차이로 범위만 만듭니다. 중심값은 그대로입니다.'))
    observed=forecast.get('observed')
    entries.extend([_entry('대상일 관측','사후 평가에만 사용',f'{_n(observed,5)} µg/m³' if observed is not None else '유효 관측 미보유',
                           '같은 날의 전망 오차와 예측구간 포함 여부를 비교할 때만 씁니다.'),
                    _entry('발표·입수 시각','실행 원장 필요','보관 전망에 시분·관측 버전 미기록',
                           '날짜로는 입력 경계를 검산할 수 있습니다. 당일 사용 가능성은 기록된 발표·수신 시각과 자료 버전으로 따로 대조합니다.')])
    return entries


def _availability(result):
    doc=result['document']; archive=doc['archive']
    entries=[_entry(item['label'],item['basis'],item['value'],'보관 행의 조건' if '시각' not in item['basis'] else '같은 시간대의 시각 대조')
             for item in result['inputs']]
    if archive['state']=='matched':
        entries.append(_entry('마지막 입력 관측과 대상일 관측','보관 원장 · 공개 관측',
                              f"{archive['cutoff']} 입력 {_n(archive['prior'],5)} µg/m³ · {archive['target_date']} 대상",
                              '대상일 관측은 사후 검증에만 사용합니다. 과거 날짜가 실제 입수 시각의 근거가 되지는 않습니다.'))
    if doc['work']['observation_end']:
        from clicomap.planning.forecast_availability import show_time

        entries.append(_entry('관측 집계일 종료','파생값',show_time(doc['work']['observation_end']),
                              '집계일이 달라지면 한국 날짜 기준 종료 시각을 다시 계산합니다.'))
    entries.extend([_entry('발표와 입수 차이','파생 출력','입수−발표 · 0분까지 포함',
                           '같은 자료의 시각만 비교합니다. 시각이 빠지면 분 차이를 계산하지 않습니다.'),
                    _entry('실제 모형 입력 버전','별도 근거 필요','실행 ID·자료 버전·수신 기록',
                           '실제 입력은 저장한 실행 자료의 ID·버전·지문과 대조해야 확인할 수 있습니다.')])
    return entries


def _clock_accuracy(doc):
    from clicomap.planning.regional_forecast_focus import DEFAULT, METHODS, label

    report=doc['clock_accuracy']
    variant=report['model']
    entries=[
        _entry('지역·평가 대상 기간','필수 입력',f"{doc['region_name']} · {doc['start']}~{doc['end']}",
               '어느 날짜의 예측을 채점하는지 결정합니다. 평가 기간을 바꿔도 하루 지연이라는 가정은 유지합니다.'),
        _entry('입력 관측 마감','두 시점으로 설정','전날(T−1) · 이틀 전(T−2)',
               '대상일마다 마지막 관측일을 계산합니다. 마감 시점을 달리한 보관 예측을 읽습니다.'),
        _entry('비교 방식','기본 모형 또는 사용자 선택' if variant==DEFAULT['reference'] else '사용자 선택',
               METHODS[variant],'같은 모형 계열을 두 시점에 사용합니다. 범위 보정은 입력 간격별 2024년 하반기 보정값입니다.'),
        _entry('채점 조건','기본 전체 또는 요청 조건',label(doc['focus']),
               '고농도 등 조건을 지정하면 같은 실제 관측에서 공통일을 다시 고릅니다.'),
        _entry('대상일의 실제 관측','사후 평가용',f"{report['dates']}일 · {report['pairs']}개 지역·일",
               '같은 지역·대상일, 실제 관측, 채점 기준이 양쪽에서 일치하는지 확인합니다.'),
        _entry('평균절대오차·포함률·구간 점수','파생 출력','날짜별 합계 ÷ 같은 채점 표본 수',
               '오차 크기와 범위 포함을 센 뒤 계산합니다. 더 넓은 범위와 범위 밖의 거리는 구간 점수를 키웁니다.'),
        _entry('실제 자료 도착 시각','수신 및 실행 원장 필요','현재 비교는 날짜 단위 가정',
               '평가일 관측과 전망 파일만으로 실제 발표 당시 사용할 수 있었던 자료 버전은 입증할 수 없습니다.'),
    ]
    return entries


def rows(result, *, forecast_record=None, forecast_trace=None, evaluation=None):
    doc=result['document']; fields=result.get('adapter_request',{}).get('fields',{})
    if result['kind']=='voc' and doc['request']['mode']=='material_scenario' and len(doc['rows'])==1:
        return _voc_material(doc,fields)
    if result['kind']=='neighbor_pm':
        return _neighbor(fields,doc['work'])
    if result['kind']=='shared_asset':
        return _shared_asset(fields)
    if result['kind'] in ('portfolio','requirements') and 'unit_response' in doc:
        return _portfolio(doc,fields)
    if result['kind']=='regional_iam':
        return _regional_iam(result)
    if result['kind']=='forecast':
        return _forecast(result,forecast_record,forecast_trace,evaluation)
    if result['kind']=='forecast_availability':
        return _availability(result)
    if result['kind']=='industry_provenance':
        return [_entry(row['항목'],row['구분'],row['값'],row['출처·용도'])
                for row in result['tables']['입력과 근거'] if row['항목']!='공개 방지시설 연구']
    if result['kind']=='sasang_road_review':
        from .sasang_road_review import ASSUMPTIONS

        return [_entry('조회 날짜', result['inputs'][0]['basis'], ' ~ '.join(dict.fromkeys(doc['period'])),
                       '날짜를 바꾸면 유효 공통일과 평균 농도가 다시 계산됩니다. 작업 표본은 원래 날짜만 표시합니다.'),
                *(_entry(row['변수'], row['구분'], row['적용·필요 조건'], influence)
                  for row, influence in zip(result['tables'][ASSUMPTIONS],
                      ('실제 도시대기 농도 합계', '작업 표기와 날짜 연결', '지점·날짜·물질 포함 여부', '직접 배출 kg', '농도 차이와 노출'), strict=True))]
    if result['kind']=='jeju_dust_review':
        from .jeju_dust_review import NOTES

        return [_entry(row['변수'], row['처리'], row['적용'], row['영향']) for row in result['tables'][NOTES]]
    if result['kind']=='gangneung_fire_review':
        from .gangneung_fire_review import EVIDENCE

        return [_entry(row['자료·조건'], row['구분'], row['적용'], row['용도']) for row in result['tables'][EVIDENCE]]
    if result['kind']=='forecast_review' and 'clock_accuracy' in doc:
        return _clock_accuracy(doc)
    return [_entry(item['label'],item.get('basis') or '저장한 근거',
                   f"{item['value']} {item.get('unit','')}".strip() if item.get('value') is not None else '자료 미확보',
                   item.get('source','')) for item in result.get('inputs',())]
