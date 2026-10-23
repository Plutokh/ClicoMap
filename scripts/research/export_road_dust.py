"""Export observed collection accounting with all PM mass/causal outcomes still missing."""
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from clicomap.data_access.road_dust import BUNDLE,load_road_dust
from clicomap.planning.road_dust import assess,example_request
from clicomap.planning.documents import dumps
from clicomap.reporting.road_dust import html_report,csv_report


def main():
    doc=assess(load_road_dust(),example_request())
    for name,value in [('road-dust-review.json',dumps(doc)+'\n'),('road-dust-review.html',html_report(doc)),
                       ('road-dust-review.csv',csv_report(doc))]:
        (BUNDLE/name).write_bytes(value.encode('utf-8'))
    print('국내15회667km139kg 수거 검토·실측PM/배출감축 미산출3형식 내보내기')


if __name__=='__main__':main()
