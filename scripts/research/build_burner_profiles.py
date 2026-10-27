"""Freeze visually reviewed domestic boiler/turbine measurements and scope audits.

The field turbine study and laboratory household study are distinct. No ppm is
converted to kg without a gas-flow denominator and no CPM is relabelled PM2.5.
"""
from hashlib import sha256
import json
from pathlib import Path
from pypdf import PdfReader

ROOT=Path(__file__).resolve().parents[2]
RAW=ROOT/'clicomap/data/raw/combustion_performance_2026-10-23'
OUT=ROOT/'data/burner_profiles/2026-10-23'


def freeze(name,obj):
    b=(json.dumps(obj,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+'\n').encode()
    path=OUT/name
    if path.exists():
        if path.read_bytes()!=b:raise ValueError('Frozen output differs: '+name)
    else:
        with path.open('xb') as f:f.write(b)
    return sha256(b).hexdigest()


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    sources=[]
    for path,title in [
        (RAW/'kim2021_lng_full.pdf','Kim et al.2021 国内LNG 가스터빈·소형보일러 배출 측정'),
        (RAW/'song2023_condensable_lng.pdf','송지한 외2023 화력발전시설 여과성·응축성 먼지'),
        (ROOT/'clicomap/data/raw/site_cost_followup_2026-10-23/keei_geothermal_2022.pdf',
         'KEEI22-12 지열냉난방: 가구 대안 보일러 유형·효율 재검토')]:
        r=json.loads(Path(str(path)+'.source.json').read_text(encoding='utf-8'))
        b=path.read_bytes()
        if not b.startswith(b'%PDF-') or sha256(b).hexdigest()!=r['sha256']:
            raise ValueError('Raw PDF changed: '+path.name)
        sources.append(dict(r,id=path.name,title=title,path=path.relative_to(ROOT).as_posix()))
    kim=PdfReader(RAW/'kim2021_lng_full.pdf')
    if len(kim.pages)!=11:raise ValueError('Expected full11-page original, not1-page KCI preview')
    for page,anchors in [(3,['New product','LNB','70']), (6,['60.1','14.3','10-9']),
                         (8,['4.63E-01','1.24E-03','5.11E-04']),
                         (9,['8.10E-01','2.43E-01','1.59.E-04','2.74.E-04'])]:
        t=''.join((kim.pages[page-1].extract_text() or '').replace('\x0e','-').split())
        if not all(''.join(x.split()) in t for x in anchors):raise ValueError('Reviewed table changed: '+str(page))
    def endpoint(value,device,cohort,kind='FPM2.5'):
        return dict(kg_per_1000m3=value,basis='measured_outlet',apcd=device,cohort=cohort,
            measurement_boundary='입경별 여과성 PM2.5, 응축성 제외' if kind=='FPM2.5' else 'NOx 후단 농도·연료 사용량 기반',
            additional_control_efficiency_supported=False)
    def profile(pid,label,family,page,endpoints):
        return dict(id=pid,label=label,family=family,activity_unit='1000m3',source_id='kim2021_lng_full.pdf',
            locator=f'PDF{page}쪽 표'+('8' if page==9 else '7')+'; 설비조건 PDF2~3쪽',
            publication_year=2021,measurement_year=None,endpoints=endpoints,
            observed_site_match=False,load_curve_available=False,
            status='국내 신제품 실험실3대 반복측정' if family=='household_boiler' else '국내 가스터빈 현장 측정군, 물질별 표본 다름')
    profiles=[
        profile('kim21_gb','일반 가정용 LNG보일러 · 신제품 실험','household_boiler',9,
            {'NOx':endpoint(.810,'별도 APCD 없음','일반형3대·9반복 측정','NOx'),
             'PM2.5':endpoint(.000159,'별도 입자 집진장치 없음','일반형3대·9반복 측정')}),
        profile('kim21_cb','콘덴싱 가정용 LNG보일러 · LNB 신제품 실험','household_boiler',9,
            {'NOx':endpoint(.243,'LNB 적용 후단','콘덴싱3대·9반복 측정','NOx'),
             'PM2.5':endpoint(.000274,'LNB 장착 연소조건·별도 입자 집진장치 없음','콘덴싱3대·9반복 측정')}),
        profile('kim21_gt','LNG가스터빈 · NOx와 입자 표본군 구분','gas_turbine',8,
            {'NOx':endpoint(.463,'LNB+SCR 적용 후단','가스터빈14시설·60측정','NOx'),
             'PM2.5':endpoint(.00124,'별도 입자필터 없는 군','입자 측정8시설 중 필터 없는6시설')}),
        profile('kim21_gt_filter','LNG가스터빈 · 입자필터 군','gas_turbine',8,
            {'NOx':endpoint(None,'LNB+SCR; 필터 군의 별도 NOx 평균 미보고','분리 미확보','NOx'),
             'PM2.5':endpoint(.000511,'필터 적용 후단; 필터 종류 미확인','GT13·14 필터군2시설')})]
    measured=dict(profiles=profiles,limits=[
        '가정용 보일러는70kW 이하 신제품3대씩, 실험실 장시간 연속운전. 노후·간헐기동·실주택 운전을 관측한 자료가 아님.',
        'NOx의 LNB/SCR 방지상태와 입자필터 방지상태를 물질별로 기록. 측정 후단계수에 추가 효율을 곱하지 않음.',
        'Table7/8 제목은uncontrolled이나 NOx각주는controlled LNB/SCR. 제목만으로 전체 물질 방지상태를 결정하지 않음.',
        '본문 NOx농도23%lower라는 문구와 표4의60.1→14.3ppm(23.79%잔류)이 맞지 않음. 23%를 감축률로 사용하지 않음.',
        '농도비·평균계수비는 같은 기계의 전후 감축률이 아님. 동일 열서비스 연료량은 별도로 효율 보정해야 함.',
        '가스터빈 연료분모 계수를 전력 kg/MWh로 변환할 실제 발전량 분모·열배분 미확보. 전력망 계수로 사용하지 않음.',
        '개별측정 원시 유량·가스조성·연료량·반복기동 시계열·분산 미확보. 표본 신뢰구간·부하곡선 추정 불가.'])
    context=dict(source_id='keei_geothermal_2022.pdf',locator='PDF54쪽 표4-3, PDF60쪽 본문·표4-9',
        reference_boiler_type='가정용 콘덴싱 가스보일러 대안',reference_efficiency=.923,
        efficiency_status='연구자가4제품을 참고해 적용한 대안 가정, 현장 효율 실측 아님',
        product_efficiencies_percent=[92.2,92.2,92.6,92.5],reported_mean_percent=92.3,
        arithmetic_mean_percent=92.375,
        product_models=['거꾸로 ECO 콘덴싱','NCB353-18K(LNG, FF)','RC600-27KF','DNC-18K'],
        price_basis='2022-04-01 부산 주택 난방 도시가스 요금',gas_price_krw_mj=15.5704,
        source_capacity_raw='100만kcal/h ·277대 (표4-3)',
        capacity_verified=False,
        conflicts=['표4-3 규격100만kcal/h는 가정용 소형 모델 설명·단가와 상충. 70kW 이하로 조용히 정정하지 않음.',
            '표4-9 열효율 표인데 열 제목은가격(천원). 본문 열효율92.3% 설명에 따라 보존하되 잘못된 표제도 기록.',
            '표4-9 4개 효율 산술평균92.375%, 원문 적용평균92.3%. 적용값을92.4%로 자동 수정하지 않음.',
            '원문의 효율·가스 MJ 총/순 기준 미명시. 일치시킨다는 가정 없이는 동일열 서비스 환산하지 않음.'])
    particle=dict(source_id='song2023_condensable_lng.pdf',publication_year=2023,
        source_scope='석탄·중유·LNG 각각2시설의 안정운전 중 최종배출구 측정; 표1 용량MWh 표기 그대로 보존',
        observations=[dict(fuel='coal',fpm_mg_sm3=1.86,cpm_mg_sm3=2.55,reference_o2_percent=6),
                      dict(fuel='heavy_oil',fpm_mg_sm3=3.05,cpm_mg_sm3=14.20,reference_o2_percent=4),
                      dict(fuel='lng',fpm_mg_sm3=.05,cpm_mg_sm3=.50,reference_o2_percent=15)],
        coefficient_adopted=False,ready_for_mass_calculation=False,locator='PDF3쪽 표1/PDF7쪽 식1·표4·표5',
        reasons=['식1은 농도mg/Sm³인데10^-9를 사용해 mg→kg10^-6과 불일치. 유량/원자료 미확보로 임의1000배 수정 금지.',
                 '표5 LNG계수controlled LNB/SCR, 초록/결론uncontrolled가 상충.',
                 'kg/km³의kilo부피·용량MWh표기와 발전량 경계 추가 검토 필요.',
                 'FPM총량·FPM2.5·CPM·TPM을 구분. CPM을 모두PM2.5로 간주하거나 기존TMS/TSP에 이중 가산하지 않음.',
                 'CPM은1차 응축성 성분이며 대기 중 NOx/SOx/NH3 2차 화학생성과 같은 항목이 아님.'])
    manifest=dict(sources=sources,not_secured=[
        '실제 감전동 대안 보일러의 용량·버너별 현장 NOx/PM2.5·계량 연료·전체O&M',
        '김2021 반복측정 원시값·가스터빈 실제 발전량/연료 경계·부분부하 배출곡선',
        '해양보일러 SCR2023 본문 PDF: 현재403/429, 부하별 수치 모델 적용 보류',
        '나라호 동일현장 AMP 설치·유지관리 정산원장: 이번 추가 공식검색에도 미확보'],
        excluded_transport=dict(challenge_page='kim2021_lng_page.html (Client Challenge, 논문 아님)',
                                kci_preview='kim2021_kci_preview.pdf (공개1쪽, 전체원문 아님)'))
    hashes={name:freeze(name,obj) for name,obj in [('profiles.json',measured),('heating_context.json',context),
            ('particle_scope_audit.json',particle),('source_manifest.json',manifest)]}
    freeze('audit.json',dict(outputs=hashes,full_original_pages=11,reviewed_kim_pages=[3,6,8,9],
                            reviewed_keei_pages=[54,60],profile_count=len(profiles),raw_source_count=len(sources)))
    print('보일러2군·가스터빈2군 / 물질별 후단계수 / 난방기준선·입자범위 검토')


if __name__=='__main__':main()
