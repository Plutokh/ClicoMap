"""Extract published Table 5 cells without treating its scaled sensitivities as new CTM runs."""
from pathlib import Path
from html.parser import HTMLParser
import re, csv, json, hashlib

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / 'clicomap/data/raw/policy_response_sources_v1/kosae_2017.html'
OUT = ROOT / 'clicomap/data/processed/policy_response_sources_v1'

class Rows(HTMLParser):
    def __init__(self):
        super().__init__(); self.rows=[]; self.row=[]; self.parts=[]; self.active=False
    def handle_starttag(self, tag, attrs):
        if tag == 'tr': self.row=[]
        if tag in ('td','th'): self.parts=[]; self.active=True
        if tag == 'br' and self.active: self.parts.append(' ')
    def handle_data(self, data):
        if self.active: self.parts.append(data)
    def handle_endtag(self, tag):
        if tag in ('td','th'):
            self.row.append(' '.join(''.join(self.parts).split())); self.active=False
        if tag == 'tr': self.rows.append(self.row)

def main():
    text = RAW.read_text(encoding='utf-8')
    tables = re.findall(r'<table\b[^>]*>.*?</table>', text, re.S)
    table = next(t for t in tables if 'Annual mean' in t and 'Mobile' in t)
    parser=Rows(); parser.feed(table)
    records=[]; species=None
    for row in parser.rows:
        if len(row)==7 and row[0] in ['NOx','SO2','NH3','VOC','PPM']:
            species=row[0]; row=row[1:]
        if len(row)!=6 or row[0] not in ['Mobile','Area','Point']: continue
        for period, cell in zip(['January','April','July','October','paper_annual_proxy'], row[1:]):
            records.append(dict(source_id='kosae_2017_table5',source_region='SMA',receptor_region='SMA',
                species=species,source_class=row[0],period=period,
                published_improvement_ug_m3=float(cell.split()[0]),
                alternative_minus_reference_ug_m3=-float(cell.split()[0]),
                nominal_reduction=0.3,source_cell=cell,
                evidence_type='paper_30pct_scaled_sensitivity_estimate_not_independent_30pct_run',
                operational_use=False))
    assert len(records)==75
    assert len({(r['species'],r['source_class'],r['period']) for r in records})==75
    OUT.mkdir(parents=True,exist_ok=True)
    with (OUT/'kosae_2017_table5_reference.csv').open('w',newline='',encoding='utf-8-sig') as f:
        w=csv.DictWriter(f,fieldnames=list(records[0]));w.writeheader();w.writerows(records)
    (OUT/'kosae_2017_table5_reference.json').write_text(json.dumps(dict(
        source_url='https://www.jekosae.or.kr/_PR/view/?aidx=11433&bidx=860',
        source_sha256=hashlib.sha256(RAW.read_bytes()).hexdigest(),rows=len(records),
        simulated_months=[1,4,7,10],inventory_year=2013,meteorological_year=2014,
        source_grain='Seoul metropolitan area combined; not individual city or industrial sector',
        note='Table 5 reports 30% estimates from sensitivity analysis. Negative published improvement means concentration increase.',
        operational_use=False),indent=2),encoding='utf-8')
    print(f'Extracted {len(records)} published cells; deployment disabled')

if __name__=='__main__':main()
