"""Bounded, credential-free evidence captured when a short-term plan is evaluated."""
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
import math

from .drafts import evaluation_window

SOURCE = '한국환경공단 에어코리아 · 실시간 잠정자료'
FORECAST_SOURCE = '한국환경공단 에어코리아 · 공식 PM2.5 예보'
API_STATUSES = {'missing_key', 'auth', 'quota', 'network', 'response', 'empty', 'not_checked'}
OBS_STATUSES = API_STATUSES | {'ok', 'stale', 'no_region', 'invalid_time', 'invalid_value'}
ITEM_STATUSES = {'ok', 'stale', 'no_grade', 'invalid_time', 'conflict'}
GRADES = {'좋음', '보통', '나쁨', '매우나쁨'}


def _time(value, nullable=False):
    if value is None and nullable:
        return None
    if not isinstance(value, str) or len(value) > 40:
        raise ValueError('판단 근거의 시각을 확인해 주세요.')
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError('판단 근거의 시각에는 시간대가 필요합니다.')
    return stamp


def _date(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise ValueError('판단 근거의 날짜를 확인해 주세요.')
    return date.fromisoformat(value)


def _fields(value, fields):
    if not isinstance(value, dict) or set(value) != set(fields.split()):
        raise ValueError('판단 근거의 저장 형식을 확인해 주세요.')


def _text(value, maximum):
    if not isinstance(value, str) or len(value) > maximum:
        raise ValueError('판단 근거의 텍스트 길이를 확인해 주세요.')


def coverage(items, start, end):
    by_day = {item['date']: item for item in items}
    first, last = _date(start), _date(end)
    if not 0 <= (last - first).days < 30:
        raise ValueError('판단 근거의 평가기간은 1~30일이어야 합니다.')
    return [{'date': (day := first + timedelta(days=i)).isoformat(),
             'available': by_day.get(day.isoformat(), {}).get('status') == 'ok'}
            for i in range((last - first).days + 1)]


def validate_evidence(evidence, draft):
    """Reject unknown fields and mismatched scope; old documents need no evidence."""
    _fields(evidence, 'version captured_at region start end observation forecast')
    if type(evidence['version']) is not int or evidence['version'] != 1:
        raise ValueError('지원하지 않는 판단 근거 버전입니다.')
    start, end = evaluation_window(draft)
    if (draft.get('project_kind') != 'short_term' or evidence['region'] != draft['region']
            or (evidence['start'], evidence['end']) != (start, end)
            or not 0 <= (_date(end) - _date(start)).days < 30):
        raise ValueError('판단 근거와 계산의 지역·평가기간이 다릅니다.')
    captured = _time(evidence['captured_at'])
    obs, forecast = evidence['observation'], evidence['forecast']
    _fields(obs, 'status source sido city scope pm25 observed_at checked_at broader')
    if obs['status'] not in OBS_STATUSES or obs['source'] != SOURCE or type(obs['broader']) is not bool:
        raise ValueError('관측 근거의 출처·상태를 확인해 주세요.')
    for field in ('sido', 'city', 'scope'):
        _text(obs[field], 100)
    checked, observed = _time(obs['checked_at'], True), _time(obs['observed_at'], True)
    if checked and checked > captured:
        raise ValueError('관측 확인 시각이 기록 시각보다 늦습니다.')
    if obs['status'] in ('ok', 'stale'):
        value = obs['pm25']
        if (type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 5000
                or not checked or not observed or not obs['scope'] or observed > captured + timedelta(minutes=5)):
            raise ValueError('관측값·지역·시각을 확인해 주세요.')
        if (captured - observed >= timedelta(hours=3)) != (obs['status'] == 'stale'):
            raise ValueError('관측 지연 상태가 기록 시각과 다릅니다.')
    elif obs['pm25'] is not None or observed is not None:
        raise ValueError('조회 실패를 유효한 관측값으로 저장할 수 없습니다.')
    _fields(forecast, 'status source sido areas checked_at items coverage')
    if forecast['status'] not in API_STATUSES | {'ok'} or forecast['source'] != FORECAST_SOURCE:
        raise ValueError('공식 예보의 출처·상태를 확인해 주세요.')
    _text(forecast['sido'], 100)
    areas = forecast['areas']
    if not isinstance(areas, list) or len(areas) > 2 or len(set(areas)) != len(areas):
        raise ValueError('공식 예보 권역을 확인해 주세요.')
    for area in areas:
        _text(area, 100)
    checked = _time(forecast['checked_at'], True)
    if checked and checked > captured:
        raise ValueError('예보 확인 시각이 기록 시각보다 늦습니다.')
    items = forecast['items']
    if not isinstance(items, list) or len(items) > 3:
        raise ValueError('공식 예보의 날짜 수를 확인해 주세요.')
    if (forecast['status'] != 'ok' and items) or (items and (not areas or not checked)):
        raise ValueError('조회 실패와 예보 자료가 일치하지 않습니다.')
    days = []
    for item in items:
        _fields(item, 'date issued_at status grades overall cause')
        days.append(_date(item['date']))
        if item['status'] not in ITEM_STATUSES or not isinstance(item['grades'], dict) or set(item['grades']) != set(areas):
            raise ValueError('공식 예보의 등급·권역을 확인해 주세요.')
        if any(grade is not None and grade not in GRADES for grade in item['grades'].values()):
            raise ValueError('지원하지 않는 공식 예보 등급입니다.')
        issued = _time(item['issued_at'], True)
        if issued and issued > captured:
            raise ValueError('예보 발표 시각이 기록 시각보다 늦습니다.')
        if item['status'] in ('ok', 'stale', 'no_grade'):
            if issued is None or (captured - issued >= timedelta(hours=24)) != (item['status'] == 'stale'):
                raise ValueError('예보 지연 상태와 발표 시각을 확인해 주세요.')
            if item['status'] == 'ok' and not all(item['grades'].values()):
                raise ValueError('제공된 공식 예보의 권역별 등급이 필요합니다.')
        for field in ('overall', 'cause'):
            _text(item[field], 8000)
    if len(days) != len(set(days)):
        raise ValueError('공식 예보 날짜가 중복됩니다.')
    expected = coverage(items, start, end)
    if forecast['coverage'] != expected or any(type(row.get('available')) is not bool for row in forecast['coverage']):
        raise ValueError('평가기간의 예보 제공 기록이 일치하지 않습니다.')
    return deepcopy(evidence)


def capture_evidence(draft, observation=None, forecast=None, *, now=None):
    """Freeze only data checked for this scope; never copy an API response or key."""
    if draft.get('project_kind') != 'short_term':
        return None
    now = now or datetime.now(timezone.utc)
    start, end = evaluation_window(draft)
    obs = dict(status='not_checked', source=SOURCE, sido='', city='', scope='', pm25=None,
               observed_at=None, checked_at=None, broader=False)
    if observation and observation.get('region') == draft['region']:
        obs.update({key: observation[key] for key in obs if key != 'source' and key in observation})
        if obs['status'] in ('ok', 'stale'):
            obs['status'] = 'stale' if now - _time(obs['observed_at']) >= timedelta(hours=3) else 'ok'
        else:
            obs.update(pm25=None, observed_at=None)
    fc = dict(status='not_checked', source=FORECAST_SOURCE, sido='', areas=[], checked_at=None, items=[], coverage=[])
    if forecast and (forecast.get('region'), forecast.get('start'), forecast.get('end')) == (draft['region'], start, end):
        fc.update({key: deepcopy(forecast[key]) for key in ('status', 'sido', 'areas', 'checked_at') if key in forecast})
        if fc['status'] == 'ok':
            for raw in forecast.get('items', []):
                item = {key: deepcopy(raw[key]) for key in ('date', 'issued_at', 'status', 'grades', 'overall', 'cause')}
                if item['status'] in ('ok', 'no_grade') and now - _time(item['issued_at']) >= timedelta(hours=24):
                    item['status'] = 'stale'
                fc['items'].append(item)
    fc['coverage'] = coverage(fc['items'], start, end)
    evidence = dict(version=1, captured_at=now.isoformat(), region=draft['region'], start=start, end=end,
                    observation=obs, forecast=fc)
    return validate_evidence(evidence, draft)
