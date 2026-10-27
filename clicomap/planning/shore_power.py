"""Same-electricity shore-power scenarios, with endpoint-specific missingness.

Annual published records are not a causal experiment or a complete cost ledger.
This module consumes an explicit evidence snapshot and never loads live data.
"""
import calendar
from copy import deepcopy
import math

from .documents import fingerprint
from .energy_profiles import interpolate_sfoc

VERSION = 'shore-power-v1'
FIELDS = {
    'question', 'profile_use', 'site_note', 'year', 'electricity_kwh', 'period_hours',
    'fuel_method', 'generator_efficiency', 'fuel_density_kg_l', 'price_basis',
    'fuel_price_krw_l', 'price_year', 'price_note', 'shore_cost_krw',
    'shore_price_year', 'shore_cost_note', 'rated_shaft_kw', 'load_segments',
    'grid_nox_kg_kwh', 'grid_note', 'confirmed', 'proxy_confirmed',
}
RESULT_KEYS = ('hours', 'fuel_kg', 'fuel_l', 'fuel_cost_krw', 'shore_cost_krw',
    'energy_cost_difference_krw', 'onsite_nox_kg', 'grid_nox_kg', 'net_nox_kg',
    'pm25_kg', 'health_benefit_krw', 'capex_krw', 'full_opex_krw', 'npv_krw',
    'cost_per_kg_krw')


def _number(value, label, *, positive=False, maximum=None):
    try:
        finite = type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        finite = False
    if (not finite or value < 0
            or positive and value == 0 or maximum is not None and value > maximum):
        raise ValueError(label + '의 유한한 범위·단위를 확인하세요.')
    return value


def _year(value, label):
    if type(value) is not int or not 1 <= value <= 9999:
        raise ValueError(label + '을 정수 연도로 입력하세요.')
    return value


def _text(value, label, *, required=False):
    if not isinstance(value, str) or len(value) > 4000 or required and not value.strip():
        raise ValueError(label + '을 입력하세요 (4000자 이내).')


def _absent(r, keys):
    if any(r[k] is not None for k in keys):
        raise ValueError('선택한 방식에 사용하지 않는 수치 입력을 비워 주세요: ' + ', '.join(keys))


def assess(data, request):
    if not isinstance(request, dict) or set(request) != FIELDS:
        raise ValueError('항만 요청의 입력 항목을 확인하세요.')
    r = deepcopy(request)
    for k in ('question', 'site_note', 'price_note', 'shore_cost_note', 'grid_note'):
        _text(r[k], k, required=k in ('question', 'site_note'))
    if r['confirmed'] is not True or type(r['proxy_confirmed']) is not bool:
        raise ValueError('공개 기록·적용 범위·가정의 경계를 확인하세요.')
    if r['profile_use'] not in ('published_case', 'other_site_proxy'):
        raise ValueError('공개 나라호 기록 검토인지 다른 현장 가정인지 선택하세요.')
    if r['fuel_method'] not in ('none', 'low_load_test', 'rated_sfoc', 'part_load_curve'):
        raise ValueError('지원하는 발전기 비교 방식을 선택하세요.')
    if r['price_basis'] not in ('none', 'published_mgo_average', 'user'):
        raise ValueError('연료 단가의 근거를 선택하세요.')
    case = data['case']
    if case['id'] != 'nara_2019_2023' or case['method'] != 'metered_shore':
        raise ValueError('지원하는 나라호 공개 기록을 선택하세요.')
    _year(r['year'], '출처 연도')
    records = [x for x in case['records'] if x['year'] == r['year']]
    if len(records) != 1:
        raise ValueError('확보된 2019~2023년 중 출처 연도를 선택하세요.')
    ref = deepcopy(records[0])
    for k in ('shore_kwh', 'electricity_krw', 'mgo_krw_l'):
        _number(ref[k], '공개 기록 ' + k, positive=k == 'shore_kwh')
    res = dict.fromkeys(RESULT_KEYS)
    published = r['profile_use'] == 'published_case'
    missing = [
        '같은 선박·설비의 설치 정산비, 접속·정비·노무와 발전기 유지비: 전체 CAPEX·O&M·NPV·원/kg 미산출',
        '같은 운전조건의 PM2.5 배출, 공간별 농도·노출·건강반응: PM2.5·건강편익 미산출',
    ]
    if published:
        _absent(r, ('electricity_kwh', 'period_hours', 'shore_cost_krw', 'shore_price_year'))
        energy = ref['shore_kwh']
        period = (366 if calendar.isleap(r['year']) else 365) * 24
        res['shore_cost_krw'] = ref['electricity_krw']
        shore_year = r['year']
    else:
        if r['proxy_confirmed'] is not True:
            raise ValueError('다른 현장에 공개 자료를 전용하는 가정을 확인하세요.')
        energy = _number(r['electricity_kwh'], '자체 전력 수요 kWh', positive=True)
        period = _number(r['period_hours'], '자체 분석기간 h', positive=True)
        res['shore_cost_krw'] = r['shore_cost_krw']
        shore_year = r['shore_price_year']
        if res['shore_cost_krw'] is not None:
            _number(res['shore_cost_krw'], '자체 전기비 원')
            _year(shore_year, '자체 전기비 가격연도')
            _text(r['shore_cost_note'], '자체 전기비 범위·세금·근거', required=True)
        elif shore_year is not None:
            raise ValueError('전기비가 없으면 전기비 가격연도도 비워 주세요.')
    rows = []
    method = r['fuel_method']
    price = price_year = None
    if method == 'none':
        _absent(r, ('generator_efficiency', 'fuel_density_kg_l', 'rated_shaft_kw', 'grid_nox_kg_kwh'))
        if r['load_segments'] != [] or r['price_basis'] != 'none':
            raise ValueError('기록만 검토할 때는 발전기 운전·가격 가정을 비워 주세요.')
        missing.append('발전기 비교를 선택하지 않아 연료·배출 대체량·에너지비 차이는 미산출')
    else:
        if r['proxy_confirmed'] is not True:
            raise ValueError('발전기·연료·배출 자료 전용 가정을 확인하세요.')
        eta = _number(r['generator_efficiency'], '축→전기 효율', positive=True, maximum=1)
        density = _number(r['fuel_density_kg_l'], '온도 기준을 맞춘 연료밀도 kg/L', positive=True)
        params = {p['key']: p['value'] for p in case['parameters']}
        shaft = energy / eta
        if method == 'low_load_test':
            _absent(r, ('rated_shaft_kw',))
            if r['load_segments'] != []:
                raise ValueError('저부하 단일점에는 부하 구간을 적용하지 않습니다.')
            res['hours'] = energy / _number(params['berth_power'], '전기출력 kW', positive=True)
            res['fuel_l'] = res['hours'] * _number(params['fuel_rate'], '연료 L/h', positive=True)
            res['fuel_kg'] = res['fuel_l'] * density
        elif method == 'rated_sfoc':
            _absent(r, ('rated_shaft_kw',))
            if r['load_segments'] != []:
                raise ValueError('정격 SFOC 방식에는 부하 구간을 적용하지 않습니다.')
            res['fuel_kg'] = shaft * _number(params['sfoc'], '정격 SFOC', positive=True) / 1000
            res['fuel_l'] = res['fuel_kg'] / density
            missing.append('정격 SFOC 방식은 실제 정박 출력·시간을 확인하지 못해 운전시간·기간 내 공급능력 검증 미산출')
        else:
            power = _number(r['rated_shaft_kw'], '사용자 정격축출력 kW', positive=True)
            segments = r['load_segments']
            if not isinstance(segments, list) or not 1 <= len(segments) <= 24:
                raise ValueError('1~24개 부하 구간을 입력하세요.')
            for s in segments:
                if not isinstance(s, dict) or set(s) != {'load_fraction', 'energy_share'}:
                    raise ValueError('구간별 부하율과 전력량 비중을 확인하세요.')
                share = _number(s['energy_share'], '구간 전력량 비중', positive=True, maximum=1)
                load = s['load_fraction']
                sfoc = interpolate_sfoc(data['engine'], load)
                shaft_i = shaft * share
                hours = shaft_i / _number(power * load, '구간 축출력 kW', positive=True)
                rows.append(dict(load_fraction=load, energy_share=share, hours=hours,
                    electric_kwh=energy * share, sfoc_g_shaft_kwh=sfoc,
                    fuel_kg=shaft_i * sfoc / 1000))
            if not math.isclose(math.fsum(s['energy_share'] for s in segments), 1, rel_tol=0, abs_tol=1e-10):
                raise ValueError('구간 전력량 비중 합이 100%여야 합니다.')
            res['hours'] = math.fsum(x['hours'] for x in rows)
            res['fuel_kg'] = math.fsum(x['fuel_kg'] for x in rows)
            res['fuel_l'] = res['fuel_kg'] / density
        if res['hours'] is not None and res['hours'] > period + 1e-9:
            raise ValueError('같은 전력 수요를 채울 운전시간이 분석기간을 넘습니다.')
        res['onsite_nox_kg'] = shaft * _number(params['nox_factor'], '기술파일 NOx g/kWh축') / 1000
        factor = r['grid_nox_kg_kwh']
        if factor is not None:
            _number(factor, '전력 소비단 NOx kg/kWh')
            _text(r['grid_note'], '전력계수의 연도·발전/소비 경계·전용 근거', required=True)
            res['grid_nox_kg'] = energy * factor
            res['net_nox_kg'] = res['onsite_nox_kg'] - res['grid_nox_kg']
        else:
            missing.append('소비단 전력 NOx 계수 미확보: 발전 배출·NOx 순대체량 미산출 (0으로 대체하지 않음)')
    if r['price_basis'] == 'user':
        price = _number(r['fuel_price_krw_l'], '사용자 연료단가 원/L')
        price_year = _year(r['price_year'], '연료 가격연도')
        _text(r['price_note'], '연료단가의 시점·세금·전용 근거', required=True)
    else:
        _absent(r, ('fuel_price_krw_l', 'price_year'))
        if r['price_basis'] == 'published_mgo_average':
            price, price_year = ref['mgo_krw_l'], ref['year']
    if res['fuel_l'] is not None and price is not None:
        res['fuel_cost_krw'] = res['fuel_l'] * price
    if res['fuel_cost_krw'] is not None and res['shore_cost_krw'] is not None:
        if price_year == shore_year:
            res['energy_cost_difference_krw'] = res['fuel_cost_krw'] - res['shore_cost_krw']
        else:
            missing.append('연료비와 전기비 가격연도가 달라 에너지비 차이 미산출: 물가·환율 보정 근거 필요')
    elif method != 'none':
        missing.append('연료단가 또는 대응 전기비 미확보: 에너지비 차이 미산출')
    if any(v is not None and not math.isfinite(v) for v in res.values()) or any(
            not math.isfinite(v) for row in rows for v in row.values()):
        raise ValueError('계산 범위를 초과했습니다. 단위·운전값을 확인하세요.')
    doc = dict(schema_version=1, kind='shore_power_assessment', model_version=VERSION,
        title='육상전력 공개 기록·동일 전력공급 조건 비교', request=r,
        reference_record=ref, electricity_kwh=energy, period_hours=period,
        results=res, segments=rows, fuel_price_krw_l=price, fuel_price_year=price_year,
        shore_price_year=shore_year, source_snapshot=deepcopy(data),
        missing_inputs=missing, causal_effect_verified=False,
        limitations=[
            '나라호 한 선박의 2019~2023년 발표 집계이다. 납부 영수증·전체 항만·시간별 관측·인과효과 검증과 구분한다.',
            '공개 연간 전력·요금은 원문 기록이며 발전기 연료비는 같은 전력을 생산했다는 반사실 가정이다. 연료 평균가격은 실제 발전기 지출이 아니다.',
            '130kW전기·80L/h는 보고 저부하점의 기간 전용이며 이 L/h에 발전효율을 다시 나누지 않는다. 정격186g/kWh축은 정박 실측 연비가 아니다.',
            '제조사 H17/28 기준곡선은 나라호 정박 발전기와 일치 미확인이다. 25~100% 범위만 보간한다. 110% 연속운전·25% 미만 외삽은 금지한다.',
            'SFOC는 구간 선형 보간, 연료율은 출력×SFOC여서 부하에 단순 비례하지 않는다. 입력 전력량·비중이 고정되면 전력량에 비례하는 시나리오다. NOx는 별도 고정계수이며 부하별 배출 곡선이 아니다.',
            'NOx8.14g/kWh축은 기술파일의 다른 시험연료·부하 조건 전용이다. PM2.5·농도·건강편익으로 자동 환산하지 않는다. 전력계수는 입력한 소비단 경계의 사용자 가정이다.',
            '축→전기 효율·밀도/온도 일치·구간 부하·비중·정격출력은 가정이다. 구간은 시간 비중이 아닌 전력량 비중이다. 연간 달력시간은 정박 관측시간이 아니다.',
            '연료비−전기비의 양수는 조건부 에너지비 감소, 음수는 증가다. 설치·접속·수리·정비·노무·수명·할인율이 없어 전체 운영비·순편익·NPV가 아니다.',
            '다른 현장에는 자체 전력량·기간·비용을 입력한다. 나라호 연간 값을 짧은 기간·다른 선박·항만 전체로 자동 배분하지 않는다.',
        ],
        formula='저부하 L=E전기/130×80; 정격 kg=E전기/효율×186/1000; 곡선 kg=Σ(E전기×비중/효율×SFOC(부하)/1000), h=Σ(E전기×비중/(효율×정격축kW×부하)); NOx kg=E전기/효율×8.14/1000; 순NOx=현장−E전기×소비단계수')
    doc['seal'] = fingerprint(doc)
    return doc


def validate(doc):
    """Detect altered results, even if a caller recomputes the superficial hash.

Replays the stored evidence, not the current filesystem. This is integrity and
semantic consistency, not an independent signature of the source publisher.
"""
    try:
        if (type(doc['schema_version']) is not int or doc['schema_version'] != 1
                or doc['kind'] != 'shore_power_assessment' or doc['model_version'] != VERSION):
            raise ValueError('지원하지 않는 항만 기록 버전입니다.')
        unsigned = {k: v for k, v in doc.items() if k != 'seal'}
        if fingerprint(unsigned) != doc['seal'] or assess(doc['source_snapshot'], doc['request']) != doc:
            raise ValueError('항만 기록의 입력·근거·결과 무결성을 확인하세요.')
        return doc
    except (KeyError, TypeError, OverflowError, RecursionError) as exc:
        raise ValueError('항만 기록 형식을 확인하세요.') from exc
