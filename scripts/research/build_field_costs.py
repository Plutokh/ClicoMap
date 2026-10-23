"""Freeze public site totals, distinct projects and unit-price award evidence."""
from decimal import Decimal, ROUND_FLOOR
from hashlib import sha256
from html import unescape
import json
from pathlib import Path
import re

ROOT=Path(__file__).resolve().parents[2]
RAW=ROOT/'clicomap/data/raw/field_costs_2026-10-23'
OUT=ROOT/'data/field_costs/2026-10-23'
EXPECTED={2018:'fd5efcbbdc5328c602f1a264ee6f97a8b75ade549414dee560883dd7bc5cee85',
    2019:'5ab843c280cb0cf62ab5bf76d5ed3eb9bf31b95c330a7421e882153affb75546',
    2020:'73bb41c762d8ad40544dcdab40e5067d7032394905b47b04d97d8dd05fa3ef17',
    2021:'5233d32c546ed372407d0bd466880af11abf1cad350d7a38fdd2ca007eddd2cd',
    2022:'1aecd816c004971944d09343f8bd4b2aea4be3f482649c8d55c15ec362c03ee4'}


def dump(name,obj):
    body=(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode()
    path=OUT/name
    if path.exists():
        if path.read_bytes()!=body:raise ValueError('Frozen evidence differs: '+name)
    else:
        with path.open('xb') as f:f.write(body)


def section(s,key):
    start=s.index(key);end=s.index('<!-- //',start)
    return unescape(re.sub(r'\s+',' ',re.sub('<[^>]*>',' ',s[start:end]))).strip()


def source(name,title,locator):
    path=RAW/name
    receipt=path.with_suffix('.receipt.json')
    if not receipt.exists():receipt=Path(str(path)+'.source.json')
    r=json.loads(receipt.read_text(encoding='utf-8'));b=path.read_bytes()
    if sha256(b).hexdigest()!=r['sha256'] or len(b)!=r['bytes']:raise ValueError('Raw SHA: '+name)
    return dict(id=name,title=title,url=r['url'],sha256=r['sha256'],bytes=len(b),
        path=path.relative_to(ROOT).as_posix(),locator=locator,
        source_page='https://www.env-info.kr/member/open/companyTotalInfoSearch.do' if name.startswith('envinfo') else 'https://econtract.kdhc.co.kr/splogin.do',
        status='확보한 공개 원문',request_method=r.get('method','GET'),request_json=r.get('request_json'),
        retrieved_at_utc=r.get('retrieved_at_utc',r.get('fetched_at')))


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    sources=[];annual=[]
    for year,digest in EXPECTED.items():
        name=f'envinfo_yongin_{year}.html';b=(RAW/name).read_bytes()
        assert sha256(b).hexdigest()==digest
        s=b.decode();air=section(s,'<!-- 의무 14.');inv=section(s,'<!-- 의무 12.')
        assert '한국지역난방공사_용인지사' in s
        masses=[float(v.replace(',','')) for v in re.findall(r'(?:질소산화물\(Nox\)|황산화물\(SOX\)|먼지\(PM\))\s+([\d.,]+)\s+ton',air)]
        assert len(masses)==3
        total=float(re.search(r'총배출량\s+([\d.,]+)\s+ton',air)[1].replace(',',''))
        assert abs(sum(masses)-total)<1e-8
        i=s.index('에너지 총 사용량')
        stored=dict(re.findall(r'class="(year|value|postValue)" value="([^"]+)"',s[i:i+1800]))
        assert int(stored['year'])==year
        tj=Decimal(stored['value'])*(Decimal('.0418605') if year<2021 else 1)
        annual.append(dict(year=year,source_id=name,site_id='yongin_branch',
            nox_t=masses[0],sox_t=masses[1],pm_unresolved_t=masses[2],pm25_t=None,total_air_reported_t=total,
            energy_native_value=stored['value'],energy_native_unit='TOE' if year<2021 else 'TJ',
            energy_tj=float(tj),energy_display_tj=str(tj.quantize(Decimal('.001'),rounding=ROUND_FLOOR)),
            investment_table_status='사업별 총투자비 보고' if '총투자비' in inv else '공란·0 아님',
            actual_annual_om_krw=None,scope='용인·동백 열원 포함 지사 연간 보고, 호기별 동시 원계량 아님',
            locator='의무1 사업현황 / 의무8 에너지 총사용량 / 의무12 투자 / 의무13 시설 / 의무14 배출'))
        sources.append(source(name,f'용인지사 {year}년 공개 환경정보','의무1·5·8·12·13·14'))
    js=(RAW/'envinfo_exchangeEnergy.js').read_text(encoding='utf-8')
    assert 'tj : 0.0418605' in js and 'opt.year < 2021' in js and 'Math.floor' in js
    text2021=(RAW/'envinfo_yongin_2021.html').read_text(encoding='utf-8')
    assert '증기보일러 사용중지' in text2021 and '2020년4월부터' in text2021
    sources.append(source('envinfo_exchangeEnergy.js','공식 환경정보 에너지 단위 환산 코드','perToe / replaceToeToTj / toFixed'))
    projects=[dict(id='yongin2019',label='2019 용인#3·동백#1,2 버너3기',source_id='envinfo_yongin_2019.html',
        start='2019-05-22',end='2019-12-31',equipment=['yongin_3','dongbaek_1','dongbaek_2'],
        reported_total_investment_krw=1428000000,reported_unit='1428 백만원',
        permit_forecast_nox_t_year=64.7,reported_operating_days=89,
        control_groups=[dict(id='yongin_3',label='용인#3',before=.6892,after=.81),
                        dict(id='dongbaek_12',label='동백#1,2',before=.5471,after=.81)]),
        dict(id='yongin2020',label='2020 용인#1,2 버너2기',source_id='envinfo_yongin_2020.html',
        start='2019-12-20',end='2020-07-31',equipment=['yongin_1','yongin_2'],
        reported_total_investment_krw=848504000,reported_unit='848.504 백만원',
        permit_forecast_nox_t_year=22.,reported_operating_days=89,
        control_groups=[dict(id='yongin_12',label='용인#1,2',before=.6892,after=.81)])]
    for p in projects:
        s=(RAW/p['source_id']).read_text(encoding='utf-8')
        text=section(s,'<!-- 의무 12.')
        assert str(p['permit_forecast_nox_t_year']).removesuffix('.0') in text
        assert p['reported_unit'].split()[0] in text.replace(',','')
        assert all(x in text for x in ['81%','89일','허가증'])
        assert '총투자비' in section(s,'<!-- 의무 05.')
        p.update(site_id='yongin_branch',locator='의무12 투자 (의무5 중복 등록은 합계 제외)',
            money_status='사업장 총투자비 보고, 실제 지급·VAT·가격기준 세부 미확인',
            effect_status='허가증·89일 가동 기준 향후 예상량, 실측 감축·인과효과 아님',
            actual_annual_om_krw=None,paid_installation_krw=None,measured_equipment_reduction_kg=None)
    names=['kdhc_es_sucbid.html','kdhc_em_bidsucnotice.html','kdhc_bidsucnotice_list.html',
           'kdhc_bidsucnotice_detail.html','kdhc_yongin_measurement_2022_list.json','kdhc_yongin_measurement_2022_detail.json']
    for name in names:sources.append(source(name,'공식 공개 낙찰 조회 · '+name,'공개 조회 구성/공고306100-22014'))
    award=json.loads((RAW/names[-1]).read_text(encoding='utf-8'))['bidInfo']
    assert award['bid_no']=='306100-22014' and '단가계약' in award['case_nm']
    bid_files=['kdhc_es_bid.html','kdhc_em_bidnotice.html','kdhc_bidnotice_list.html','kdhc_bidnotice_detail.html',
        'kdhc_bidnotice_c_view.html','kdhc_yongin_measurement_2022_bidlist.json','kdhc_yongin_measurement_2022_bidview.json',
        'kdhc_attachgrid.html','kdhc_yongin_measurement_2022_attachlist.json','kdhc_yongin_measurement_2022_addlist.json',
        'kdhc_public_util.js','kdhc_public_attach.html']
    for name in bid_files:sources.append(source(name,'공식 공개 입찰 근거 · '+name,'원 공고306100-22014 / 첨부 목록·공개 조회 구성'))
    bid=json.loads((RAW/'kdhc_yongin_measurement_2022_bidview.json').read_text(encoding='utf-8'))['bidInfo']
    assert bid['bid_no']==award['bid_no'] and bid['prep_base_amt']==2067340 and bid['pres_amt']==24121350
    contracts=dict(contracts=[dict(id='yongin_monitor2022',site_id='yongin_branch',
        title=award['case_nm'],notice_no=award['bid_no'],award_date='2022-05-25',
        award_amount_raw=award['notice_sucbid_amt'],estimated_price_raw=award['notice_sche_amt'],
        awardee=award['bid_cust_nm'],source_id=names[-1],bid_source_id='kdhc_yongin_measurement_2022_bidview.json',
        estimated_total_including_vat_krw=bid['pres_amt'],preliminary_base_including_vat_krw=bid['prep_base_amt'],
        contract_end='2023-03-31',scope=bid['content'],
        amount_basis='단가계약 낙찰표시1822160; 추정총액24121350원·기초금액2067340원과 구분. 산출수량·원문단가표 추가확인 필요',
        annual_cost_krw=None,actual_paid_krw=None,full_annual_om_krw=None,
        matched_to_burner_increment=False)],
        limitations=['1822160을 연간 운영비로 대입하지 않음. 낙찰금액·단가·예산·실제정산은 서로 다름.',
            '대상은용인지사 온수보일러 자가측정, 종료2023-03-31. 달력2022년 실제운영비로 간주하지 않음.',
            '추정금액은VAT포함24121350원, 예비가격기초금액VAT포함2067340원. 낙찰표시액과 분모가 다름.',
            '추가첨부 목록에서 공고문·용역설명서·산출xls 식별, 파일원문·수량·실제정산은 미확보. 실제집행·증분배분 미확보.'])
    site=dict(id='yongin_branch',label='한국지역난방공사 용인지사 · 용인·동백 열원',
        comp_id='00000000000000164423',annual=annual,unit_conversion=dict(
            source_id='envinfo_exchangeEnergy.js',before_year=2021,toe_to_tj_site_rule='.0418605',display='Math.floor(value*1000)/1000',
            status='공식 사이트 재현용 규칙. 임의의 표준환산·연료별 가스활동량 아님'),
        confounders=['2019·2020 순차 버너교체와2020-04 연료탱크 비움·증기보일러 사용중지가 겹침.',
            '열공급수요·가동시간·연료구성·설비별 원자료·외부열 도입 영향 미분리.'],
        limitations=['연간 배출은 사업장 공개 보고량, 호기별 연속 관측·정책 인과감축 아님.',
            '원문 먼지(PM) 정의를 PM2.5로 치환하지 않음. 보고0도 PM2.5 영배출 증거 아님.',
            '서로 다른 물질 질량 합계는 원문 총배출 대조에만 사용, 건강피해 동일 가중 합산 아님.',
            '총에너지 기반 kg/TJ는 기술효율·연료별 배출계수가 아닌 지사 경계의 기술통계.',
            '같은 사업의 의무5/12 중복은2사업으로 제거. 설치보고액은2019/2020 역사 명목값.',
            '하수재이용57백만원·녹색구매292058130원은 대기방지 설치·운영비에서 제외.',
            '원문 예상64.7/22톤은89일 허가조건이다. 실제 이용일수·호기별 감축은 미확보.',
            '응축성·2차 생성·상류 전력·건강편익·실현NPV·실제원/kg 미산출.'])
    manifest=dict(version=1,sources=sources,unavailable=[
        '호기별 전후 질량·유량·부하·연료/공급열·실제운전일수',
        '설치 지급원장·VAT·원가 구성·가격연도 세부',
        '정비·인건비·연료·측정의 실제 연간 증분 O&M과 단가계약 정산 수량',
        '확인된 PM2.5·응축성·2차 생성과 지역 농도반응'])
    for name,obj in [('site.json',site),('projects.json',dict(projects=projects)),('contracts.json',contracts),('source_manifest.json',manifest)]:dump(name,obj)
    dump('audit.json',dict(version=1,outputs={n:sha256((OUT/n).read_bytes()).hexdigest() for n in
        ['site.json','projects.json','contracts.json','source_manifest.json']},
        profile=dict(annual_rows=5,unique_site_years=5,distinct_projects=2,duplicate_section_entries_excluded=2,
                     missing_pm25_years=5,missing_actual_om_projects=2,public_awards=1),
        preserved_source_count=len(sources),causal_effect_verified=False))
    print('확보 원문',len(sources),'연간5/투자사업2/공개낙찰1; 공란·실적·예상·가정 분리')

if __name__=='__main__':main()
