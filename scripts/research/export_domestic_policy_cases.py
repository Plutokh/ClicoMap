"""Build four-case review exports and a runnable evidence notebook."""
from hashlib import sha256
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2];sys.path.insert(0,str(ROOT))
from clicomap.data_access.domestic_cases import load_cases,BUNDLE
from clicomap.planning.domestic_cases import report
from clicomap.planning.documents import dumps
from clicomap.reporting.domestic_cases import html_report,csv_report


def main():
    data=load_cases()
    docs=[report(c,data['versions']) for c in data['cases']]
    (BUNDLE/'domestic-cases.html').write_text(html_report(docs,data['sources'])+'\n',encoding='utf-8',newline='\n')
    (BUNDLE/'domestic-cases.csv').write_bytes(csv_report(docs))
    (BUNDLE/'domestic-cases.json').write_text(dumps(docs)+'\n',encoding='utf-8',newline='\n')
    audit=json.loads((BUNDLE/'audit.json').read_text(encoding='utf-8'))
    audit['exports']={n:sha256((BUNDLE/n).read_bytes()).hexdigest() for n in ['domestic-cases.html','domestic-cases.csv','domestic-cases.json']}
    if (BUNDLE/'review.ipynb').exists():audit['notebook_sha256']=sha256((BUNDLE/'review.ipynb').read_bytes()).hexdigest()
    (BUNDLE/'audit.json').write_text(dumps(audit)+'\n',encoding='utf-8',newline='\n')
    print('4 cases exported; observed-record results only; no lifecycle NPV or validated policy effects.')


if __name__=='__main__':main()
