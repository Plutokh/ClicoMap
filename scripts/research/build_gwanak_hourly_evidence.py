"""Extract a road study table and matching archived AirKorea records."""
import argparse
from collections import defaultdict
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
from zipfile import ZipFile


PDF_SHA = '4515069023e1998573cc089fac96baaaeb18117c6f678ae7bbe8e7e56c244277'
AIR_SHA = 'ce7e681efdbf08382f2005defccb7f99868170a3de7403eef4bf6519a8812ff4'
SEPTEMBER_SHA = '96de8b43fdf1a67f5c678c6461648c06529d13a523b9b22e2c1cffc14c005ebd'
PDF = 'https://www.codil.or.kr/filebank/original/RK/OTKCRK190797/OTKCRK190797.pdf?stream=T'
AIR = 'https://www.airkorea.or.kr/web/last_amb_hour_data?pMENU_NO=123'
DOWNLOAD = 'https://www.airkorea.or.kr/jfile/readDownloadFile.do?fileId=1657eebba9237&fileSeq=18'
STATIONS = {'111241', '111242', '111251', '111262', '111264', '111281'}


def checked(path, digest):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError(f'공개 원본의 식별값이 다릅니다. {path.name}')
    return raw


def road_table(pdf):
    import pdfplumber

    with pdfplumber.open(BytesIO(checked(pdf, PDF_SHA))) as document:
        lines = document.pages[110].extract_text().splitlines()
    hours = [int(value) for value in re.findall(r'(\d+)시', next(line for line in lines if line.startswith('구분 6시')))]
    prefixes = ('PM10(', 'PM2.5(', '서울대입구 ', '계 ', '통행속도 서울대입구 ')
    vectors = [[None if value == '(E)' else float(value) if '.' in value else int(value.replace(',', ''))
                for value in line.split()[-8:]] for line in lines if line.startswith(prefixes)]
    names = ('pm10', 'pm25', 'cars_sadang', 'cars_seoul_university', 'cars_total', 'speed_sadang', 'speed_seoul_university')
    if hours != list(range(6, 14)) or len(vectors) != len(names):
        raise ValueError('서울연구원 표 5-5의 시각·열을 확인해 주세요.')
    rows = [dict(hour=hour, **dict(zip(names, values))) for hour, values in zip(hours, zip(*vectors))]
    if any(row['cars_total'] != row['cars_sadang']+row['cars_seoul_university'] for row in rows):
        raise ValueError('표 5-5의 방향별 교통량 합계가 다릅니다.')
    return rows


def air_table(archive):
    from openpyxl import load_workbook

    with ZipFile(BytesIO(checked(archive, AIR_SHA))) as zip_file:
        member, = [item for item in zip_file.infolist() if item.file_size == 16683075 and item.filename.endswith('.xlsx')]
        month = zip_file.read(member)
    if sha256(month).hexdigest() != SEPTEMBER_SHA:
        raise ValueError('에어코리아 9월 파일의 식별값이 다릅니다.')
    book = load_workbook(BytesIO(month), read_only=True, data_only=True)
    stations, days = {}, defaultdict(dict)
    try:
        rows = iter(book['Data'].values)
        if next(rows) != ('지역','망','측정소코드','측정소명','측정일시','SO2','CO','O3','NO2','PM10','PM25','주소'):
            raise ValueError('에어코리아 원표의 열을 확인해 주세요.')
        for area, network, code, name, label, _, _, _, _, pm10, pm25, address in rows:
            code = str(code)
            if code not in STATIONS or not isinstance(label, int) or not 2018090101 <= label <= 2018090824:
                continue
            station = dict(area=area, network=network, name=name, address=address)
            if stations.setdefault(code, station) != station or label in days[code]:
                raise ValueError(f'{code} 측정소 주소 또는 시각이 중복됩니다.')
            days[code][label] = [value if isinstance(value,(int,float)) and value >= 0 else None for value in (pm10,pm25)]
    finally:
        book.close()
    labels = [2018090000+day*100+hour for day in range(1,9) for hour in range(1,25)]
    if set(stations) != STATIONS or any(set(rows) != set(labels) for rows in days.values()):
        raise ValueError('참조 측정소의 시간 행이 맞지 않습니다.')
    return {code:dict(stations[code], days={f'2018-09-{day:02d}': [days[code][2018090000+day*100+hour] for hour in range(1,25)]
                                            for day in range(1,9)}) for code in sorted(stations)}


def build(pdf, archive):
    return dict(version='gwanak-road-hourly-v1', day='2018-09-08', timezone='Asia/Seoul', passage_hour=9,
                study_hours=[7,13], field_site='관악장애인복지관 주차장 · 사당 방향 차로 옆',
                source=dict(field=dict(url=PDF, sha256=PDF_SHA, pages=[111,112], table='5-5'),
                            air=dict(url=AIR, download=DOWNLOAD, archive_sha256=AIR_SHA, month_sha256=SEPTEMBER_SHA,
                                     sheet='Data', labels='01~24시 원문 유지', period=['2018-09-01','2018-09-08'])),
                field=road_table(pdf), stations=air_table(archive))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for argument in ('pdf','archive','output'):
        parser.add_argument(argument,type=Path)
    args = parser.parse_args()
    args.output.write_bytes((json.dumps(build(args.pdf,args.archive),ensure_ascii=False,separators=(',',':'),allow_nan=False)+'\n').encode())
