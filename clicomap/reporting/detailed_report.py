"""Pure, snapshot-only detailed HTML report.

This renderer deliberately accepts the persisted calculation shape and never calls
the data store or mutates the snapshot.  It is separate from ``project_report`` so
the legacy report remains byte-for-byte compatible.
"""
from __future__ import annotations

from copy import deepcopy
from html import escape
import json
from typing import Any


def _text(value: Any) -> str:
    if value is None:
        return "미산출"
    if isinstance(value, bool):
        return "예" if value else "아니오"
    if isinstance(value, float):
        if value == 0:
            return "0"
        return f"{value:+.6g}"
    return str(value)


def _cell(value: Any) -> str:
    return escape(_text(value), quote=True)


def _json(value: Any) -> str:
    # Escape the complete serialized input, including arbitrary user strings.
    return escape(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, default=str), quote=False)


def _policy_rows(draft: dict) -> str:
    plans = draft.get("plans") or {}
    rows = []
    for key in ("reference", "A", "B"):
        entries = plans.get(key) or []
        enabled = key == "reference" or key == "A" or bool(draft.get("b_enabled"))
        label = {"reference": "기준", "A": "A안", "B": "B안"}[key]
        if not entries:
            rows.append(f"<tr><th>{label}</th><td>{'활성' if enabled else '비활성'} · 등록된 정책 없음</td></tr>")
            continue
        for i, policy in enumerate(entries, 1):
            if not isinstance(policy, dict):
                rows.append(f"<tr><th>{label} {i}</th><td>{_cell(policy)}</td></tr>")
                continue
            details = []
            for field in ("policy_type", "target_group", "targets", "reduction_pct", "effect_mode",
                          "start_date", "end_date", "active_dates", "implementation_lag_months",
                          "ramp_months", "assumption_note"):
                if field in policy and policy[field] not in (None, "", []):
                    details.append(f"{escape(field)}={_cell(policy[field])}")
            status = "활성" if enabled else "비활성(라벨 보존)"
            rows.append(f"<tr><th>{label} {i}</th><td>{status}; " + "; ".join(details) + "</td></tr>")
    return "".join(rows)


def _summary_rows(records: list[dict], names: dict) -> str:
    rows = []
    for row in records:
        region = row.get("region", "")
        region_name = names.get(region, names.get(str(region), region)) if isinstance(names, dict) else region
        value = row.get("delta_emission_tonnes", row.get("delta_emission_tpy", row.get("delta_pm25")))
        rows.append("<tr>" + "".join(f"<td>{_cell(v)}</td>" for v in
            (row.get("plan"), region, region_name, row.get("period", ""), value,
             row.get("reduction_tonnes"), row.get("evaluated_days"), row.get("active_days"),
             row.get("scheduled_days"), row.get("targeted"))) + "</tr>")
    return "".join(rows)


def _series_rows(calculation: dict, selected: str) -> str:
    series = [r for r in (calculation.get("series") or []) if str(r.get("region")) == str(selected)]
    # Compute a displayed cumulative value only from the immutable copy.  Once a
    # period is missing, all subsequent cumulative values remain missing.
    running: dict[str, float | None] = {}
    rows = []
    for row in series:
        plan = str(row.get("plan", ""))
        amount = row.get("reduction_tonnes")
        if plan not in running:
            running[plan] = 0.0
        if amount is None or running[plan] is None:
            running[plan] = None
        else:
            running[plan] += amount
        # Recompute from the series so a stale/inconsistent persisted cumulative
        # field cannot turn a missing period into a numeric total.
        cumulative = running[plan]
        rows.append("<tr>" + "".join(f"<td>{_cell(v)}</td>" for v in
            (row.get("plan"), row.get("period", row.get("date", "")),
             row.get("reference_emission_tonnes"), row.get("scenario_emission_tonnes"),
             row.get("delta_emission_tonnes", row.get("delta_emission_tpy")), amount,
             cumulative, row.get("evaluated_days"), row.get("active_days"),
             row.get("scheduled_days"))) + "</tr>")
    return "".join(rows)


def detailed_report_html(calculation, names, *, stale=False) -> str:
    """Return a Korean standalone report rendered solely from ``calculation``."""
    # Deepcopy documents the snapshot-only contract and prevents accidental aliasing
    # if future formatting code is extended.
    calc = deepcopy(calculation)
    draft = calc.get("input") or {}
    kind = draft.get("project_kind", "legacy")
    workflow = draft.get("workflow", "emissions")
    selected = draft.get("region", "")
    unit = calc.get("emission_unit") or ("µg/m³" if workflow == "research" else "t")
    if kind == "long_term":
        detail_title, detail_note = "연도별·누적 상세", "전체 지역 요약과 선택 지역의 연도별 상세를 구분합니다."
    elif kind == "short_term":
        detail_title, detail_note = "선택 지역 일별 상세", "일별 계열은 선택 지역에만 제공되며 전체 지역 요약은 별도 표입니다."
    else:
        detail_title, detail_note = "상세 결과", "레거시/연구 결과는 저장된 정보만 표시합니다."
    old = '<div class="stale">오래된 계산 결과입니다. 현재 입력 또는 자료 버전과 다를 수 있습니다.</div>' if stale else ""
    assumptions = _json(draft)
    versions = _json(calc.get("versions", {}))
    conditions = "".join(f"<li>{_cell(v)}</li>" for v in calc.get("conditions", []))
    summary = _summary_rows(calc.get("records", []), names)
    detail = _series_rows(calc, selected)
    research_note = ("연구/레거시 모드에서는 프로젝트 배출 질량·농도 결과를 주장하지 않으며, "
                     "저장된 농도 또는 조건 정보만 표시합니다." if workflow == "research" or kind in ("legacy", "research") else "")
    return f'''<!doctype html><html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>{_cell(draft.get("name", "ClicoMap 상세 보고서"))}</title>
<style>body{{font:14px/1.55 system-ui,sans-serif;max-width:1100px;margin:28px auto;padding:0 22px;color:#18333d}}h1{{line-height:1.3}}h2{{margin-top:26px}}table{{border-collapse:collapse;width:100%;margin:10px 0 18px}}td,th{{border:1px solid #cbd5da;padding:7px;text-align:left;vertical-align:top}}th{{background:#f2f6f7}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;font:12px/1.45 ui-monospace,monospace;background:#f7f9fa;padding:12px}}.muted{{color:#536775}}.stale{{border:2px solid #a33;padding:10px;color:#922;background:#fff5f5;font-weight:700}}@media print{{body{{margin:0;max-width:none}}details{{display:none}}}}</style></head><body>
<p class="muted">ClicoMap · 독립 상세 보고서 · {escape(kind)}</p>{old}<h1>{_cell(draft.get("name", "ClicoMap 상세 보고서"))}</h1>
<p>선택 지역: {_cell(selected)} ({_cell((names or {{}}).get(selected, selected) if isinstance(names, dict) else selected)})<br>기간: {_cell(draft.get("start", ""))} ~ {_cell(draft.get("end", draft.get("end_year", "")))} · 계산: {_cell(calc.get("calculated_at", ""))}<br>단위: {_cell(unit)} · 부호: {_cell(calc.get("sign", "alternative_minus_reference"))}</p>
<h2>입력 가정 및 정책 패키지</h2><table><tbody>{_policy_rows(draft)}</tbody></table><p class="muted">전체 입력 가정(원본 스냅샷)</p><pre>{assumptions}</pre>
<h2>전체 지역 요약</h2><p>{_cell(detail_note)} 결측은 0이 아니며 누적 결측은 이후에도 결측으로 유지됩니다.</p><table><thead><tr><th>안</th><th>지역</th><th>지역명</th><th>기간</th><th>변화</th><th>감축량</th><th>평가일</th><th>활성일</th><th>예정일</th><th>대상</th></tr></thead><tbody>{summary}</tbody></table>
<h2>{_cell(detail_title)}</h2><p>선택 지역: {_cell(selected)} · {_cell(unit)} · missing은 0으로 대체하지 않습니다.</p><table><thead><tr><th>안</th><th>기간/날짜</th><th>기준</th><th>시나리오</th><th>변화</th><th>감축량</th><th>누적 감축량</th><th>평가일</th><th>활성일</th><th>예정일</th></tr></thead><tbody>{detail}</tbody></table>
<h2>조건 및 한계</h2><ul>{conditions}</ul><p>{_cell(draft.get("input_note", ""))}</p><p>{_cell(research_note)}</p><p class="muted">모델/자료 버전:</p><pre>{versions}</pre></body></html>'''
