"""Published programme scales, separate from the assumptions used to transfer them.

All amounts are nominal public budgets or ceilings. No runtime network calls.
A ceiling from a reference city is never evidence of a local site inventory.
"""
from . import cooking_duct_reference as duct
from .cooking_program_notices import NOTICES
from .laundry_voc import GRANT_NOTICE, PUBLIC_STUDY

DIESEL = ('노후경유차 조기폐차', '경유차 매연저감장치')
LOCAL_FACTORS = ('가스열펌프 저감장치', '항만 야드트랙터 전동화')
AMP = '선박 육상전원'
SHREDDING = '영농부산물 파쇄'
HOUSING = '주택 난방 효율개선'
FERTILIZER = '마늘 깊이거름주기'
SHOP_UNITS = ('음식점 조리매연 집진', '세탁소 용제 회수', '주유소 유증기 회수')


def _program(path, name, sector, unit, price, cap, low, high, source, assumption, links,
             *, grant=True, condition=''):
    return dict(path=path, name=name, sector=sector, unit=unit, cost=price, capacity=cap,
                effects=low, upper=high, source=source, assumption=assumption,
                grant=grant, period_factor=1, sources=links, reference_capacity=cap,
                condition=condition)


def _vehicles():
    # Distinct arms of the 2020 Seoul inventory. Never divide the whole low-emission
    # programme budget by the number of vehicles in just one arm.
    links = {'서울시 2019년 추경 계획':'https://news.seoul.go.kr/env/archives/503459',
             '서울시 2020년 실적·효과 분석':'https://news.seoul.go.kr/env/archives/510318'}
    for name, path, price, count, tonnes in [
        (DIESEL[0], 'fleet_transition', 1_650_000, 23_045, {'PM2.5':28, 'NOx':673}),
        (DIESEL[1], 'inspection_repair', 3_900_000, 22_763, {'PM2.5':31.5}),
    ]:
        per_vehicle = {s:t*1000/count for s,t in tonnes.items()}
        basis = ' · '.join(f'{s} {t:g}t' for s,t in tonnes.items())
        yield _program(path, name, 'vehicle', '대', price, count,
                       {s:v/2 for s,v in per_vehicle.items()}, per_vehicle,
                       f'서울 2019 추경 계획단가 · 2020 실적 {count:,}대, 시 추정 연 {basis}',
                       f'연 감축 kg ÷ {count:,}대 × 0.5~1년만 인정 · 교체차 배출·조기 퇴출 시점 미확인 · 대상 중복 없음', links)


def _shops(years):
    operating = min(years, 3)
    notice = NOTICES['경기도 의정부시', 2026, 'initial']
    # Duct mass already includes capture. Do not apply a second hood efficiency.
    grill = duct.calculate(dict(cooking_method='charcoal', meat_kind='pork',
                                site_annual_meat_kg=3000), 1)
    inlet = {duct.SPECIES[r['id']]:r['inlet']*operating for r in grill['rows']}
    yield _program('cooking_fumes', SHOP_UNITS[0], 'shop', '곳',
                   notice['public_budget_krw']//notice['announced_units'], notice['announced_units'],
                   {s:v*.6 for s,v in inlet.items()}, {s:v*.9 for s,v in inlet.items()},
                   '의정부 2026 1차 공고 6,480만원 / 2곳 · 숯불 돼지 생구이 덕트 PM2.5 7.82, PM10 8.19g/kg',
                   f'연 3,000kg 조리 × 덕트 계수 × 신규 제거율 60~90% × {operating}년 · 기존 미처리, 입경별 효율 가정',
                   {'경기 1차 지원 공고':notice['url'], '박성규 외 표 3':duct.SOURCE['url'],
                    '서울시 집진장치 소개':'https://mediahub.seoul.go.kr/archives/1259537'})
    study = PUBLIC_STUDY
    kg = (study['before_kg']-study['after_kg'])/study['sites']*operating
    yield _program('solvent_recovery', SHOP_UNITS[1], 'shop', '곳',
                   GRANT_NOTICE['dryer_cap'], 38, {'VOC':kg/2}, {'VOC':kg},
                   '서울 2026 회수건조기 지원 상한·계획 38대 · 2023~24년 지원 36곳 연 VOC 추정 21,973→9,192kg',
                   f'한 곳에 1대 · (21,973−9,192) ÷ 36 × 50~100% × {operating}년 · 여러 장비의 평균을 건조기에 대용',
                   {'서울시 보조 공고':GRANT_NOTICE['url'], '서울연구원 전후 추정':study['url']})
    # Table 3 oil sales are expressed in 1,000 L = 1 m³. 6,875 t already
    # includes the publication's 90% recovery assumption.
    recovery = 6_875_000 / 6_881_440
    yield _program('vapor_recovery', SHOP_UNITS[2], 'shop', '곳', 6_500_000, 17,
                   {'VOC':300*recovery}, {'VOC':1000*recovery},
                   '김포 2021 계획 650만원 × 17곳 · 환경공단 2019 판매 6,881,440m³, 회수 추정 6,875t',
                   '6,875,000kg ÷ 6,881,440m³ × 연 300~1,000m³ · 2022 공고 판매 구간 대용, 조기 설치 1년만 인정',
                   {'김포 예산 산출 p.140':'https://www.gimpocouncil.go.kr/upload/mnts/apndx/a07/A0000006194.pdf#page=140',
                    '김포 조기 설치 대상':'https://www.gimpo.go.kr/portal/selectBbsNttView.do?bbsNo=292&key=999&nttNo=639057',
                    '황규철 외 표 3':'https://www.jekosae.or.kr/_common/do.php?a=current&aidx=50916&b=21&bidx=4558'})


def _conditional(fields):
    # No particulate size given in the port announcement. Keep only named gases.
    yield _program('shore_power', AMP, 'port', '선석', 3_000_000_000, 1,
                   {'NOx':4950., 'SOx':1250.}, {'NOx':9900., 'SOx':2500.},
                   '2019 정부 추경안 선석당 20~30억원 · 평택·당진항 13번 1선석, 연 250항차 이상 시 NOx 9.9t·SOx 2.5t 예상',
                   '지원 상단 × 1선석 · 정박 중 선내 직접배출 기준, 1년만 50~100% 적용 · 발전 배출 제외',
                   {'정부 지원안':'https://mofe.go.kr/nw/mosfnw/detailInfograpView.do?menuNo=4040500&searchNttId1=MOSF_000000000027894',
                    '포스코·평택해수청 협약':'https://newsroom.posco.com/kr/포스코-평택해수청-육상전원공급설비로-항만-미세/'},
                   condition='' if fields['region']=='41220' else '평택시 외 항만의 대상 선석·항차 근거 필요')
    share = fields.get('burn_share')
    if share is not None and (type(share) not in (int,float) or not 0 <= share <= 100):
        raise ValueError('소각 대체율은 0~100%로 알려주세요.')
    avoided = {} if share is None else {'TSP':66_000*share/100}
    yield _program('open_burning', SHREDDING, 'farm', '건', 72_000_000, 1, avoided, avoided,
                   '가평 2025 예산 1억500만원 중 용역 7,200만원 · 2024 실적 280건 2,519t, 군 추정 TSP 66t',
                   '용역 1건으로 전년 규모 1회 처리 · 파쇄기 배출·별도 운영비 제외 · '+
                   ('소각 대체율 미확인' if share is None else f'66,000kg × 입력 소각 대체율 {share:g}%'),
                   {'가평군 세출예산':'https://www.gp.go.kr/upload/attach_file/home/sub02/budget/2025/10.pdf#page=475',
                    '가평군 처리 실적':'https://www.gp.go.kr/site/portal/download/2025/cts536_file_2025.pdf#page=674'},
                   grant=False, condition=('가평군 외 작물·처리물량 확인 필요' if fields['region']!='41820'
                                           else '소각 대체율 입력 필요' if share is None else ''))
    for name,path,sector,price,cap,basis,url in [
        (LOCAL_FACTORS[0], 'ghp_control','heating',3_150_000,2600,
         '서울 2025 공고 81.9억원 ÷ 2,600대 · 엔진별 보조 상한은 별도',
         'https://www.sdm.go.kr/downloadFile.do?oriFileNm=%EF%BF%BD%EF%BF%BD%EF%BF%BD%EF%BF%BD%EF%BF%BD%EF%BF%BD%282025-699%29_%283%29.pdf&path=%2Fboard%2F106&saveFileNm=12BDEE6F-1D08-A06B-820A-79151B8AAB5B.pdf#page=1'),
        (LOCAL_FACTORS[1], 'cargo_equipment','port',150_000_000,33,
         '부산항 2026 국비·공사 각 24.75억원 ÷ 각 7,500만원 상한 기준 33대',
         'https://busanpa.com/board/view.bpa?boardId=BBS_0000011&dataSid=36469&menuCd=DOM_000000102006001001'),
    ]:
        values = fields.get('unit_kg',{}).get(name,{})
        if any(type(v) not in (float,int) or not 0<=v<=1e9 for v in values.values()):
            raise ValueError('대당 평가기간 감축량 범위를 확인해 주세요.')
        condition = '' if values else '대당 기간 감축량 입력 필요'
        if sector=='port' and not fields['region'].startswith('26'):
            condition='부산 외 항만의 대상 장비 확인 필요'
        yield _program(path, name, sector, '대', price, cap, values, values, basis,
                       '공고 단가·물량 대용 · '+('대당 기간 감축량은 사용자 입력, 검증 전' if values else '배출계수 미확보'),
                       {'설치 지원 공고':url}, condition=condition)


def _housing(fields, boiler):
    gas = fields.get('annual_gas_m3', boiler['annual_reference_m3_assumption'])
    if gas is None:
        gas = boiler['annual_reference_m3_assumption']
    if type(gas) not in (float,int) or not 0<=gas<=1e9:
        raise ValueError('기준 연간 난방용 가스량을 확인해 주세요.')
    factors = boiler['reference_kg_per_1000m3']
    saved = {s:gas/1000*v*.226 for s,v in factors.items()}
    return _program('building_efficiency', HOUSING, 'heating', '가구', 2_430_000, 36_000,
                    {s:v/2 for s,v in saved.items()}, saved,
                    '2024 저소득층 난방 지원 계획 3.6만 가구·평균 243만원 · 소요량 절감률 22.6% · LNG 연소계수 표 8',
                    f'기존 난방 LNG 연 {gas:g}m³ × 절감률 11.3~22.6% × 일반 보일러 계수 · 1년만, 교체 지원 가구 제외',
                    {'경기주거복지포털':'https://housing.gg.go.kr/html/24421.do',
                     '에너지경제연구원':'https://www.keei.re.kr/pdfOpen.es?bid=0001&list_no=127045&seq=1#page=148',
                     'Kim 외 표 8':'https://link.springer.com/content/pdf/10.5572/ajae.2021.15.4.129.pdf'})


def _garlic(fields):
    # The Gunsan record combines garlic and onions. Never attribute the whole
    # measured area to garlic without labelling a prospective crop-mix scenario.
    area = fields.get('garlic_ha')
    if area is not None and (type(area) not in (int,float) or not 0<area<=1.6):
        raise ValueError('시범 1곳의 마늘 재배면적은 0 초과 1.6ha 이하로 알려주세요.')
    local = fields['region'] in ('45130','52130')
    lower,upper = (area,area) if area else (.8,1.6)
    return _program('fertilizer_management', FERTILIZER, 'farm', '곳', 15_000_000, 1,
                    {'NH3':lower*(17.2-4.5)}, {'NH3':upper*(17.2-4.5)},
                    '군산 2025 예산 1곳 1,500만원 · 마늘·양파 합계 1.6ha 5농가 추진 · 농진청 마늘 시험 17.2→4.5kg NH3/ha',
                    ('입력 마늘 면적 '+str(area)+'ha' if area else '마늘 면적 0.8~1.6ha 가정')+
                    ' × 12.7kg/ha · 한 작기, 양파 제외 · 군산 감축 실측 없음',
                    {'군산 예산':'https://arts.gunsan.go.kr/_cms/board/eFileDownload/398/1819416/486c972afd2ff73843c5017ca10781cf#page=871',
                     '군산 추진 규모':'https://www.gunsan.go.kr/_cms/board/eFileDownload/398/8871504/6f98589c6a2148d26c8cad8dfa5fd28f#page=964',
                     '농촌진흥청 마늘 실증':'https://www.rda.go.kr/board/board.do?boardId=farmprmninfo&dataNo=100000793289&mode=updateCnt&prgId=day_farmprmninfoEntry'},
                    condition='' if local or area else '마늘 재배면적 입력 필요 (시범 1곳, 최대 1.6ha)')


def programs(fields, transport):
    yield from _vehicles()
    yield from _shops(fields['years'])
    if transport:
        yield _housing(fields,transport['boiler'])
    yield _garlic(fields)
    yield from _conditional(fields)
