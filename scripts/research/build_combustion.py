"""Freeze visually reviewed stationary factors; reuse the original VII receipt.

Run with bundled Python/pypdf. Raw files and older research bundles are read only.
Table cells reviewed at PDF49/54/65/66/70 and reduction II PDF41/42.
"""
from hashlib import sha256
import json
from pathlib import Path
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT/'clicomap/data/raw/combustion_factors_2026-10-23'
OUT = ROOT/'data/combustion/2026-10-23'


def freeze(name, obj):
    payload = (json.dumps(obj,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+'\n').encode()
    path = OUT/name
    if path.exists():
        if path.read_bytes() != payload:
            raise ValueError('Frozen output differs: '+name)
    else:
        with path.open('xb') as stream:
            stream.write(payload)
    return sha256(payload).hexdigest()


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    sources = []
    titles = {
        'capss_reduction_ii_2025.pdf':'국가 대기오염물질 배출 감축량 산정방법 편람II (2025.3)',
        'capss_reduction_ii_2025_page.html':'감축편람II 공식 배포 (2025-03-18)',
        'energy_conversion_2017.html':'에너지법 시행규칙 2017-12-28 개정문·열량 환산표',
        'energy_conversion_2022.pdf':'에너지법 시행규칙 별표 2022-11-21 개정 열량 환산표',
        'capss_factors_2012.pdf':'2012 CAPSS 적용 계수 (2015.2 편집, 과거 참고)',
        'capss_factors_2012_page.html':'과거 계수 공식 배포',
        'keei_kip2020_14.pdf':'에너지경제연구원 KIP2020-14',
        'kci_lng_boilers_2004.html':'국내 LNG 보일러 30대 연구 초록 (2004)',
        'wood_boilers_2018.pdf':'국내 목재펠릿 산업용 보일러 배출 연구 (2018)',
        'wood_boilers_2018.html':'목재펠릿 보일러 논문 원문 HTML',
        'busan_lng_boilers_2017_summary.pdf':'부산2017 LNG 보일러 배출계수 산정 연구 요약',
        'busan_photochemical_policy_2024.pdf':'부산 광화학 모델 정책분석 (실제 발행2025, 모의2023)',
    }
    for name,title in titles.items():
        r=json.loads((RAW/(name+'.source.json')).read_text(encoding='utf-8'))
        b=(RAW/name).read_bytes()
        if sha256(b).hexdigest()!=r['sha256']:
            raise ValueError('Raw source changed: '+name)
        sources.append(dict(r,id=name,title=title,path=(RAW/name).relative_to(ROOT).as_posix()))
    old=ROOT/'clicomap/data/raw/road_update_2026-10-07/capss_manual_vii.pdf'
    r=json.loads(Path(str(old)+'.source.json').read_text(encoding='utf-8'))
    if sha256(old.read_bytes()).hexdigest()!=r['sha256']:
        raise ValueError('VII raw source changed')
    sources.append(dict(r,id=old.name,title='CAPSS 산정방법 편람VII (공식 배포2025-04-29)',
                        url=r['request_url'],path=old.relative_to(ROOT).as_posix(),reused=True))
    reader=PdfReader(old)
    for page,anchors in [(49,['Uncontrolled','Controlled']),
                         (54,['LNG','3.7','2.18']), (65,['CF','Controlled']),
                         (66,['3.7','6.04','0.0025','0.04831']), (70,['3.7','공정로'])]:
        t=reader.pages[page-1].extract_text() or ''
        if not all(x in t for x in anchors):
            raise ValueError('Reviewed page anchor changed: '+str(page))
    def factor(fid,label,fuel,page,nox,pm,controlled=False,unit='1000m3'):
        return dict(id=fid,label=label,fuel=fuel,activity_unit=unit,
            coefficient_unit='kg/'+unit,nox=nox,pm25=pm,controlled=controlled,
            source_id=old.name,locator=f'PDF{page}쪽/인쇄{page-28}쪽',
            edition_year=2025,field_measurement_year=None,
            status='인벤토리 산정계수 대용; 해당 현장의 실측 배출계수 아님',
            control_method_locator='PDF65쪽/인쇄37쪽' if page>=65 else 'PDF49쪽/인쇄21쪽',
            provenance='일반 연료: 환경부2007·US EPA1995~2008 등. PM2.5는 PM10 분율 적용. 방지적용 부생가스:2021연구.')
    factors=[factor('industrial_lng_boiler','제조업 1·2·3종 보일러 LNG','LNG',66,3.7,.03),
             factor('industrial_lng_furnace','제조업 공정로 LNG','LNG',70,3.7,.03),
             factor('residential_lng_boiler','주거용 1·2·3종 보일러 LNG','LNG',54,3.7,.03),
             factor('industrial_lng_turbine','제조업 가스터빈 LNG','LNG',66,6.04,.036),
             factor('industrial_lpg_boiler','제조업 1·2·3종 보일러 LPG','LPG',66,2.28,.07,unit='kL'),
             factor('residential_lpg_boiler','주거용 1·2·3종 보일러 LPG','LPG',54,2.18,.07,unit='kL'),
             factor('industrial_bfg_boiler','제조업 보일러 고로가스 (방지 적용)','BFG',66,.2001,.0025,True),
             factor('industrial_cog_boiler','제조업 보일러 코크스가스 (방지 적용)','COG',66,.04831,None,True)]
    payload=dict(factors=factors,heat_values=[
        dict(id='energy2017',gross=43.1,net=38.9,unit='MJ/Nm3',normal_conditions='0℃·1atm',
             source_id='energy_conversion_2017.html',locator='2017-12-28 별표 도시가스(LNG)·비고6'),
        dict(id='energy2022',gross=42.7,net=38.5,unit='MJ/Nm3',normal_conditions='0℃·1atm',
             source_id='energy_conversion_2022.pdf',locator='2022-11-21 별표 도시가스(LNG)·비고6')],
        boiler_program_reference=dict(nox_kg_per_boiler_year=3.6,
            source_id='capss_reduction_ii_2025.pdf',locator='PDF41~42쪽/인쇄39~40쪽',
            original_value=.0036,original_unit='tonne/boiler/year',
            basis='2017 대책별 삭감량 산정연구에 근거한 정책 단위감축량',
            scope='친환경 가정용 가스보일러 설치·교체 지원. 지원 실적 대수 필요.',
            limit='NOx20ppm 이하·효율92% 이상 인증 설명은 질량계수 아님. 277세대 지열 전환에 이 수치를 곱하거나 연료기준 감축량에 더하지 않음.'),
        limitations=[
            '발행2025를 현장 측정2025로 해석하지 않음. 현대 저녹스·콘덴싱 보일러나 세부 용량/연식/부하에 자동 적용 불가.',
            'LNG 원문 단위는 kg/천m³. 현장 Nm³와 온도·압력 기준을 맞춘다는 별도 가정이 필요.',
            'LPG 원문 단위는 kg/kL. LNG 기체부피나 LPG 질량과 직접 혼용하지 않음.',
            '미확보 방지효율을0으로 채우지 않음. 이미 방지적용된 부생가스 계수에 효율을 이중 적용하지 않음.',
            '총발열량/순발열량·기준연도는 선택 기록. 법정 평균 발열량은 현장 공급가스 분석값이나 월별 청구 열량이 아님.',
            '고정 계수×활동량은 선형 인벤토리 계산. 부하별 연소·기동·열회수 성능·2차 생성·농도·건강 인과모델은 아님.'])
    manifest=dict(sources=sources,exclusions=[
        dict(source_id='capss_factors_2012.pdf',reason='과거 자료. 최신 VII 기존 수집본을 우선 재사용.'),
        dict(source_id='kci_lng_boilers_2004.html',reason='초록 NOx1.84/2.09kg/m³ 표기의 분모 의심. 원문 미확보로 임의1000배 수정 금지.'),
        dict(source_id='wood_boilers_2018.pdf',reason='본문·표의 목재 계수1.63/1.82g/kg 및 산소조건 차이. LNG0.96g/kg은 다른 저녹스 산업군·질량 분모여서 현장 전용 보류.'),
        dict(source_id='busan_lng_boilers_2017_summary.pdf',reason='연구 수행은 확인되나 공개1쪽 요약에 수치 계수 없음.'),
        dict(source_id='busan_photochemical_policy_2024.pdf',reason='2023 부산 CO+NOx 공동감축 모의. 표/본문 질산염 값·산업 분류 불일치 및 시나리오 입력 미확보. 단일 NOx→PM2.5 환산계수로 사용하지 않음.')],
        unavailable=[
            '씨피코리아·세진 사업연도·전후 원계량·실제 지급·완전한 연간 O&M',
            '씨피코리아 열회수 펌프 등 부대 전력 증감',
            '감전동 가구부하 반사실 대안의 실제 연료·MJ 총/순 기준·월별 공급 발열량',
            '각 사례의 실제 연소설비 분류·용량·연식·버너·오염물질별 방지효율',
            '나라호 동일 현장 AMP 설치비·전용 유지관리 원장: 공식 공개 검색에서 추가 확보 못함',
            '전국 급전 가중·한계 전력 계수 및 현장 농도·2차 생성 반응'])
    hashes={n:freeze(n,obj) for n,obj in [('source_manifest.json',manifest),('factors.json',payload)]}
    freeze('audit.json',dict(outputs=hashes,reviewed_pdf_pages=[49,54,65,66,70],
        reduction_reviewed_pdf_pages=[41,42],factor_count=len(factors),raw_sources=len(sources)))
    print('8개 설비·연료 계수 / 발열량2판 / 원문13건 (VII 재사용 포함)')


if __name__=='__main__':
    main()
