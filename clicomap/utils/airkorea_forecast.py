"""Official PM2.5 bulletins, preserving issue time, scope and missing coverage.

Contract: https://www.data.go.kr/data/15073861/openapi.do
Grades are official forecast context, never policy-conditioned concentrations.
"""
from datetime import date, datetime, timedelta
import re
import xml.etree.ElementTree as ET

import requests

from .airkorea_current import KST

URL = 'https://apis.data.go.kr/B552584/ArpltnInforInqireSvc/getMinuDustFrcstDspth'
GRADES = {'좋음', '보통', '나쁨', '매우나쁨'}
ERRORS = {
    'missing_key': '등록된 인증키가 없습니다. 위의 API 연결 안내에서 설정해 주세요.',
    'auth': '대기오염정보 API의 활용승인과 인증키를 확인해 주세요. 현재 농도 API와 별도 승인이 필요합니다.',
    'quota': '예보 API 호출 한도에 도달했습니다. 잠시 후 다시 조회해 주세요.',
    'network': '예보 서비스에 연결하지 못했습니다. 대책 입력은 계속할 수 있습니다.',
    'response': '예보 응답을 확인할 수 없습니다. 빈 값을 좋음이나 0으로 해석하지 않습니다.',
    'empty': '현재 조회 가능한 PM2.5 예보가 없습니다.',
}


def _error(code):
    return 'auth' if str(code) in ('20', '30', '31', '32') else 'quota' if str(code) in ('22', '23') else 'response'


def fetch_daily_bulletins(day, api_key):
    """Date searches return a full bulletin set; reject partial/malformed results.

    The live service accepts lower-case informCode (2026-09-24 verified).
    Filter again locally because gateway variants may ignore the parameter.
    """
    if not api_key:
        return {'status': 'missing_key', 'items': []}
    try:
        response = requests.get(URL, params={'serviceKey': api_key, 'returnType': 'json',
            'numOfRows': 1000, 'pageNo': 1, 'searchDate': day, 'informCode': 'PM25'}, timeout=(5, 15))
        if response.status_code in (401, 403):
            return {'status': 'auth', 'items': []}
        if response.status_code == 429:
            return {'status': 'quota', 'items': []}
        response.raise_for_status()
        try:
            payload = response.json()['response']
        except (ValueError, KeyError, TypeError):
            try:
                code = ET.fromstring(response.text).findtext('.//returnReasonCode')
            except ET.ParseError:
                code = None
            return {'status': _error(code), 'items': []}
        if str(payload['header']['resultCode']) not in ('0', '00'):
            return {'status': _error(payload['header']['resultCode']), 'items': []}
        body = payload['body']
        items = body.get('items') or []
        if not isinstance(items, list) or any(not isinstance(row, dict) for row in items):
            return {'status': 'response', 'items': []}
        if int(body.get('totalCount', len(items))) != len(items):
            return {'status': 'response', 'items': []}
        items = [row for row in items if row.get('informCode') == 'PM25']
        return {'status': 'ok' if items else 'empty', 'items': items}
    except requests.RequestException:
        return {'status': 'network', 'items': []}
    except (ValueError, KeyError, TypeError):
        return {'status': 'response', 'items': []}


def forecast_areas(sido):
    """Never silently assign a district to an unverified forecast subregion."""
    return {'경기': ('경기남부', '경기북부'), '강원': ('영서', '영동')}.get(sido, (sido,))


def _issue_time(value):
    match = re.fullmatch(r'(\d{4}-\d{2}-\d{2})\s+(\d{1,2})시\s*발표', str(value or '').strip())
    if not match:
        return None
    try:
        return datetime.fromisoformat(match[1]).replace(hour=int(match[2]), tzinfo=KST)
    except ValueError:
        return None


def _grades(text, areas):
    found = {area: set() for area in areas}
    for part in str(text or '').split(','):
        area, separator, grade = part.partition(':')
        if separator and area.strip() in found:
            found[area.strip()].add(grade.strip())
    return {area: next(iter(values)) if len(values) == 1 and values <= GRADES else None
            for area, values in found.items()}


def select_forecasts(items, sido, now=None):
    """Latest issue per target day, including an explicit missing latest grade.

    Old issues cannot fill a missing grade in a newer bulletin. Malformed issue
    times and conflicting duplicate bulletins make that target day unavailable.
    """
    now = now or datetime.now(KST)
    areas = forecast_areas(sido)
    grouped = {}
    for row in items:
        if row.get('informCode') != 'PM25':
            continue
        try:
            day = date.fromisoformat(str(row.get('informData', '')))
        except ValueError:
            continue
        if day < now.date() or day > now.date() + timedelta(days=2):
            continue
        grouped.setdefault(day, []).append(row)
    results = []
    for day, rows in sorted(grouped.items()):
        timed = [(_issue_time(row.get('dataTime')), row) for row in rows]
        result = {'date': day.isoformat(), 'issued_at': None, 'grades': {area: None for area in areas},
                  'status': 'invalid_time', 'cause': '', 'overall': ''}
        if any(stamp is None or stamp > now for stamp, _ in timed):
            results.append(result)
            continue
        latest = max(stamp for stamp, _ in timed)
        current = [row for stamp, row in timed if stamp == latest]
        result['issued_at'] = latest.isoformat()
        variants = [(_grades(row.get('informGrade'), areas), str(row.get('informCause') or ''),
                     str(row.get('informOverall') or row.get('infornOverall') or '')) for row in current]
        if any(value != variants[0] for value in variants[1:]):
            result['status'] = 'conflict'
        else:
            result['grades'], result['cause'], result['overall'] = variants[0]
            result['status'] = ('stale' if now - latest >= timedelta(hours=24) else
                                'ok' if all(result['grades'].values()) else 'no_grade')
        results.append(result)
    return results


def period_coverage(forecasts, start, end):
    """Return every evaluation date; a partial subregion forecast is not complete."""
    start, end = date.fromisoformat(str(start)), date.fromisoformat(str(end))
    by_day = {row['date']: row for row in forecasts}
    return [{'date': (day := start + timedelta(days=i)).isoformat(),
             'available': by_day.get(day.isoformat(), {}).get('status') == 'ok'}
            for i in range(max(0, (end - start).days + 1))]
