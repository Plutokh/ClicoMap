"""Building-construction inventory factors and school-time overlap."""

from math import isfinite


CAPSS = dict(title='국가미세먼지정보센터 · 국가 대기오염물질 배출량 산정방법 편람(Ⅶ)',
             url='https://capss.air.go.kr/article/view.do?articleId=491&boardId=8&currentPageNo=1&menuId=49',
             scope='2025년 공개본 본문 257~258쪽, 표 12-6. 2022년 배출량 방법.',
             sha256='fd84b21d6b0e54408e376ca027948a0355c65546d50a15b46ee0da1e08b7ed37')
SENSORS = dict(title='미국 EPA · 대기 센서 설치와 병행 측정 안내',
               url='https://www.epa.gov/air-sensor-toolbox/guide-siting-and-installing-air-sensors',
               scope='센서의 설치 높이·기류·동일 장소 병행 측정')
SPECIES = ('PM10', 'PM2.5', 'TSP')
BUILDINGS = {
    'single': ('단독주택', (.0072, .00072, .0105)),
    'multi': ('공동주택', (.0247, .00247, .036)),
    'nonresidential': ('비주거시설', (.0426, .00426, .0621)),
}
STANDARD_MONTHS = 7


def overlap(a, b):
    return max(0, min(a[1], b[1])-max(a[0], b[0]))


def assess(fields):
    for key in ('area', 'months', 'school_height', 'site_height'):
        if key in fields and (not isfinite(fields[key]) or fields[key] <= 0):
            raise ValueError('면적·토공 기간·측정 높이는 0보다 큰 값을 입력해 주세요.')
    for key in ('school', 'work'):
        if key in fields and not 0 <= fields[key][0] < fields[key][1] <= 1440:
            raise ValueError('같은 날의 시작 시각과 그보다 늦은 종료 시각을 알려주세요.')
    work, school = fields.get('work'), fields.get('school')
    delta = fields.get('delay')
    shifted = [minute+delta for minute in work] if work and delta is not None else None
    if shifted and not 0 <= shifted[0] < shifted[1] <= 1440:
        raise ValueError('이동한 작업 시간이 자정을 넘습니다. 같은 날의 비교 시간을 알려주세요.')
    building = BUILDINGS.get(fields.get('building'))
    months = fields.get('months')
    standard = bool(months is None and fields.get('standard_period') and building)
    if standard:
        months = STANDARD_MONTHS
    factors = dict(zip(SPECIES, building[1], strict=True)) if building else {}
    mass = {species: fields['area']*months*factor for species, factor in factors.items()
            if 'area' in fields and months is not None}
    if any(not isfinite(value) for value in mass.values()):
        raise ValueError('착공면적과 토공 기간의 입력 범위를 확인해 주세요.')
    return dict(factors=factors, months=months, standard=standard, mass=mass, shifted=shifted,
                before=overlap(work,school) if work and school else None,
                after=overlap(shifted,school) if shifted and school else None,
                height=abs(fields['school_height']-fields['site_height'])
                if {'school_height','site_height'} <= fields.keys() else None)


def missing(fields, work):
    mode = fields['mode']
    prompts = {
        'building': '건축물 유형이 단독주택, 공동주택, 비주거시설 중 무엇인가요?',
        'area': '해당 유형의 건축 착공면적은 몇 m²인가요?',
        'months': '토공만 진행하는 기간이 몇 개월인가요? 아파트 표준 토공 기간을 적용할 수 있는 예비검토라면 “CAPSS 7개월 적용”이라고 답할 수 있습니다.',
        'school': '비교할 등교 또는 하교 시간의 시작·종료 시각은 언제인가요?',
        'work': '옮기려는 먼지 발생 작업은 보통 몇 시부터 몇 시까지 하나요?',
        'delay': '해당 작업을 몇 시간 옮기는 안을 비교할까요?',
    }
    keys = ('building', 'area', 'months') if mode == 'mass' else ('school','work','delay') if mode == 'schedule' else ()
    for key in keys:
        if key not in fields and (key != 'months' or work['months'] is None):
            return (key,), prompts[key]
    return (), ''
