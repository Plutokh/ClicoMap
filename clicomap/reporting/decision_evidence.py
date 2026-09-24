"""Pure HTML for validated, frozen decision-time evidence; no API or clock reads."""
from datetime import date, datetime, timedelta, timezone
from html import escape


KST = timezone(timedelta(hours=9))
STATUS_LABELS = {
    "ok": "정상",
    "stale": "이전 자료 · 수집 당시 지연",
    "not_checked": "미확인 · 조회하지 않음",
    "missing_key": "인증키 미등록",
    "auth": "인증 또는 활용승인 오류",
    "quota": "API 호출 한도 초과",
    "network": "연결 오류",
    "response": "응답 오류",
    "empty": "자료 미제공",
    "no_region": "선택 지역 관측 미제공",
    "invalid_value": "관측값 결측·점검 또는 유효하지 않음",
    "invalid_time": "시각 확인 필요",
    "no_grade": "지역 등급 미제공 · 일부 권역 포함",
    "conflict": "동일 발표 자료 불일치",
}


def _text(value, missing="미제공"):
    return escape(missing if value is None or value == "" else str(value), quote=True)


def _status(value):
    return _text(f"{STATUS_LABELS.get(value, '상태 확인 필요')} ({value})")


def _time(value):
    if not value:
        return "미확인"
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is not None:
            return _text(stamp.astimezone(KST).isoformat(sep=" ") + " KST")
    except (TypeError, ValueError, OverflowError):
        pass
    return "시각·시간대 확인 필요: " + _text(value)


def _coverage_html(evidence):
    coverage = {row["date"]: row["available"] for row in evidence.get("forecast", {}).get("coverage", [])}
    try:
        start, end = date.fromisoformat(evidence["start"]), date.fromisoformat(evidence["end"])
        days = [(start + timedelta(days=i)).isoformat() for i in range((end - start).days + 1)]
    except (KeyError, TypeError, ValueError):
        days = list(coverage)
    rows = []
    for day in days:
        available = coverage.get(day)
        label = ("제공" if available is True else "미제공 또는 확인 필요" if available is False
                 else "미확인 · 기록 없음")
        rows.append(f"<tr><th scope=\"row\">{_text(day)}</th><td>{label}</td></tr>")
    count = sum(coverage.get(day) is True for day in days)
    return (f"<h3>평가기간 날짜별 공식 예보 확인</h3><p>수집 당시 공식 예보 확인 {count}/{len(days)}일. "
            "저장된 제공 여부를 표시하며 결측은 좋음이나 농도 0을 뜻하지 않습니다.</p>"
            '<table><thead><tr><th>평가일</th><th>수집 당시 제공 여부</th></tr></thead><tbody>'
            + "".join(rows) + "</tbody></table>")


def _forecast_rows(forecast):
    rows = []
    for item in forecast.get("items", []):
        grades = item.get("grades") or {}
        areas = dict.fromkeys([*forecast.get("areas", []), *grades])
        grade_text = "<br>".join(f"{_text(area)}: {_text(grades.get(area))}" for area in areas) or "미제공"
        rows.append(
            f'<tr><th scope="row">{_text(item.get("date"))}</th>'
            f'<td>{_status(item.get("status"))}</td><td>{grade_text}</td>'
            f'<td>{_time(item.get("issued_at"))}</td>'
            f'<td><p>개황 원문:</p><pre>{_text(item.get("overall"))}</pre>'
            f'<p>요인 원문:</p><pre>{_text(item.get("cause"))}</pre></td></tr>'
        )
    return "".join(rows) or '<tr><td colspan="5">일별 예보 자료 미제공</td></tr>'


def evidence_html(calculation, names=None) -> str:
    """Render saved short-term evidence without fetching, revalidating or ageing it.

    Evidence validation, capture isolation and hashing belong to the planning
    boundary. This function neither mutates nor retains the supplied snapshot.
    """
    evidence = calculation.get("decision_evidence")
    if not evidence or calculation.get("input", {}).get("project_kind") != "short_term":
        return ""
    region = evidence.get("region")
    name = names.get(region, region) if names is not None else region
    observation = evidence.get("observation") or {}
    forecast = evidence.get("forecast") or {}
    pm25 = observation.get("pm25")
    concentration = (_text(format(pm25, "g") if isinstance(pm25, (int, float)) else pm25)
                     if observation.get("status") in ("ok", "stale") else "미제공")
    broader = observation.get("broader", False)
    broader_note = (
        '<p>상위 지역 평균 사용: 예 · 선택한 구 단위 관측이 없어 더 넓은 '
        f'{_text(observation.get("scope"))} 평균을 참고합니다.</p>'
        if broader else '<p>상위 지역 평균 사용: 아니오</p>'
    )
    areas = " · ".join(_text(area) for area in forecast.get("areas", [])) or "미제공"
    return (
        '<section class="decision-evidence"><h2>계산 당시 관측·공식 예보</h2>'
        f'<p>근거 수집 시각: {_time(evidence.get("captured_at"))}<br>'
        f'선택 지역: {_text(region)} ({_text(name)})<br>'
        f'선택 기간: {_text(evidence.get("start"))} ~ {_text(evidence.get("end"))}</p>'
        '<p>수집 당시 상태를 보존한 기록입니다. 현재 시각을 기준으로 최신성이나 제공 여부를 다시 판단하지 않습니다.</p>'
        '<h3>관측 PM2.5</h3>'
        f'<p>출처: {_text(observation.get("source"))}<br>'
        f'수집 당시 관측 상태: {_status(observation.get("status"))}<br>'
        f'선택 시도·시군구: {_text(observation.get("sido"))} {_text(observation.get("city"))}<br>'
        f'실제 관측 범위: {_text(observation.get("scope"))}<br>'
        f'PM2.5: {concentration} · 단위: µg/m³<br>'
        f'관측 시각: {_time(observation.get("observed_at"))}<br>'
        f'관측 확인 시각: {_time(observation.get("checked_at"))}</p>'
        + broader_note
        + '<p>관측값은 실시간 잠정자료이며 결측은 농도 0을 뜻하지 않습니다.</p>'
        '<h3>공식 일별 PM2.5 예보</h3>'
        f'<p>출처: {_text(forecast.get("source"))}<br>'
        f'수집 당시 조회 상태: {_status(forecast.get("status"))}<br>'
        f'시도: {_text(forecast.get("sido"))} · 예보 권역: {areas}<br>'
        f'예보 확인 시각: {_time(forecast.get("checked_at"))}<br>'
        '표시 기준: 권역별 PM2.5 일평균 등급. 권역별 등급을 합치거나 농도 수치로 환산하지 않습니다.</p>'
        '<p>공식 예보는 상황 판단을 위한 참고자료이며 A/B 대책을 반영한 정책 조건부 농도 예측이 아닙니다.</p>'
        '<table><thead><tr><th>예보 대상일</th><th>수집 당시 상태</th><th>권역별 등급</th>'
        '<th>발표 시각 (KST)</th><th>공식 발표 원문</th></tr></thead><tbody>'
        + _forecast_rows(forecast) + '</tbody></table>'
        '<p>개황·요인 원문은 전국 상황을 포함하며 선택 지역만의 원인 기여도 분석이 아닙니다.</p>'
        + _coverage_html(evidence) + '</section>'
    )
