"""Offline reports preserve the saved evidence, including its capture-time status."""
from copy import deepcopy
from datetime import datetime
from html import escape
import json
from pathlib import Path

import pytest
import requests

from clicomap.reporting import decision_evidence as renderer
from clicomap.reporting.decision_evidence import evidence_html
from clicomap.reporting.detailed_report import detailed_report_html
from clicomap.reporting.project_report import report_html
from clicomap.utils import airkorea_current, airkorea_forecast


@pytest.fixture
def calculation():
    baseline = json.loads((Path(__file__).parent / "fixtures/planning_before_refactor.json").read_text(encoding="utf-8"))
    calc = deepcopy(next(case["snapshot"] for case in baseline["cases"] if case["kind"] == "short_term"))
    calc["input"].update(region="41111", start="2026-09-24", end="2026-09-27")
    calc["decision_evidence"] = {
        "version": 1, "captured_at": "2026-09-24T03:00:00+00:00", "region": "41111",
        "start": "2026-09-24", "end": "2026-09-27",
        "observation": {
            "status": "ok", "source": "한국환경공단 에어코리아 관측", "sido": "경기",
            "city": "수원시 장안구", "scope": "수원시", "pm25": 23.5,
            "observed_at": "2026-09-24T02:00:00Z", "checked_at": "2026-09-24T11:59:00+09:00",
            "broader": True,
        },
        "forecast": {
            "status": "ok", "source": "한국환경공단 에어코리아 공식 예보", "sido": "경기",
            "areas": ["경기남부", "경기북부"], "checked_at": "2026-09-24T02:58:00Z",
            "items": [
                {"date": "2026-09-24", "issued_at": "2026-09-24T02:00:00Z", "status": "ok",
                 "grades": {"경기남부": "보통", "경기북부": "나쁨"}, "overall": "전국 예보 개황", "cause": "대기 정체"},
                {"date": "2026-09-25", "issued_at": "2026-09-24T11:00:00+09:00", "status": "no_grade",
                 "grades": {"경기남부": "좋음", "경기북부": None}, "overall": "일부 권역 자료 없음", "cause": ""},
            ],
        },
    }
    calc['decision_evidence']['forecast']['coverage'] = [
        {"date": f"2026-09-{day}", "available": day == 24} for day in range(24, 28)]
    return calc


@pytest.mark.parametrize("render", [evidence_html, report_html, detailed_report_html])
def test_render_is_frozen_offline_and_does_not_mutate_inputs(calculation, monkeypatch, render):
    # Simulate a saved snapshot, isolated from the caller's live evidence/draft.
    frozen = json.loads(json.dumps(calculation, ensure_ascii=False))
    before = deepcopy(frozen)
    names = {"41111": "수원시 장안구"}
    expected = render(frozen, names)

    def forbidden(*args, **kwargs):
        pytest.fail("Report rendering must not read the clock or call an API")

    class NoClock(datetime):
        now = today = utcnow = forbidden

    monkeypatch.setattr(renderer, "datetime", NoClock)
    monkeypatch.setattr(requests.sessions.Session, "request", forbidden)
    monkeypatch.setattr(airkorea_current, "fetch_city_observations", forbidden)
    monkeypatch.setattr(airkorea_current, "select_city_observation", forbidden)
    monkeypatch.setattr(airkorea_forecast, "fetch_daily_bulletins", forbidden)
    monkeypatch.setattr(airkorea_forecast, "select_forecasts", forbidden)
    monkeypatch.setattr(airkorea_forecast, "period_coverage", forbidden)
    calculation["input"]["region"] = "99999"
    calculation["decision_evidence"]["observation"]["pm25"] = 999
    calculation["decision_evidence"]["forecast"]["items"][0]["grades"]["경기남부"] = "매우나쁨"
    calculation["decision_evidence"]["forecast"]["coverage"].clear()
    assert render(frozen, names) == expected
    assert frozen == before
    assert names == {"41111": "수원시 장안구"}


@pytest.mark.parametrize("render", [report_html, detailed_report_html])
def test_fragment_is_present_once_and_other_report_html_is_unchanged(calculation, render):
    fragment = evidence_html(calculation)
    with_evidence = render(calculation, {})
    without = deepcopy(calculation)
    without.pop("decision_evidence")
    assert with_evidence.count(fragment) == 1
    assert with_evidence.replace(fragment, "") == render(without, {})


def test_scope_source_units_timestamps_and_interpretation(calculation):
    html = evidence_html(calculation, {"41111": "선택 지역명"})
    for text in (
        "계산 당시 관측·공식 예보", "41111 (선택 지역명)", "2026-09-24 ~ 2026-09-27",
        "2026-09-24 12:00:00+09:00 KST", "2026-09-24 11:00:00+09:00 KST",
        "2026-09-24 11:59:00+09:00 KST", "2026-09-24 11:58:00+09:00 KST",
        "에어코리아 관측", "에어코리아 공식 예보", "23.5", "µg/m³",
        "실제 관측 범위: 수원시", "상위 지역 평균 사용: 예", "수원시 장안구",
        "권역별 PM2.5 일평균 등급", "A/B 대책을 반영한 정책 조건부 농도 예측이 아닙니다",
        "현재 시각을 기준으로 최신성이나 제공 여부를 다시 판단하지 않습니다",
    ):
        assert text in html


def test_partial_areas_and_all_dates_remain_visible(calculation):
    html = evidence_html(calculation)
    assert "경기남부: 좋음<br>경기북부: 미제공" in html
    assert "경기남부: 보통<br>경기북부: 나쁨" in html
    assert "지역 등급 미제공" in html
    coverage = html.split("<h3>평가기간 날짜별 공식 예보 확인</h3>")[1]
    assert "공식 예보 확인 1/4일" in coverage
    for day in range(24, 28):
        assert f"2026-09-{day}" in coverage
    assert coverage.count("<tr><th scope=\"row\">") == 4
    assert coverage.count("미제공 또는 확인 필요") == 3
    assert "전국 예보 개황" in html and "대기 정체" in html


def test_missing_coverage_is_not_inferred_from_forecast_items(calculation):
    calculation["decision_evidence"]["forecast"]["coverage"].pop(0)
    html = evidence_html(calculation)
    assert "공식 예보 확인 0/4일" in html
    assert '2026-09-24</th><td>미확인 · 기록 없음' in html


@pytest.mark.parametrize("status,label", [
    ("not_checked", "미확인 · 조회하지 않음"), ("missing_key", "인증키 미등록"),
    ("auth", "인증 또는 활용승인 오류"), ("quota", "API 호출 한도 초과"),
    ("network", "연결 오류"), ("response", "응답 오류"), ("empty", "자료 미제공"),
    ("no_region", "선택 지역 관측 미제공"), ("invalid_value", "관측값 결측·점검"),
    ("invalid_time", "시각 확인 필요"),
])
def test_observation_missing_and_error_statuses(calculation, status, label):
    calculation["decision_evidence"]["observation"].update(
        status=status, pm25=None, observed_at=None, checked_at=None, broader=False, scope=None)
    html = evidence_html(calculation)
    assert label in html
    assert f"({status})" in html
    assert "PM2.5: 미제공 · 단위: µg/m³" in html
    assert "관측 시각: 미확인" in html and "관측 확인 시각: 미확인" in html
    assert "상위 지역 평균 사용: 아니오" in html


@pytest.mark.parametrize("status", ["not_checked", "missing_key", "auth", "quota", "network", "response", "empty"])
def test_forecast_errors_keep_period_coverage_and_missing_labels(calculation, status):
    evidence = calculation["decision_evidence"]
    evidence["forecast"].update(status=status, items=[], checked_at=None)
    for day in evidence["forecast"]["coverage"]:
        day["available"] = False
    html = evidence_html(calculation)
    assert f"({status})" in html
    assert "예보 확인 시각: 미확인" in html
    assert "일별 예보 자료 미제공" in html
    assert "공식 예보 확인 0/4일" in html


@pytest.mark.parametrize("status", ["ok", "stale", "no_grade", "invalid_time", "conflict"])
def test_item_status_is_preserved_even_for_old_capture(calculation, status):
    evidence = calculation["decision_evidence"]
    evidence["captured_at"] = "2020-01-01T00:00:00Z"
    evidence["observation"]["status"] = "stale"
    evidence["forecast"]["items"][0]["status"] = status
    html = evidence_html(calculation)
    assert f"({status})" in html
    assert "이전 자료 · 수집 당시 지연 (stale)" in html
    assert "23.5" in html
    assert "공식 예보 확인 1/4일" in html  # Do not recompute the stored flag.


@pytest.mark.parametrize("path", [
    ("captured_at",), ("region",), ("start",), ("end",),
    ("observation", "source"), ("observation", "sido"), ("observation", "city"),
    ("observation", "scope"), ("observation", "status"),
    ("observation", "observed_at"), ("observation", "checked_at"),
    ("forecast", "source"), ("forecast", "sido"), ("forecast", "areas", 0),
    ("forecast", "status"), ("forecast", "checked_at"),
    ("forecast", "items", 0, "date"), ("forecast", "items", 0, "issued_at"),
    ("forecast", "items", 0, "status"), ("forecast", "items", 0, "overall"),
    ("forecast", "items", 0, "cause"), ("forecast", "items", 0, "grades", "경기남부"),
])
def test_every_imported_text_field_is_escaped(calculation, path):
    payload = '<script>alert("a&b")</script>\'test'
    node = calculation["decision_evidence"]
    for key in path[:-1]:
        node = node[key]
    node[path[-1]] = payload
    html = evidence_html(calculation)
    assert payload not in html and "<script>" not in html
    assert escape(payload, quote=True) in html


def test_imported_names_grade_keys_and_multiline_raw_text_are_escaped(calculation):
    payload = '<img src=x onerror="alert(1)"> & \'quoted\''
    item = calculation["decision_evidence"]["forecast"]["items"][0]
    item["grades"][payload] = None
    item["cause"] = "first\n" + payload
    html = evidence_html(calculation, {"41111": payload})
    assert payload not in html
    assert html.count(escape(payload)) == 3
    assert "<pre>first\n" + escape(payload) + "</pre>" in html


def test_zero_observation_is_not_missing(calculation):
    calculation["decision_evidence"]["observation"]["pm25"] = 0
    assert "PM2.5: 0 · 단위: µg/m³" in evidence_html(calculation)


@pytest.mark.parametrize("kind", ["long_term", "research", "legacy", None])
def test_evidence_is_short_term_only(calculation, kind):
    calculation["input"]["project_kind"] = kind
    assert evidence_html(calculation) == ""


def test_no_evidence_is_empty_and_old_summary_goldens_are_exact():
    baseline = json.loads((Path(__file__).parent / "fixtures/planning_before_refactor.json").read_text(encoding="utf-8"))
    for case in baseline["cases"]:
        assert evidence_html(case["snapshot"]) == ""
        assert report_html(case["snapshot"], baseline["names"]) == case["html"]
        assert "계산 당시 관측·공식 예보" not in detailed_report_html(case["snapshot"], None)
