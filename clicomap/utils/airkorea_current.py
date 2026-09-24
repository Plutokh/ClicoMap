"""Official city observations with explicit scope, quality and freshness.

Source contract: https://www.data.go.kr/data/15073855/openapi.do
This adapter never estimates a concentration from emission reductions.
"""
from datetime import datetime, timedelta, timezone
import math
import re
import xml.etree.ElementTree as ET

import requests

KST = timezone(timedelta(hours=9))
URL = 'https://apis.data.go.kr/B552584/ArpltnStatsSvc/getCtprvnMesureSidoLIst'
ERRORS = {
    'missing_key': '인증키를 연결하면 선택 지역의 최신 농도를 자동으로 불러옵니다.',
    'auth': '인증키 또는 활용승인을 확인해 주세요. 에어코리아 대기오염통계 현황 API의 승인이 필요합니다.',
    'quota': 'API 호출 한도에 도달했습니다. 잠시 후 다시 시도하거나 포털에서 이용 한도를 확인해 주세요.',
    'network': '에어코리아에 연결하지 못했습니다. 잠시 후 새로고침해 주세요.',
    'response': '사용 가능한 응답을 받지 못했습니다. 잠시 후 다시 조회해 주세요.',
    'empty': '제공된 관측 자료가 없습니다. 농도가 0이라는 뜻은 아닙니다.',
}


def _error(code):
    code = str(code).strip()
    return 'auth' if code in ('20', '30', '31', '32') else 'quota' if code in ('22', '23') else 'response'


def fetch_city_observations(sido, api_key):
    """Fetch only the selected province. Never expose URLs/keys in errors."""
    if not api_key:
        return {'status': 'missing_key', 'items': []}
    rows = []
    try:
        for page in range(1, 11):
            response = requests.get(URL, params={
                'serviceKey': api_key, 'returnType': 'json', 'numOfRows': 1000,
                'pageNo': page, 'sidoName': sido, 'searchCondition': 'DAILY',
            }, timeout=(5, 15))
            if response.status_code in (401, 403):
                return {'status': 'auth', 'items': []}
            if response.status_code == 429:
                return {'status': 'quota', 'items': []}
            response.raise_for_status()
            try:
                payload = response.json()['response']
            except (ValueError, KeyError, TypeError):
                # The gateway may send XML even for returnType=json.
                try:
                    code = ET.fromstring(response.text).findtext('.//returnReasonCode')
                except ET.ParseError:
                    code = None
                return {'status': _error(code), 'items': []}
            code = str(payload['header']['resultCode'])
            if code not in ('00', '0'):
                return {'status': _error(code), 'items': []}
            body = payload['body']
            items = body.get('items') or []
            if not isinstance(items, list) or any(not isinstance(row, dict) for row in items):
                return {'status': 'response', 'items': []}
            rows.extend(items)
            if len(rows) >= int(body.get('totalCount', len(rows))):
                return {'status': 'ok' if rows else 'empty', 'items': rows}
            if not items:
                break
    except requests.RequestException:
        return {'status': 'network', 'items': []}
    except (KeyError, TypeError, ValueError):
        return {'status': 'response', 'items': []}
    return {'status': 'response', 'items': []}  # Incomplete pagination is not accepted.


def _name(value):
    return re.sub(r'\s+', '', str(value or ''))


def _timestamp(value):
    text = str(value or '').strip()
    if len(text) < 16:
        return None
    try:
        if text.endswith(' 24:00'):
            return datetime.fromisoformat(text[:10]).replace(tzinfo=KST) + timedelta(days=1)
        parsed = datetime.fromisoformat(text)
        return parsed.replace(tzinfo=KST) if parsed.tzinfo is None else parsed.astimezone(KST)
    except ValueError:
        return None


def select_city_observation(items, sido, city, now=None):
    """Latest published record; never replace missing latest data with older data.

    An absent district can use its parent city, explicitly labelled as broader
    scope. Invalid data for an existing district does not fall back.
    """
    now = now or datetime.now(KST)
    scoped = [row for row in items if _name(row.get('sidoName')) == _name(sido)]
    candidates = [_name(city)]
    if city in ('세종시', '세종특별자치시'):
        candidates = ['세종시', '세종특별자치시', '세종']
    parent = re.fullmatch(r'(.+?시).+구', _name(city))
    if parent:
        candidates.append(parent.group(1))
    selected = []
    scope = ''
    for candidate in candidates:
        selected = [row for row in scoped if _name(row.get('cityName')) == candidate]
        if selected:
            scope = str(selected[0]['cityName'])
            break
    if not selected:
        return {'status': 'no_region'}
    timed = [(stamp, row) for row in selected if (stamp := _timestamp(row.get('dataTime'))) is not None]
    if not timed or len(timed) != len(selected):
        return {'status': 'invalid_time'}
    stamp = max(t for t, _ in timed)
    latest = [row for t, row in timed if t == stamp]
    values = []
    for row in latest:
        try:
            value = float(row['pm25Value']) if not isinstance(row['pm25Value'], bool) else math.nan
        except (TypeError, ValueError, KeyError):
            value = math.nan
        if not math.isfinite(value) or not 0 <= value <= 5000 or row.get('pm25Flag') not in (None, '', '-'):
            return {'status': 'invalid_value', 'observed_at': stamp.isoformat(), 'scope': scope}
        values.append(value)
    if len(set(values)) != 1 or stamp > now + timedelta(minutes=5):
        return {'status': 'invalid_time' if stamp > now + timedelta(minutes=5) else 'invalid_value'}
    return {'status': 'ok', 'pm25': values[0], 'observed_at': stamp.isoformat(),
            'scope': scope, 'sido': sido, 'broader': bool(parent and _name(scope) == parent.group(1)),
            'stale': now - stamp >= timedelta(hours=3)}


def baseline_from_observation(observation, region):
    stamp = datetime.fromisoformat(observation['observed_at'])
    return {'pm25': observation['pm25'], 'date': stamp.date().isoformat(), 'region': region,
            'source': f"에어코리아 · {observation['sido']} {observation['scope']} 시군구 평균 · "
                      f"{stamp:%Y-%m-%d %H:%M} KST 관측 · 실시간 잠정자료"}
