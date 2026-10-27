"""Export one published cohort and the explicit difference from displayed-input arithmetic."""
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from clicomap.data_access.voc import BUNDLE,load_voc
from clicomap.planning.voc import assess,example_request
from clicomap.planning.documents import dumps
from clicomap.reporting.voc import html_report,csv_report


def main():
    doc=assess(load_voc(),example_request())
    for name,value in [('voc-review.json',dumps(doc)+'\n'),('voc-review.html',html_report(doc)),('voc-review.csv',csv_report(doc))]:
        (BUNDLE/name).write_bytes(value.encode('utf-8'))
    print('서울2023 자동차 도장 코호트·원문/재계산·지원액/실제지급 경계3형식 내보내기')


if __name__=='__main__':main()
