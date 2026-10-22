"""Extract auditable rows from originals using the bundled PDF runtime."""
from pathlib import Path
import json
import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

from pypdf import PdfReader

ROOT=Path(__file__).resolve().parents[2]
RAW=ROOT/'clicomap/data/raw/domestic_policy_cases_2026-10-23'
OUT=ROOT/'data/domestic_policy_cases/2026-10-23'


class Text(HTMLParser):
    def __init__(self): super().__init__(); self.parts=[]
    def handle_data(self,s): self.parts.append(s.strip())


def html(path):
    parser=Text();parser.feed(path.read_text(encoding='utf-8'))
    return ' '.join(parser.parts)


def main():
    heat=PdfReader(RAW/'heat_house_article.pdf')
    months=[]
    for index in (10,11):
        for line in heat.pages[index].extract_text().splitlines():
            match=re.fullmatch(r'(\d{1,2})\s+([−\-\d.]+)\s+([\d.]+)\s+([\d.]+)\s+([\d.\-]+)\s+([\d.\-]+)\s+(\d+)',line.strip())
            if match:
                m,t,sh,dhw,cop,dcop,power=match.groups()
                months.append(dict(month=int(m),outdoor_c=float(t.replace('−','-')),sh_kwh=float(sh),
                    dhw_kwh=float(dhw),sh_cop=None if cop=='-' else float(cop),
                    dhw_cop=None if dcop=='-' else float(dcop),power_kwh=int(power),pdf_page=index+1))
    assert len(months)==12 and len({m['month'] for m in months})==12
    root=ET.parse(RAW/'indoor_testbed.xml')
    paragraphs=[' '.join(p.itertext()) for p in root.findall('.//p')]
    assert any('8.4 m, 7.2 m, and 2.6 m' in p for p in paragraphs)
    table=' '.join(root.find(".//table-wrap[@id='ijerph-19-15666-t005']").itertext())
    assert '92.3' in table and '230.9' in table and '369.4' in table
    assert any('41.5%' in p and '35%' in p for p in paragraphs)
    field=ET.parse(RAW/'indoor_kindergarten.xml')
    field_text=' '.join(field.getroot().itertext())
    assert all(t in field_text for t in ['Daejeon','57.42','324','254','207'])
    amp=PdfReader(RAW/'amp_cni_2020.pdf')
    assert all(x in amp.pages[41].extract_text() for x in ['대천항','232','653'])
    assert '대산항' in amp.pages[63].extract_text()
    contract=html(RAW/'indoor_ulsan_contract.html')
    assert all(x in contract for x in ['1,004,400원','753,300원','251,100원'])
    payments=re.findall(r'(2026-\d\d-\d\d)\s+83,700원',contract)
    assert len(payments)==9
    bpa=html(RAW/'amp_bpa_investment.html')
    assert '20개소 설치에 210억 원' in bpa
    support=html(RAW/'heat_jangseong_support.html')
    assert '1,400만원' in support and '980만원' in support
    gov=PdfReader(RAW/'heat_government_2021.pdf')
    assert '9억원,100RT' in gov.pages[214].extract_text().replace(' ','')
    out=dict(schema=1,heat_months=months,indoor_dimensions_m=[8.4,7.2,2.6],
             indoor_three_filter_flow_m3h=92.3,indoor_single_pass_fraction=.415,
             kindergarten=dict(area_m2=57.42,closed_infiltration_m3h=16,open_infiltration_m3h=207,
                 ventilation_m3h=254,stated_cadr_m3h=324,mixing_factor=.5,vent_filter_efficiency=.35),
             amp_berth_mwh={'관공서 부두':232,'해경 부두':653},
             indoor_contract=dict(total_krw=1004400,paid_krw=753300,remaining_krw=251100,payment_dates=payments),
             bpa_reported_investment_krw=21000000000,bpa_sites=20,
             kwater_reported_project_cost_krw=900000000,kwater_capacity_rt=100,
             support_cap_krw=14000000,support_grant_cap_krw=9800000,
             rejected_extractions=[dict(source='heat_geumcheon_contract.html',
                 reason='수집된 동적 목록 페이지에서 검색 색인의 83,495,000원 계약을 재확인하지 못함; 숫자 사용 제외')])
    (OUT/'extracted.json').write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n',encoding='utf-8',newline='\n')
    print('Extracted 12 heat months, 2 AMP berths, indoor testbed and 9 paid instalments. Dynamic contract listing excluded.')


if __name__=='__main__': main()
