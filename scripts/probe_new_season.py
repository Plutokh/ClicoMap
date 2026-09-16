"""Inspect official source availability without exposing new PM outcomes."""
import hashlib
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import zipfile
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from clicomap.pipeline.common import DATA, fingerprint, write_json

OUT = DATA / 'raw/season_validation_v1'
PAGE = 'https://www.airkorea.or.kr/web/last_amb_hour_data?pMENU_NO=123'


def fetch(url, path, form=None):
    if path.exists():
        return path.read_bytes()
    request = Request(url, data=urlencode(form).encode() if form else None,
        headers={'User-Agent':'ClicoMap-research/1.0','Referer':PAGE})
    with urlopen(request, timeout=50) as response:
        body = response.read(4*1024*1024+1)
        if len(body)>4*1024*1024:
            raise ValueError('Availability probe too large')
        path.write_bytes(body)
        write_json(path.with_suffix('.source.json'),{'request':url,'form':form,'content_type':response.headers.get('Content-Type'),
            'content_disposition':response.headers.get('Content-Disposition'),'source':fingerprint(path),'kind':'availability_only'})
    return body


def run():
    archive = OUT / 'airkorea_2026.zip'
    with zipfile.ZipFile(archive) as z:
        names = [i.filename for i in z.infolist() if not i.is_dir()]
    station_data = json.loads(fetch('https://www.airkorea.or.kr/web/statistic/getStationLIst?mang_code=3&district=02', OUT/'seoul_stations.json'))
    station = str(station_data['stationList'][0]['STATION_CODE'])
    reports = []
    for month, a, b in [('02','2026-02-26','2026-02-28'),('03','2026-03-01','2026-03-03'),('04','2026-04-01','2026-04-03'),('05','2026-05-01','2026-05-03')]:
        form = {'mang_code':'3','district':'02','from_date':a,'to_date':b,'station_list_':station,
                'station_list_cnt':'1','flag':'Y','windowid':'clicomap-season-probe'}
        path = OUT / f'final_hour_probe_{month}.bin'
        raw = fetch('https://www.airkorea.or.kr/web/lastAmbHourDataExcel_',path,form)
        # Availability only: never print table cells or pollutant measurements.
        decoded = raw.decode('utf-8',errors='replace')
        report = {'month':month,'bytes':len(raw),'zip':raw.startswith(b'PK'),'ole':raw.startswith(bytes.fromhex('d0cf11e0')),
            'date_stamp_matches':len(re.findall(r'2026'+month+r'\d{4}',decoded)),
            'no_data_message':any(s in decoded for s in ['데이터가 없습니다','자료가 없습니다','조회된 데이터가 없']),
            'source':fingerprint(path),'outcomes_exposed':False}
        if report['ole'] or report['zip']:
            first=pd.read_excel(path,engine='calamine',header=None,usecols=[0]).iloc[:,0].astype(str)
            report['first_column_rows']=len(first)
            report['dated_rows_in_requested_month']=int(first.str.contains('2026[-/]?'+month,regex=True).sum())
        reports.append(report)
        print(json.dumps({k:v for k,v in report.items() if k!='source'}),flush=True)
    write_json(OUT/'availability.json',{'archive':fingerprint(archive),'members':names,'probes':reports,
        'new_target_values_read_for_model_or_selection':False,'protocol':fingerprint(DATA.parent.parent/'examples/season_calibration_protocol_v1.json')})


if __name__ == '__main__':
    try:
        run()
    except Exception as exc:
        print(json.dumps({'error_type':type(exc).__name__,'detail':'Availability probe stopped; inspect saved metadata, no target values printed'}),flush=True)
        raise SystemExit(1) from None
