"""Freeze public method references; these are not Korean project observations."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

import collect_regional_roads as collector

ROOT = Path(__file__).resolve().parents[2]
SOURCES = [
    dict(name='epa_stack_mass.pdf', url='https://www.epa.gov/sites/production/files/2015-05/documents/plain_english_guide_to_the_part_75_rule.pdf'),
    dict(name='epa_indoor_model.txt', url='https://nepis.epa.gov/Exe/ZyPURL.cgi?Dockey=P100LTIP.TXT'),
    dict(name='epa_indoor_model.pdf', url='https://nepis.epa.gov/Exe/ZyPDF.cgi?Dockey=P100LTIP.pdf'),
    dict(name='epa_shore_assessment.pdf', url='https://nepis.epa.gov/Exe/ZyPDF.cgi?Dockey=P1016C86.pdf', source_page='https://www.epa.gov/ports-initiative/shore-power-technology-assessment-us-ports'),
    dict(name='doe_heat_pump.pdf', url='https://www.energy.gov/sites/default/files/2022-11/Calculating%205F%20Heat%20Pump%20Performance.pdf'),
    dict(name='epa_discounting.pdf', url='https://www.epa.gov/system/files/documents/2024-12/chapter-6-guidelines-for-preparing-economic-analyses_final_508-compliant.pdf'),
]


def main():
    collector.RAW = ROOT / 'clicomap/data/raw/policy_methods_2026-10-23'
    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda r: collector.fetch(**r), SOURCES))
    target = ROOT / 'data/policy_methods/2026-10-23'
    target.mkdir(parents=True, exist_ok=True)
    doc = dict(schema=1, as_of='2026-10-23', role='method_only_not_local_observation', sources=results)
    (target/'source_manifest.json').write_text(json.dumps(doc, ensure_ascii=False, indent=2)+'\n', encoding='utf-8', newline='\n')
    print(json.dumps([dict(name=r['name'], bytes=r['bytes'], sha256=r['sha256']) for r in results]))


if __name__ == '__main__':
    main()
