"""Transcribe KECO quarterly road alert and registered cleaning tables."""
import argparse
from datetime import date, datetime
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile


QUARTERS = dict(zip(range(52, 59), ('2025-Q1','2025-Q2','2025-Q3','2025-Q4','2026-Q1','2026-Q2','2026-Q3')))
SOURCE = 'https://www.cleanroad.or.kr/common/fileDownload.do'


def _date_time(value):
    if not value or value == '-':
        return None
    return datetime.fromisoformat(value).isoformat(sep=' ', timespec='minutes') if ' ' in value else date.fromisoformat(value).isoformat()


def build(path):
    # The product consumes the verified JSON. PDF extraction is needed for offline rebuilds only.
    from io import BytesIO
    import pdfplumber

    sources, alerts = [], []
    with ZipFile(path) as archive:
        for seq, quarter in QUARTERS.items():
            member = f'quarter-{seq}.pdf'
            source = json.loads(archive.read(f'quarter-{seq}.source.json'))
            pdf = archive.read(member)
            url = f'{SOURCE}?boardType=INFO&boardSeq={seq}&flag=board'
            if source['url'] != url or sha256(pdf).hexdigest() != source['sha256']:
                raise ValueError(f'{quarter} 공개 PDF의 출처 또는 식별값이 다릅니다.')
            count = 0
            with pdfplumber.open(BytesIO(pdf)) as document:
                for page, sheet in enumerate(document.pages, 1):
                    for table in sheet.extract_tables():
                        for row in table:
                            if not row[0] or not row[0].strip().isdigit():
                                continue
                            index, measured, province, district, road, pm10, notice, planned, completed = (' '.join((x or '').split()) for x in row)
                            count += 1
                            if int(index) != count or not province or not district or not road or not notice:
                                raise ValueError(f'{quarter} {page}쪽의 공표 행 또는 필드가 다릅니다.')
                            measured = date.fromisoformat(measured)
                            if f'{measured.year}-Q{(measured.month-1)//3+1}' != quarter:
                                raise ValueError(f'{quarter} 공표 행 {count}의 측정일이 분기 밖입니다.')
                            alerts.append(dict(quarter=quarter, page=page, row=count, province=province, district=district,
                                               road=road, measured_on=measured.isoformat(), pm10_ug_m3=int(pm10),
                                               notice_at=_date_time(notice), planned_at=_date_time(planned), completed_at=_date_time(completed)))
            if not count:
                raise ValueError(f'{quarter}의 공개 행을 찾을 수 없습니다.')
            sources.append(dict(source, quarter=quarter, member=member, rows=count))
    return dict(version='keco-registered-road-actions-v1', sources=sources, alerts=alerts)


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+'\n').encode('utf-8')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('original', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    args.output.write_bytes(encode(build(args.original)))
