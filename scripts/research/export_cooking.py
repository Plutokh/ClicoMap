"""Export source observations with mass effects and actual paid costs still missing."""
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from clicomap.data_access.cooking import BUNDLE,load_cooking
from clicomap.planning.cooking import assess,example_request
from clicomap.planning.documents import dumps
from clicomap.reporting.cooking import html_report,csv_report


def main():
    doc=assess(load_cooking(),example_request())
    for name,value in [('cooking-review.json',dumps(doc)+'\n'),('cooking-review.html',html_report(doc)),('cooking-review.csv',csv_report(doc))]:
        (BUNDLE/name).write_bytes(value.encode('utf-8'))
    print('국내5현장 PM2.5 10농도쌍·별도비용참고·미확보 경계3형식 내보내기')


if __name__=='__main__':main()
