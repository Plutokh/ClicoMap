"""Export the explicit peak-load example without interpreting unmet heat as savings."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
from clicomap.data_access.heating_dispatch import BUNDLE, load_heating_dispatch
from clicomap.planning.heating_dispatch import assess, example_request
from clicomap.planning.documents import dumps
from clicomap.reporting.heating_dispatch import html_report, csv_report


def main():
    doc = assess(load_heating_dispatch(),example_request())
    for name,value in [('heating-dispatch-review.json',dumps(doc)+'\n'),
                       ('heating-dispatch-review.html',html_report(doc)),
                       ('heating-dispatch-review.csv',csv_report(doc))]:
        (BUNDLE/name).write_bytes(value.encode('utf-8'))
    print('설명용2구간140kWh 수요·29.676kWh 부족·동일서비스비용 미산출3형식 내보내기')


if __name__ == '__main__':
    main()
