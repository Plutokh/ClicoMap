"""Standalone detailed report rendered only from a calculation snapshot."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import fields
from html import escape
import json
from typing import Any

from clicomap.planning.drafts import evaluation_window, period_label
from clicomap.scenarios.regional import PolicyScenario

MISSING = "\ubbf8\uc0b0\ucd9c"
POLICY_NAMES = {"ev_transition": "\uc804\uae30\ucc28 \uc804\ud658", "industrial_control": "\uc0b0\uc5c5 \ubc30\ucd9c \uad00\ub9ac", "vehicle_restriction": "\ucc28\ub7c9 \uc6b4\ud589 \uc81c\ud55c"}
FIELD_NAMES = {"target_group": "\ub300\uc0c1 \uadf8\ub8f9", "targets": "\ub300\uc0c1 \uc9c0\uc5ed", "reduction_pct": "\uac10\ucd95\ub960", "eligible_fraction": "\ub300\uc0c1 \ube44\uc728", "excluded_fraction": "\uc81c\uc678 \ube44\uc728", "compliance_fraction": "\uc900\uc218\uc728", "time_activity_fraction": "\uc2dc\uac04\ub300 \ud65c\ub3d9 \ube44\uc728", "efficiency": "\ud6a8\uc728", "activity_reduction_fraction": "\ud65c\ub3d9 \uac10\uc18c \ube44\uc728", "start_date": "\uc2dc\uc791\uc77c", "end_date": "\uc885\ub8cc\uc77c", "active_dates": "\uc2e4\ud589\uc77c", "implementation_lag_months": "\uc801\uc6a9 \uc9c0\uc5f0(\uac1c\uc6d4)", "ramp_months": "\ub2e8\uacc4\uc801 \uc801\uc6a9(\uac1c\uc6d4)", "pollutants": "\ub300\uc0c1 \ubb3c\uc9c8", "assumption_note": "\uac00\uc815 \uba54\ubaa8"}


def _text(value: Any) -> str:
    if value is None:
        return MISSING
    if isinstance(value, bool):
        return "\uc608" if value else "\uc544\ub2c8\uc624"
    if isinstance(value, float):
        return "0" if value == 0 else f"{value:+.6g}"
    return str(value)


def _cell(value: Any) -> str:
    return escape(_text(value), quote=True)


def _json(value: Any) -> str:
    return escape(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2, default=str))


def _policy_object(raw: dict) -> PolicyScenario | None:
    allowed = {f.name for f in fields(PolicyScenario)}
    values = {k: v for k, v in raw.items() if k in allowed}
    for key in ("targets", "pollutants", "active_dates"):
        if key in values and values[key] is not None:
            values[key] = tuple(values[key])
    try:
        return PolicyScenario(**values)
    except (TypeError, ValueError):
        return None


def _policy_rows(draft: dict) -> str:
    plans = draft.get("plans") or {}
    reference_active = draft.get("reference_mode") == "planned"
    b_enabled = bool(draft.get("b_enabled"))
    rows = []
    for key, label in (("reference", "\uae30\uc900"), ("A", "A\uc548"), ("B", "B\uc548")):
        active = reference_active if key == "reference" else (key == "A" or b_enabled)
        entries = plans.get(key) or []
        status = "\ud65c\uc131" if active else "\ube44\ud65c\uc131(\ub77c\ubca8 \ubcf4\uc874)"
        if not entries:
            rows.append(f"<tr><th>{label}</th><td>{status} · \ub4f1\ub85d\ub41c \uc815\ucc45 \uc5c6\uc74c</td></tr>")
            continue
        for index, raw in enumerate(entries, 1):
            if not isinstance(raw, dict):
                rows.append(f"<tr><th>{label} {index}</th><td>{status}; {_cell(raw)}</td></tr>")
                continue
            scenario = _policy_object(raw)
            policy_name = POLICY_NAMES.get(raw.get("policy_type"), raw.get("policy_type", "\uc815\ucc45"))
            detail = [f"{escape(policy_name)} ({escape(str(raw.get('effect_mode', 'persistent')))})", status]
            for field in ("target_group", "targets", "reduction_pct", "eligible_fraction", "excluded_fraction", "compliance_fraction", "time_activity_fraction", "efficiency", "activity_reduction_fraction", "start_date", "end_date", "active_dates", "implementation_lag_months", "ramp_months", "pollutants", "assumption_note"):
                if field in raw and raw[field] not in (None, "", []):
                    detail.append(f"{escape(FIELD_NAMES.get(field, field))}: {_cell(raw[field])}")
            if scenario is not None:
                meaning = "\uc801\uc6a9 \uc2dc\uc791 \ud6c4 \uc9c0\uc18d" if scenario.effect_mode == "persistent" else "\uc9c0\uc815\ud55c \uc2e4\ud589\uc77c\uc5d0\ub9cc \uc801\uc6a9"
                detail.append("\ud6a8\ub825 \uc758\ubbf8: " + meaning)
                try:
                    effective = str(scenario.effective_start().date())
                except (TypeError, ValueError, OverflowError):
                    effective = str(raw.get("start_date", MISSING))
                detail.append(f"\ud6a8\ub825 \uc2dc\uc791: {_cell(effective)}")
            rows.append(f"<tr><th>{label} {index}</th><td>" + "; ".join(detail) + "</td></tr>")
    return "".join(rows)


def _name(names: dict | None, region: Any) -> Any:
    return names.get(region, names.get(str(region), region)) if isinstance(names, dict) else region


def _value(row: dict, workflow: str, kind: str, field: str):
    if workflow == "research":
        return row.get("delta_pm25") if field == "delta" else None
    suffix = "_emission_tonnes" if kind in ("long_term", "short_term") else "_emission_tpy"
    return row.get(field + suffix)


def _unit(calculation: dict, workflow: str, kind: str, mass: bool = False) -> str:
    if workflow == "research":
        return calculation.get("concentration_unit") or "µg/m³"
    if kind in ("long_term", "short_term") or mass:
        return calculation.get("emission_unit") or "t over evaluation period"
    return "t/year equivalent"


def _summary_rows(calculation: dict, names, workflow: str, kind: str) -> str:
    rows = []
    for row in calculation.get("records", []):
        delta = _value(row, workflow, kind, "delta")
        reference = _value(row, workflow, kind, "reference")
        scenario = _value(row, workflow, kind, "scenario")
        delta_text = "" if delta is None else f"{_text(delta)} {_unit(calculation, workflow, kind)}"
        reduction = row.get("reduction_tonnes")
        reduction_text = "" if reduction is None else f"{_text(reduction)} {_unit(calculation, workflow, kind, True)} (\uac10\uc18d)"
        rows.append("<tr>" + "".join(f"<td>{_cell(v)}</td>" for v in (row.get("plan"), row.get("region"), _name(names, row.get("region")), reference, scenario, delta_text, reduction_text, row.get("period", ""), row.get("evaluated_days"), row.get("active_days"), row.get("scheduled_days"))) + "</tr>")
    return "".join(rows)


def _series_rows(calculation: dict, selected: Any, workflow: str, kind: str) -> str:
    series = [r for r in (calculation.get("series") or []) if str(r.get("region")) == str(selected)]
    series.sort(key=lambda r: (str(r.get("plan", "")), str(r.get("period", r.get("date", "")))))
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
        delta = _value(row, workflow, kind, "delta")
        unit = _unit(calculation, workflow, kind)
        rows.append("<tr>" + "".join(f"<td>{_cell(v)}</td>" for v in (row.get("plan"), row.get("period", row.get("date", "")), _value(row, workflow, kind, "reference"), _value(row, workflow, kind, "scenario"), f"{_text(delta)} {unit}" if delta is not None else MISSING, f"{_text(amount)} {_unit(calculation, workflow, kind, True)}" if amount is not None else MISSING, f"{_text(running[plan])} {_unit(calculation, workflow, kind, True)}" if running[plan] is not None else MISSING, row.get("evaluated_days"), row.get("active_days"), row.get("scheduled_days"))) + "</tr>")
    return "".join(rows)


def detailed_report_html(calculation, names, *, stale=False) -> str:
    """Return a print-friendly Korean report without consulting external state."""
    calc = deepcopy(calculation)
    draft = calc.get("input") or {}
    kind = draft.get("project_kind", "legacy")
    workflow = draft.get("workflow", "emissions")
    selected = draft.get("region", "")
    try:
        start, end = evaluation_window(draft)
    except (KeyError, TypeError):
        start, end = draft.get("start", ""), draft.get("end", "")
    try:
        label = period_label(draft)
    except (KeyError, TypeError):
        label = f"{start} ~ {end}"
    if workflow == "research":
        detail_title, detail_note = "\uc5f0\uad6c \ubaa8\ud615 \ub300\ud45c 4\uac1c\uc6d4 \uacb0\uacfc", "\uc5f0\uad6c \ubaa8\ud615\uc740 \ud45c\ud604\ub41c \ub300\ud45c \uae30\uac04\uc5d0 \ud55c\uc815\ub418\uba70 \uce98\ub9b0\ub354 \uc608\uce21\uc774 \uc544\ub2d9\ub2c8\ub2e4."
    elif kind == "long_term":
        detail_title, detail_note = "\uc5f0\ub3c4\ubcc4·\ub204\uc801 \uc0c1\uc138", "\uc804\uccb4 \uc9c0\uc5ed \uc694\uc57d\uacfc \uc120\ud0dd \uc9c0\uc5ed \uc5f0\ub3c4\ubcc4 \uc0c1\uc138\ub97c \uad6c\ubd84\ud569\ub2c8\ub2e4."
    elif kind == "short_term":
        detail_title, detail_note = "\uc120\ud0dd \uc9c0\uc5ed \uc77c\ubcc4 \uc0c1\uc138", "\uc77c\ubcc4 \uacc4\uc5f4\uc740 \uc120\ud0dd \uc9c0\uc5ed\uc5d0\ub9cc \uc81c\uacf5\ub418\uba70 \uc804\uccb4 \uc9c0\uc5ed \uc694\uc57d\uc740 \ubcc4\ub3c4\uc785\ub2c8\ub2e4."
    else:
        detail_title, detail_note = "\uc0c1\uc138 \uacb0\uacfc", "\ub808\uac70\uc2dc \uacb0\uacfc\ub294 \uc800\uc7a5\ub41c \uc815\ubcf4\ub9cc \ud45c\uc2dc\ud569\ub2c8\ub2e4."
    stale_html = '<div class="stale">\uc624\ub798\ub41c \uacc4\uc0b0 \uacb0\uacfc\uc785\ub2c8\ub2e4.</div>' if stale else ""
    conditions = "".join(f"<li>{_cell(v)}</li>" for v in calc.get("conditions", []))
    research_note = "\uc5f0\uad6c/\ub808\uac70\uc2dc \ubaa8\ub4dc\uc5d0\uc11c\ub294 \ud504\ub85c\uc81d\ud2b8 \ubc30\ucd9c \uc9c8\ub7c9\uacfc \ubbf8\ub798 \ub18d\ub3c4\ub97c \uc8fc\uc7a5\ud558\uc9c0 \uc54a\uc2b5\ub2c8\ub2e4." if workflow == "research" or kind in ("legacy", "research") else ""
    return f'''<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>{_cell(draft.get("name", "ClicoMap 상세 보고서"))}</title><style>body{{font:14px/1.55 system-ui,sans-serif;max-width:1100px;margin:28px auto;padding:0 22px;color:#18333d}}h1{{line-height:1.3}}h2{{margin-top:26px}}table{{border-collapse:collapse;width:100%;margin:10px 0 18px}}td,th{{border:1px solid #cbd5da;padding:7px;text-align:left;vertical-align:top}}th{{background:#f2f6f7}}pre{{white-space:pre-wrap;overflow-wrap:anywhere;font:12px/1.45 ui-monospace,monospace;background:#f7f9fa;padding:12px}}.muted{{color:#536775}}.stale{{border:2px solid #a33;padding:10px;color:#922;background:#fff5f5;font-weight:700}}@media print{{body{{margin:0;max-width:none}}}}</style></head><body><p class="muted">ClicoMap · 상세 보고서 · {_cell(kind)}</p>{stale_html}<h1>{_cell(draft.get("name", "ClicoMap 상세 보고서"))}</h1><p>선택 지역: {_cell(selected)} ({_cell(_name(names, selected))})<br>평가 기간: {_cell(start)} ~ {_cell(end)} · {_cell(label)}<br>계산: {_cell(calc.get("calculated_at", ""))} · 단위: {_cell(_unit(calc, workflow, kind))} · 부호: {_cell(calc.get("sign", "alternative_minus_reference"))}</p><h2>입력 가정 및 정책 패키지</h2><table><tbody>{_policy_rows(draft)}</tbody></table><pre>{_json(draft)}</pre><h2>전체 지역 요약</h2><p>{_cell(detail_note)} 결측은 0이 아니며 누적 결측은 이후에도 결측입니다.</p><table><thead><tr><th>안</th><th>지역</th><th>지역명</th><th>기준</th><th>시나리오</th><th>변화/단위</th><th>감축량/단위</th><th>기간</th><th>평가일</th><th>활성일</th><th>예정일</th></tr></thead><tbody>{_summary_rows(calc, names, workflow, kind)}</tbody></table><h2>{_cell(detail_title)}</h2><p>선택 지역: {_cell(selected)} · 전체 지역 요약과 구분된 상세 계열입니다.</p><table><thead><tr><th>안</th><th>기간/날짜</th><th>기준</th><th>시나리오</th><th>변화/단위</th><th>감축량</th><th>누적 감축량</th><th>평가일</th><th>활성일</th><th>예정일</th></tr></thead><tbody>{_series_rows(calc, selected, workflow, kind)}</tbody></table><h2>조건 및 한계</h2><ul>{conditions}</ul><p>{_cell(draft.get("input_note", ""))}</p><p>{_cell(research_note)}</p><p class="muted">모델/자료 버전:</p><pre>{_json(calc.get("versions", {}))}</pre></body></html>'''
