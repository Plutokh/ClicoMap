"""Collect Korean case originals separately from frozen earlier research."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

import collect_regional_roads as collector

ROOT=Path(__file__).resolve().parents[2]
SOURCES=[
    dict(name='heat_house_article.html',url='https://www.mdpi.com/1996-1073/19/1/155'),
    dict(name='indoor_testbed_article.html',url='https://www.mdpi.com/1660-4601/19/23/15666'),
    dict(name='indoor_kict.html',url='https://www.kict.re.kr/board.es?act=view&bid=pressrls&list_no=17054&mid=a10501050000&tag='),
    dict(name='amp_cni_2020.pdf',url='https://www.cni.re.kr/main/contents/report/down?gcd=AC0000073230&seq=1'),
    dict(name='heat_government_2021.pdf',url='https://www.evaluation.go.kr/upload2/atch/eval/20220314170151228.pdf'),
    dict(name='indoor_ulsan_contract.html',url='https://www.ulsan.go.kr/contract/contract_info/private_contract/all?idx=202600210240&mode=view'),
    dict(name='indoor_testbed.xml',url='https://www.ebi.ac.uk/europepmc/webservices/rest/PMC9740050/fullTextXML',source_page='https://doi.org/10.3390/ijerph192315666'),
    dict(name='heat_house_article.pdf',url='https://mdpi-res.com/d_attachment/energies/energies-19-00155/article_deploy/energies-19-00155.pdf',source_page='https://doi.org/10.3390/en19010155'),
    dict(name='amp_bpa_investment.html',url='https://www.busanpa.com/board/view.do?boardId=BBS_0000001&dataSid=27879&menuCd=DOM_000000101002003000&paging=ok&startPage=4'),
    dict(name='heat_geumcheon_contract.html',url='https://www.geumcheon.go.kr/portal/tcmSummaryAllList.do?key=276&pageIndex=458&pageUnit=10&rep=1&searchCltNm=&searchCtrtKndCd=&searchCtrtTrgtNm=&searchGofNm='),
    dict(name='heat_jangseong_support.html',url='https://www.jangseong.go.kr/home/www/news/jangseong/announcement/show/29567?page=3'),
    dict(name='indoor_kindergarten.xml',url='https://www.ebi.ac.uk/europepmc/webservices/rest/PMC10674382/fullTextXML',source_page='https://pmc.ncbi.nlm.nih.gov/articles/PMC10674382/'),
]


def main():
    collector.RAW=ROOT/'clicomap/data/raw/domestic_policy_cases_2026-10-23'
    target=ROOT/'data/domestic_policy_cases/2026-10-23'
    previous=json.loads((target/'collection.json').read_text(encoding='utf-8')) if (target/'collection.json').exists() else []
    failed={r['name']:r for r in previous if r.get('status')=='unavailable'}
    def collect(entry):
        if entry['name'] in failed: return failed[entry['name']]
        try: return collector.fetch(**entry)
        except Exception as exc: return dict(name=entry['name'],url=entry['url'],status='unavailable',error=str(exc))
    with ThreadPoolExecutor(max_workers=3) as pool: results=list(pool.map(collect,SOURCES))
    target.mkdir(parents=True,exist_ok=True)
    (target/'collection.json').write_text(json.dumps(results,ensure_ascii=False,indent=2)+'\n',encoding='utf-8',newline='\n')
    for r in results: print(json.dumps({k:r[k] for k in ('name','bytes','status','error') if k in r},ensure_ascii=False))


if __name__=='__main__': main()
