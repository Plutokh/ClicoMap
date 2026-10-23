"""Deterministic example reports; scenarios are never promoted to site actuals."""
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))

from clicomap.data_access.matched_cases import load_cases
from clicomap.data_access.power_boundary import load_power_boundary
from clicomap.planning.documents import dumps
from clicomap.planning.energy_profiles import compare_power,integrate_fuel
from clicomap.reporting.energy_profiles import html_report,csv_report


def main():
    data=load_power_boundary();cases=load_cases();out=ROOT/'data/power_boundary/2026-10-23'
    sources={**cases['sources'],**data['sources']}
    for cid,name in [('gangneung_2017','gangneung-power'),('nara_2019_2023','nara-power')]:
        case=next(c for c in cases['cases'] if c['id']==cid)
        doc=compare_power(case,data,['kei21_coal_0','kei21_lng_cc_6'],delivery_ratio=.94,confirmed=True,
                          service_equivalent=cid=='gangneung_2017',year=2023,generator_efficiency=.9)
        doc['case_source_versions']=cases['versions']
        (out/(name+'.json')).write_text(dumps(doc)+'\n',encoding='utf-8',newline='\n')
        (out/(name+'.html')).write_text(html_report(doc,sources),encoding='utf-8',newline='\n')
        (out/(name+'.csv')).write_bytes(csv_report(doc).encode('utf-8'))
        print(name,[(r['pollutant'],r['profile'],round(r['net_replaced_kg'],6)) for r in doc['rows']])
    doc=integrate_fuel(data['engine'],[dict(load_fraction=.5,hours=1.),dict(load_fraction=.75,hours=1.)],
                       rated_shaft_kw=805.,efficiency=.94,fuel_density_kg_l=.8504,fuel_price_krw_l=1558.,confirmed=True)
    doc['source_versions']=data['versions'];name='part-load-example'
    (out/(name+'.json')).write_text(dumps(doc)+'\n',encoding='utf-8',newline='\n')
    (out/(name+'.html')).write_text(html_report(doc,data['sources']),encoding='utf-8',newline='\n')
    (out/(name+'.csv')).write_bytes(csv_report(doc).encode('utf-8'))
    print(name,doc['totals'])


if __name__=='__main__':main()
